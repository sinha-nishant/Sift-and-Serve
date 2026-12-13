"""Demo mode (spec §6): runs in memory, Turnstile on each, 5 per IP a day, and the Author's
editor on the processed recipe. No database writes: the one read is the lists."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import httpx2
import psycopg
import pytest
from fakes import Answer, Clock, FakeAI, FakeResearch, OneConnectionDatabase, brownie_revision, frozen_time, parsed, source
from fastapi.testclient import TestClient
from test_edits import LISTS
from test_rate_limit import ReachableDatabase

from recipes_api import chat_settings
from recipes_api.ai import AIBudgetReached, AIUnavailable
from recipes_api.chat_settings import ChatConfig
from recipes_api.db import Database
from recipes_api.demo import (
    BUSY,
    CAPTCHA_FAILED,
    DAY_SECONDS,
    EDITS_PER_MINUTE,
    FIX_MUST_FIX,
    IDLE_SECONDS,
    MAX_AGE_SECONDS,
    MAX_EDIT_CHARACTERS,
    MAX_RUNS_HELD,
    NO_LISTS,
    NO_SLUG,
    NOT_PROCESSED,
    OUT_OF_CREDITS,
    PER_DAY,
    RUN_OVER,
    SITEVERIFY_URL,
    STILL_WRITING,
    Demo,
    DemoRefused,
    TurnstileVerifier,
)
from recipes_api.edits import ReviewError
from recipes_api.main import create_app
from recipes_api.recipe_model import Lists
from recipes_api.revisions import ResearchFailed
from recipes_api.working_copy import lists as read_lists

# Recipe chat's keys, all set or none (chat_settings.ChatConfig).
CHAT_KEYS = ChatConfig(signing_key="signing-key", site_key="site-key", secret_key="secret", has_ai_key=True)
CHAT_OFF = ChatConfig()

SIZE = {"id": "n1", "kind": "size", "min": 1, "max": 2, "unit": "inch"}
MINUTE = 60
# What the brownie needs before a rewrite: its Must fix items filled in.
FIXES: list[dict[str, Any]] = [
    {
        "op": "basics",
        "yield": {"quantity": 16, "unit": "brownie", "unit_plural": "brownies", "kind": "pieces"},
        "active_minutes": 20,
        "total_minutes": 60,
    },
    {"op": "resize_equipment", "id": "e1", "size": "8x8"},
]


class FakeVerifier:
    def __init__(self, passes: bool = True) -> None:
        self.passes = passes
        self.calls: list[tuple[str, str | None]] = []

    def verify(self, token: str, remote_ip: str | None) -> bool:
        self.calls.append((token, remote_ip))
        return self.passes


def inline(task: Callable[[], None]) -> None:
    task()


def held(tasks: list[Callable[[], None]]) -> Callable[[Callable[[], None]], None]:
    return tasks.append


def beginner_answer() -> Answer:
    method = brownie_revision()
    method[0]["text"] = "Line the {r4} with {r5}, leaving about {n1} hanging over the sides."
    return Answer.of({"method": method, "new_refs": [SIZE], "sources": []})


def expert_answer() -> Answer:
    return Answer.of({"method": brownie_revision()})


def make_demo(
    processing: list[Answer] | None = None,
    beginner: list[Answer] | None = None,
    expert: list[Answer] | None = None,
    research: FakeResearch | None = None,
    verifier: FakeVerifier | None = None,
    clock: Clock | None = None,
    submit_run: Callable[[Callable[[], None]], object] = inline,
    submit_level: Callable[[Callable[[], None]], object] = inline,
    lists: Callable[[], Lists] = lambda: LISTS,
    site_key: str | None = "site-key",
) -> Demo:
    clock = clock or Clock()
    return Demo(
        FakeAI(processing if processing is not None else [Answer.of(parsed("brownie"))], clock),
        {
            "beginner": FakeAI(beginner if beginner is not None else [beginner_answer()] * 3, clock),
            "expert": FakeAI(expert if expert is not None else [expert_answer()] * 3, clock),
        },
        research if research is not None else FakeResearch(),
        verifier if verifier is not None else FakeVerifier(),
        site_key,
        lists,
        submit_run=submit_run,
        submit_level=submit_level,
        clock=clock,
    )


def started(demo: Demo, client: str = "1.2.3.4") -> str:
    return demo.start(source("brownie"), "token", client, client)


def run(demo: Demo, client: str = "1.2.3.4") -> dict[str, Any]:
    view = demo.view(started(demo, client))
    assert view is not None
    return view


# ---------- a run ----------


def test_a_run_processes_then_writes_both_levels() -> None:
    view = run(make_demo())

    assert {name: s["state"] for name, s in view["stages"].items()} == {
        "processing": "done",
        "beginner": "done",
        "expert": "done",
    }
    # The Admin area's draft shape: the same Review view, lists and Revisions.
    assert view["recipe"] == {
        "id": 0,
        "title": parsed("brownie")["title"],
        "slug": "",
        "state": "draft",
        "slug_editable": False,
    }
    copy = view["working_copy"]
    assert copy["title"] == parsed("brownie")["title"]
    assert copy["groups"] and copy["groups"][0]["lines"]
    must_fix = [x["text"] for x in copy["issues"]["must_fix"]]
    assert "Missing yield" in must_fix and "Missing total time" in must_fix
    assert view["lists"] == LISTS
    assert set(view["revisions"]) == {"beginner", "expert"}
    assert not view["revisions"]["expert"]["stale"]


def test_beginner_new_references_are_numbered_after_the_recipe_s() -> None:
    view = run(make_demo())

    beginner = view["revisions"]["beginner"]
    assert beginner["method"][0]["text"] == "Line the {r4} with {r5}, leaving about {r27} hanging over the sides."
    assert beginner["new_references"] == ["r27"]
    assert "r27" in beginner["references"]


def test_beginner_researches_first_and_writes_without_notes_when_research_fails() -> None:
    research = FakeResearch(error=ResearchFailed("down"))
    view = run(make_demo(research=research))

    assert research.questions
    assert view["stages"]["beginner"]["state"] == "done"


def test_a_failed_processing_skips_the_levels_and_says_why() -> None:
    view = run(make_demo(processing=[Answer(error=AIBudgetReached())]))

    assert view["stages"]["processing"] == {**view["stages"]["processing"], "state": "failed", "error": OUT_OF_CREDITS}
    assert view["stages"]["beginner"]["state"] == "skipped"
    assert view["working_copy"] is None


def test_a_failed_level_leaves_the_other() -> None:
    view = run(make_demo(expert=[Answer(error=AIBudgetReached())]))

    assert view["stages"]["expert"]["state"] == "failed"
    assert view["stages"]["expert"]["error"] == OUT_OF_CREDITS
    assert view["stages"]["beginner"]["state"] == "done"


def test_no_lists_still_processes() -> None:
    def broken() -> Lists:
        raise OSError("no database")

    view = run(make_demo(lists=broken))
    assert view["stages"]["processing"]["state"] == "done"
    assert view["lists"] == NO_LISTS


def test_a_waiting_run_shows_every_stage_waiting() -> None:
    tasks: list[Callable[[], None]] = []
    demo = make_demo(submit_run=held(tasks))

    view = demo.view(demo.start("recipe", "token", "a", "a"))

    assert view is not None
    assert {s["state"] for s in view["stages"].values()} == {"waiting"}
    assert view["working_copy"] is None
    assert len(tasks) == 1


# ---------- the visitor's edits ----------


def test_an_edit_is_made_by_the_author_s_rules_and_answers_the_run() -> None:
    demo = make_demo()
    run_id = started(demo)

    view = demo.edit(run_id, {"op": "step", "number": 1, "text": "Line the {r4}."}, "a")

    assert view["working_copy"]["method"][0]["text"] == "Line the {r4}."
    assert demo.view(run_id) == view
    # The levels were written from the step as it was.
    assert view["revisions"]["expert"]["stale"]


def test_a_refused_edit_says_why_in_the_author_s_words_and_changes_nothing() -> None:
    demo = make_demo()
    run_id = started(demo)
    before = demo.view(run_id)

    with pytest.raises(ReviewError) as refused:
        demo.edit(run_id, {"op": "basics", "title": "  "}, "a")

    assert (refused.value.status, refused.value.detail) == (422, "The title can't be empty.")
    assert demo.view(run_id) == before


def test_a_demo_recipe_has_no_slug() -> None:
    demo = make_demo()
    run_id = started(demo)

    with pytest.raises(ReviewError) as refused:
        demo.edit(run_id, {"op": "basics", "slug": "my-brownies"}, "a")
    assert (refused.value.status, refused.value.detail) == (409, NO_SLUG)
    # The page sends the empty slug it was given with every basics edit.
    assert demo.edit(run_id, {"op": "basics", "slug": "", "title": "Mine"}, "a")["recipe"]["title"] == "Mine"


def test_nothing_to_edit_before_processing_and_no_run_after_it_ends() -> None:
    demo = make_demo(submit_run=held([]))
    run_id = started(demo)

    with pytest.raises(ReviewError) as refused:
        demo.edit(run_id, {"op": "basics", "title": "Mine"}, "a")
    assert (refused.value.status, refused.value.detail) == (409, NOT_PROCESSED)
    with pytest.raises(DemoRefused) as over:
        demo.edit("nope", {"op": "basics", "title": "Mine"}, "a")
    assert (over.value.status, over.value.message) == (404, RUN_OVER)


def test_edits_are_limited_per_address_and_in_size() -> None:
    demo = make_demo()
    run_id = started(demo)
    for n in range(EDITS_PER_MINUTE):
        demo.edit(run_id, {"op": "basics", "title": f"Title {n}"}, "a")

    with pytest.raises(DemoRefused) as refused:
        demo.edit(run_id, {"op": "basics", "title": "One more"}, "a")
    assert refused.value.status == 429
    with pytest.raises(DemoRefused) as too_long:
        demo.edit(run_id, {"op": "basics", "headnote": "x" * MAX_EDIT_CHARACTERS}, "b")
    assert too_long.value.status == 413


# ---------- "Rewrite with my edits" ----------


def fixed(demo: Demo) -> str:
    run_id = started(demo)
    for edit in FIXES:
        demo.edit(run_id, edit, "a")
    return run_id


def test_a_rewrite_writes_both_levels_from_the_edited_recipe_and_counts_a_run() -> None:
    verifier = FakeVerifier()
    demo = make_demo(verifier=verifier)
    run_id = fixed(demo)
    demo.edit(run_id, {"op": "step", "number": 1, "text": "Line the {r4} with {r5}, then grease it."}, "a")

    view = demo.rewrite(run_id, "token-2", "1.2.3.4", "1.2.3.4")

    assert verifier.calls[-1] == ("token-2", "1.2.3.4")
    assert demo.config("1.2.3.4")["used"] == 2
    assert {view["stages"][level]["state"] for level in ("beginner", "expert")} == {"done"}
    assert not view["revisions"]["expert"]["stale"]
    assert not view["revisions"]["beginner"]["stale"]


def test_a_rewrite_waits_for_every_must_fix_and_counts_nothing_till_then() -> None:
    verifier = FakeVerifier()
    demo = make_demo(verifier=verifier)
    run_id = started(demo)

    with pytest.raises(DemoRefused) as refused:
        demo.rewrite(run_id, "token", "1.2.3.4", None)

    assert (refused.value.status, refused.value.message) == (409, FIX_MUST_FIX)
    assert demo.config("1.2.3.4")["used"] == 1
    assert len(verifier.calls) == 1


def test_a_rewrite_waits_for_the_levels_being_written() -> None:
    tasks: list[Callable[[], None]] = []
    demo = make_demo(submit_level=held(tasks))
    run_id = fixed(demo)

    with pytest.raises(DemoRefused) as refused:
        demo.rewrite(run_id, "token", "1.2.3.4", None)
    assert (refused.value.status, refused.value.message) == (409, STILL_WRITING)


def test_a_rewrite_needs_a_run_left_today_and_a_passing_check() -> None:
    verifier = FakeVerifier()
    demo = make_demo(verifier=verifier)
    run_id = fixed(demo)
    verifier.passes = False
    with pytest.raises(DemoRefused) as failed:
        demo.rewrite(run_id, "bad", "1.2.3.4", None)
    assert failed.value.message == CAPTCHA_FAILED
    verifier.passes = True
    for n in range(PER_DAY - 1):
        demo.start("recipe", "token", "1.2.3.4", None)

    with pytest.raises(DemoRefused) as capped:
        demo.rewrite(run_id, "token", "1.2.3.4", None)
    assert capped.value.status == 429


# ---------- nothing written ----------


class ReadOnlyCursor:
    def __init__(self, statements: list[str]) -> None:
        self.statements = statements
        self.rows: list[dict[str, Any]] = []

    def execute(self, sql: str, params: object = None) -> None:
        self.statements.append(sql)
        assert sql.lstrip().lower().startswith("select"), f"the demo wrote to the database: {sql}"
        self.rows = [dict(row) for row in LISTS["categories" if "from categories" in sql else "equipment"]]

    def fetchall(self) -> list[dict[str, Any]]:
        return self.rows

    def close(self) -> None:
        pass


class ReadOnlyConnection:
    """Answers the lists' two reads; anything but a select fails the test."""

    def __init__(self) -> None:
        self.statements: list[str] = []

    def cursor(self, row_factory: object = None) -> ReadOnlyCursor:
        return ReadOnlyCursor(self.statements)

    @contextmanager
    def pipeline(self) -> Iterator[None]:
        yield


class ReadOnlyDatabase(Database):
    def __init__(self) -> None:
        super().__init__(None)
        self.conn = ReadOnlyConnection()

    @contextmanager
    def connection(self, timeout: float = 10.0) -> Iterator[psycopg.Connection[Any]]:
        yield self.conn  # type: ignore[misc]


def test_a_run_its_edits_and_a_rewrite_only_read_the_lists() -> None:
    database = ReadOnlyDatabase()

    def lists() -> Lists:
        with database.connection() as conn:
            return read_lists(conn)

    demo = make_demo(lists=lists)
    run_id = fixed(demo)
    demo.rewrite(run_id, "token", "1.2.3.4", None)

    assert demo.view(run_id) is not None
    assert len(database.conn.statements) == 2


# ---------- what a run is kept for ----------


def test_an_idle_run_is_kept_for_30_minutes() -> None:
    clock = Clock()
    demo = make_demo(clock=clock)
    run_id = started(demo)

    clock.now = IDLE_SECONDS - MINUTE
    assert demo.view(run_id) is not None
    clock.now = IDLE_SECONDS
    assert demo.view(run_id) is None


def test_an_edit_keeps_a_run_30_minutes_more_but_reading_it_doesn_t() -> None:
    clock = Clock()
    demo = make_demo(clock=clock)
    run_id = started(demo)

    clock.now = 25 * MINUTE
    demo.edit(run_id, {"op": "basics", "title": "Mine"}, "a")
    clock.now = 54 * MINUTE
    assert demo.view(run_id) is not None
    clock.now = 55 * MINUTE
    assert demo.view(run_id) is None


def test_a_busy_run_is_gone_after_2_hours() -> None:
    clock = Clock()
    demo = make_demo(clock=clock)
    run_id = started(demo)
    for minute in range(10, 120, 10):
        clock.now = minute * MINUTE
        demo.edit(run_id, {"op": "basics", "title": f"Title {minute}"}, "a")

    clock.now = MAX_AGE_SECONDS - 1
    assert demo.view(run_id) is not None
    clock.now = MAX_AGE_SECONDS
    assert demo.view(run_id) is None
    with pytest.raises(DemoRefused) as over:
        demo.edit(run_id, {"op": "basics", "title": "Late"}, "a")
    assert over.value.message == RUN_OVER


def test_an_unknown_run_is_none() -> None:
    assert make_demo().view("nope") is None


def test_too_many_runs_held_is_busy_until_they_expire() -> None:
    clock = Clock()
    demo = make_demo(submit_run=held([]), clock=clock)
    for n in range(MAX_RUNS_HELD):
        demo.start("recipe", "token", f"client-{n}", None)

    with pytest.raises(DemoRefused) as refused:
        demo.start("recipe", "token", "another", None)
    assert (refused.value.status, refused.value.message) == (503, BUSY)

    clock.now = IDLE_SECONDS
    demo.start("recipe", "token", "another", None)
    assert demo.held() == 1


# ---------- Turnstile and the daily cap ----------


def test_the_token_and_address_are_checked() -> None:
    verifier = FakeVerifier()
    demo = make_demo(verifier=verifier, submit_run=held([]))

    demo.start("recipe", "the-token", "1.2.3.4", "1.2.3.4")

    assert verifier.calls == [("the-token", "1.2.3.4")]


def test_a_failed_check_is_refused_and_not_counted() -> None:
    demo = make_demo(verifier=FakeVerifier(passes=False), submit_run=held([]))

    with pytest.raises(DemoRefused) as refused:
        demo.start("recipe", "bad", "a", "a")

    assert (refused.value.status, refused.value.message) == (400, CAPTCHA_FAILED)
    assert demo.config("a")["used"] == 0


def test_five_runs_a_day_then_refused_without_checking_the_token() -> None:
    with frozen_time() as clock:
        verifier = FakeVerifier()
        demo = make_demo(verifier=verifier, clock=clock, submit_run=held([]))
        for _ in range(PER_DAY):
            demo.start("recipe", "token", "a", "a")
            clock.now += 60
        assert demo.config("a")["used"] == PER_DAY

        with pytest.raises(DemoRefused) as refused:
            demo.start("recipe", "token", "a", "a")

        assert refused.value.status == 429
        assert "all 5 demo runs" in refused.value.message
        assert "hours" in refused.value.message
        assert len(verifier.calls) == PER_DAY
        # Another address has its own five.
        demo.start("recipe", "token", "b", "b")
        # A day after the first run, one is free again.
        clock.now = DAY_SECONDS + 1
        assert demo.config("a")["used"] == PER_DAY - 1
        demo.start("recipe", "token", "a", "a")


def test_off_without_a_site_key() -> None:
    demo = make_demo(site_key=None)

    assert demo.config("a") == {"available": False, "siteKey": None, "used": 0, "limit": PER_DAY}
    with pytest.raises(DemoRefused) as refused:
        demo.start("recipe", "token", "a", "a")
    assert refused.value.status == 503


def test_off_without_the_keys() -> None:
    demo = Demo.from_env({}, lambda: NO_LISTS)
    try:
        assert not demo.available
    finally:
        demo.shutdown()


def test_on_with_every_key() -> None:
    env = {"OPENROUTER_KEY": "k", "TURNSTILE_SITE_KEY": "s", "TURNSTILE_SECRET_KEY": "t"}
    demo = Demo.from_env(env, lambda: NO_LISTS)
    try:
        assert demo.available
        assert demo.config("a")["siteKey"] == "s"
    finally:
        demo.shutdown()


# ---------- TurnstileVerifier ----------


def verifier_answering(answer: httpx2.Response | Exception, seen: list[httpx2.Request]) -> TurnstileVerifier:
    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        if isinstance(answer, Exception):
            raise answer
        return answer

    return TurnstileVerifier("secret", httpx2.Client(transport=httpx2.MockTransport(handler)))


def test_siteverify_gets_the_secret_token_and_address() -> None:
    seen: list[httpx2.Request] = []
    verifier = verifier_answering(httpx2.Response(200, json={"success": True}), seen)

    assert verifier.verify("tok", "1.2.3.4")
    assert str(seen[0].url) == SITEVERIFY_URL
    body = seen[0].content.decode()
    assert "secret=secret" in body and "response=tok" in body and "remoteip=1.2.3.4" in body


@pytest.mark.parametrize(
    "answer",
    [
        httpx2.Response(200, json={"success": False, "error-codes": ["invalid-input-response"]}),
        httpx2.Response(500),
        httpx2.Response(200, text="not json"),
        httpx2.ConnectError("down"),
    ],
)
def test_anything_but_success_fails(answer: httpx2.Response | Exception) -> None:
    assert not verifier_answering(answer, []).verify("tok", None)


def test_an_empty_token_fails_without_a_call() -> None:
    seen: list[httpx2.Request] = []
    assert not verifier_answering(httpx2.Response(200, json={"success": True}), seen).verify("", None)
    assert seen == []


# ---------- routes ----------


def client_for(
    demo: Demo, tmp_path: Path, database: Database | None = None, chat_config: ChatConfig = CHAT_OFF
) -> TestClient:
    (tmp_path / "index.html").write_text("<html><head><title>Recipes</title></head><body></body></html>")
    app = create_app(web_dist=tmp_path, database=database or ReachableDatabase(), demo=demo, chat_config=chat_config)
    return TestClient(app)


def test_routes_start_and_show_a_run(tmp_path: Path) -> None:
    client = client_for(make_demo(), tmp_path)

    config = client.get("/recipes/api/demo").json()
    assert config == {"available": True, "siteKey": "site-key", "used": 0, "limit": PER_DAY, "chat": False}

    started = client.post("/recipes/api/demo/runs", json={"text": source("brownie"), "captchaToken": "t"})
    assert started.status_code == 201
    assert started.json()["used"] == 1
    assert started.headers["cache-control"] == "no-store"

    view = client.get(f"/recipes/api/demo/runs/{started.json()['id']}")
    assert view.status_code == 200
    assert view.json()["stages"]["expert"]["state"] == "done"
    assert client.get("/recipes/api/demo").json()["used"] == 1


# ---------- whether chat is on, for the page's chat graphic ----------


def test_config_says_chat_is_on_with_its_keys_and_the_switch_on(conn: psycopg.Connection[Any], tmp_path: Path) -> None:
    chat_settings.set_enabled(conn, True)
    client = client_for(make_demo(), tmp_path, OneConnectionDatabase(conn), CHAT_KEYS)

    assert client.get("/recipes/api/demo").json()["chat"] is True


def test_config_says_chat_is_off_with_the_switch_off(conn: psycopg.Connection[Any], tmp_path: Path) -> None:
    chat_settings.set_enabled(conn, False)
    client = client_for(make_demo(), tmp_path, OneConnectionDatabase(conn), CHAT_KEYS)

    assert client.get("/recipes/api/demo").json()["chat"] is False


def test_config_says_chat_is_off_without_its_keys(conn: psycopg.Connection[Any], tmp_path: Path) -> None:
    chat_settings.set_enabled(conn, True)
    client = client_for(make_demo(), tmp_path, OneConnectionDatabase(conn), CHAT_OFF)

    assert client.get("/recipes/api/demo").json()["chat"] is False


def test_config_says_chat_is_off_when_the_database_doesnt_answer(tmp_path: Path) -> None:
    client = client_for(make_demo(), tmp_path, ReachableDatabase(), CHAT_KEYS)

    config = client.get("/recipes/api/demo")

    assert config.status_code == 200
    assert config.json()["available"] is True and config.json()["chat"] is False


def test_routes_refuse_past_the_cap_with_retry_after(tmp_path: Path) -> None:
    client = client_for(make_demo(submit_run=held([])), tmp_path)
    for _ in range(PER_DAY):
        client.post("/recipes/api/demo/runs", json={"text": "r", "captchaToken": "t"})

    refused = client.post("/recipes/api/demo/runs", json={"text": "r", "captchaToken": "t"})

    assert refused.status_code == 429
    assert int(refused.headers["retry-after"]) > 0
    assert refused.json()["used"] == PER_DAY


def test_routes_refuse_an_empty_or_too_long_paste(tmp_path: Path) -> None:
    client = client_for(make_demo(), tmp_path)

    assert client.post("/recipes/api/demo/runs", json={"text": "  ", "captchaToken": "t"}).status_code == 422
    assert client.post("/recipes/api/demo/runs", json={"text": "x" * 50_001, "captchaToken": "t"}).status_code == 422


def test_an_unknown_run_is_404(tmp_path: Path) -> None:
    gone = client_for(make_demo(), tmp_path).get("/recipes/api/demo/runs/nope")
    assert (gone.status_code, gone.json()["detail"]) == (404, RUN_OVER)


def test_the_demo_page_is_the_web_app(tmp_path: Path) -> None:
    page = client_for(make_demo(), tmp_path).get("/recipes/demo")

    assert page.status_code == 200
    assert "<title>Recipes</title>" in page.text


def test_routes_edit_a_run_and_answer_refusals_in_the_author_s_words(tmp_path: Path) -> None:
    client = client_for(make_demo(), tmp_path)
    run_id = client.post("/recipes/api/demo/runs", json={"text": source("brownie"), "captchaToken": "t"}).json()["id"]

    edited = client.post(f"/recipes/api/demo/runs/{run_id}/edits", json={"op": "basics", "title": "Mine"})
    assert edited.status_code == 200
    assert edited.json()["working_copy"]["title"] == "Mine"

    refused = client.post(f"/recipes/api/demo/runs/{run_id}/edits", json={"op": "step", "number": 99, "text": "x"})
    assert (refused.status_code, refused.json()["detail"]) == (422, "There is no step 99.")
    over = client.post("/recipes/api/demo/runs/nope/edits", json={"op": "basics", "title": "Mine"})
    assert (over.status_code, over.json()["detail"]) == (404, RUN_OVER)


def test_routes_rewrite_a_run(tmp_path: Path) -> None:
    client = client_for(make_demo(), tmp_path)
    run_id = client.post("/recipes/api/demo/runs", json={"text": source("brownie"), "captchaToken": "t"}).json()["id"]

    refused = client.post(f"/recipes/api/demo/runs/{run_id}/rewrite", json={"captchaToken": "t"})
    assert (refused.status_code, refused.json()["detail"]) == (409, FIX_MUST_FIX)

    for edit in FIXES:
        assert client.post(f"/recipes/api/demo/runs/{run_id}/edits", json=edit).status_code == 200
    rewritten = client.post(f"/recipes/api/demo/runs/{run_id}/rewrite", json={"captchaToken": "t"})
    assert rewritten.status_code == 202
    assert rewritten.json()["used"] == 2
    assert rewritten.json()["stages"]["beginner"]["state"] == "done"


# ---------- out of credits: the Admin's email (spec-reader-chat §10.4) ----------


def test_running_out_of_credits_in_processing_calls_the_hook_once() -> None:
    told: list[None] = []
    demo = make_demo(processing=[Answer(error=AIBudgetReached())])
    demo.on_out_of_credits = lambda: told.append(None)

    run(demo)

    assert len(told) == 1


def test_running_out_of_credits_in_a_level_calls_the_hook_once() -> None:
    told: list[None] = []
    demo = make_demo(expert=[Answer(error=AIBudgetReached())])
    demo.on_out_of_credits = lambda: told.append(None)

    run(demo)

    assert len(told) == 1


def test_other_failures_dont_call_the_credit_hook() -> None:
    told: list[None] = []
    demo = make_demo(processing=[Answer(error=AIUnavailable())])
    demo.on_out_of_credits = lambda: told.append(None)

    run(demo)

    assert told == []
