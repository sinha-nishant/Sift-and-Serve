"""Demo mode (spec §6): runs in memory, Turnstile on each, 5 per IP a day. No database."""

from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx2
import pytest
from fastapi.testclient import TestClient

from recipes_api.ai import AIBudgetReached
from recipes_api.demo import (
    BUSY,
    CAPTCHA_FAILED,
    DAY_SECONDS,
    MAX_RUNS_HELD,
    OUT_OF_CREDITS,
    PER_DAY,
    RUN_TTL_SECONDS,
    SITEVERIFY_URL,
    Demo,
    DemoRefused,
    TurnstileVerifier,
)
from recipes_api.main import create_app
from recipes_api.revisions import ResearchFailed
from test_rate_limit import ReachableDatabase
from fakes import Answer, Clock, FakeAI, FakeResearch, brownie_revision, parsed, source

SIZE = {"id": "n1", "kind": "size", "min": 1, "max": 2, "unit": "inch"}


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
    categories: Callable[[], list[str]] = lambda: ["Bars"],
    site_key: str | None = "site-key",
) -> Demo:
    clock = clock or Clock()
    return Demo(
        FakeAI(processing if processing is not None else [Answer.of(parsed("brownie"))], clock),
        {
            "beginner": FakeAI(beginner if beginner is not None else [beginner_answer()], clock),
            "expert": FakeAI(expert if expert is not None else [expert_answer()], clock),
        },
        research if research is not None else FakeResearch(),
        verifier if verifier is not None else FakeVerifier(),
        site_key,
        categories,
        submit_run=submit_run,
        submit_level=inline,
        clock=clock,
    )


def run(demo: Demo, client: str = "1.2.3.4") -> dict[str, Any]:
    view = demo.view(demo.start(source("brownie"), "token", client, client))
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
    recipe = view["recipe"]
    assert recipe["title"] == parsed("brownie")["title"]
    assert recipe["groups"] and recipe["groups"][0]["lines"]
    assert all("{r" not in step["text"] for step in recipe["method"])
    assert set(recipe["issues"]) == {"must_fix", "check", "fyi"}
    # The two times are the Author's to fill in: not the visitor's problem.
    assert not any("time" in text.lower() for texts in recipe["issues"].values() for text in texts)
    assert set(view["levels"]) == {"beginner", "expert"}
    assert all("{" not in s["text"] for level in view["levels"].values() for s in level["method"])


def test_beginner_new_references_read_as_words() -> None:
    view = run(make_demo())

    first = view["levels"]["beginner"]["method"][0]["text"]
    assert first == "Line the square pan with parchment paper, leaving about 1–2″ hanging over the sides."


def test_beginner_researches_first_and_writes_without_notes_when_research_fails() -> None:
    research = FakeResearch(error=ResearchFailed("down"))
    view = run(make_demo(research=research))

    assert research.questions
    assert view["stages"]["beginner"]["state"] == "done"


def test_a_failed_processing_skips_the_levels_and_says_why() -> None:
    view = run(make_demo(processing=[Answer(error=AIBudgetReached())]))

    assert view["stages"]["processing"] == {**view["stages"]["processing"], "state": "failed", "error": OUT_OF_CREDITS}
    assert view["stages"]["beginner"]["state"] == "skipped"
    assert view["recipe"] is None


def test_a_failed_level_leaves_the_other() -> None:
    view = run(make_demo(expert=[Answer(error=AIBudgetReached())]))

    assert view["stages"]["expert"]["state"] == "failed"
    assert view["stages"]["expert"]["error"] == OUT_OF_CREDITS
    assert view["stages"]["beginner"]["state"] == "done"


def test_no_category_names_still_processes() -> None:
    def broken() -> list[str]:
        raise OSError("no database")

    assert run(make_demo(categories=broken))["stages"]["processing"]["state"] == "done"


def test_a_waiting_run_shows_every_stage_waiting() -> None:
    tasks: list[Callable[[], None]] = []
    demo = make_demo(submit_run=held(tasks))

    view = demo.view(demo.start("recipe", "token", "a", "a"))

    assert view is not None
    assert {s["state"] for s in view["stages"].values()} == {"waiting"}
    assert len(tasks) == 1


# ---------- what a run is kept for ----------


def test_a_run_is_forgotten_after_an_hour() -> None:
    clock = Clock()
    demo = make_demo(clock=clock)
    run_id = demo.start("recipe", "token", "a", "a")

    clock.now += RUN_TTL_SECONDS + 1

    assert demo.view(run_id) is None


def test_an_unknown_run_is_none() -> None:
    assert make_demo().view("nope") is None


def test_too_many_runs_held_is_busy() -> None:
    demo = make_demo(submit_run=held([]))
    for n in range(MAX_RUNS_HELD):
        demo.start("recipe", "token", f"client-{n}", None)

    with pytest.raises(DemoRefused) as refused:
        demo.start("recipe", "token", "another", None)
    assert (refused.value.status, refused.value.message) == (503, BUSY)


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
    clock = Clock()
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
    demo = Demo.from_env({}, lambda: [])
    try:
        assert not demo.available
    finally:
        demo.shutdown()


def test_on_with_every_key() -> None:
    env = {"OPENROUTER_KEY": "k", "TURNSTILE_SITE_KEY": "s", "TURNSTILE_SECRET_KEY": "t"}
    demo = Demo.from_env(env, lambda: [])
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


def client_for(demo: Demo, tmp_path: Path) -> TestClient:
    (tmp_path / "index.html").write_text("<html><head><title>Recipes</title></head><body></body></html>")
    return TestClient(create_app(web_dist=tmp_path, database=ReachableDatabase(), demo=demo))


def test_routes_start_and_show_a_run(tmp_path: Path) -> None:
    client = client_for(make_demo(), tmp_path)

    config = client.get("/recipes/api/demo").json()
    assert config == {"available": True, "siteKey": "site-key", "used": 0, "limit": PER_DAY}

    started = client.post("/recipes/api/demo/runs", json={"text": source("brownie"), "captchaToken": "t"})
    assert started.status_code == 201
    assert started.json()["used"] == 1
    assert started.headers["cache-control"] == "no-store"

    view = client.get(f"/recipes/api/demo/runs/{started.json()['id']}")
    assert view.status_code == 200
    assert view.json()["stages"]["expert"]["state"] == "done"
    assert client.get("/recipes/api/demo").json()["used"] == 1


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
    assert client_for(make_demo(), tmp_path).get("/recipes/api/demo/runs/nope").status_code == 404


def test_the_demo_page_is_the_web_app(tmp_path: Path) -> None:
    page = client_for(make_demo(), tmp_path).get("/recipes/demo")

    assert page.status_code == 200
    assert "<title>Recipes</title>" in page.text
