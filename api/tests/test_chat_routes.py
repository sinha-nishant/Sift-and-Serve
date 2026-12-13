"""Recipe chat's turn routes (spec-reader-chat §5.2 to §5.5, §7.4, §7.5, §9.3, §10.2 to §10.4,
§14.1): `POST .../chat` signed in and anonymous, `GET` and `DELETE .../chat`, and `chat/page`.
recipes-dev's database in a rolled-back transaction (the published brownie), the sign-in check
overridden, OpenRouter faked (`chat_fakes`), Turnstile faked (`test_demo.FakeVerifier`)."""

import json
import re
import uuid
from pathlib import Path
from typing import Any

import httpx2
import psycopg
import pytest
from psycopg.rows import dict_row
from chat_fakes import CHAT_COST, FakeAsyncOpenRouter, answer_reply, failing_stream_reply, status_reply
from fakes import OneConnectionDatabase, new_author
from fastapi.testclient import TestClient
from test_chat_config import CONFIGURED, KEY, TEST_HOST, published_slug
from test_chat_turn import answer, pieces, retry_answer
from test_demo import FakeVerifier

from recipes_api import chat_api, chat_blob, chat_limits, chat_settings, versions
from recipes_api.auth import AdminAuth, Author, optional_author, require_author
from recipes_api.chat_api import BAD_BLOB, CHAT_EXPIRED, TOO_LONG, UNKNOWN_OPTION
from recipes_api.chat_edits import original_method, place_text, places_of
from recipes_api.chat_prompt import FAILED_NOTE
from recipes_api.chat_turn import INTERRUPTED, RESTING
from recipes_api.db import Database
from recipes_api.demo import CAPTCHA_FAILED
from recipes_api.main import create_app
from recipes_api.processing import Processing
from recipes_api.revisions import Revisions

Conn = psycopg.Connection[Any]

TOKEN = "turnstile-token"


class FakeAnnouncements:
    def __init__(self) -> None:
        self.out_of_credits_calls = 0

    def out_of_credits(self) -> None:
        self.out_of_credits_calls += 1


class Chat:
    """A test client on the app, its fakes, and the brownie's slug and ids."""

    def __init__(self, conn: Conn, tmp_path: Path, caller: Author | None, replies: list[Any]) -> None:
        self.conn = conn
        self.openrouter = FakeAsyncOpenRouter(replies)
        self.verifier = FakeVerifier()
        database: Database = OneConnectionDatabase(conn)
        app = create_app(
            web_dist=tmp_path,
            database=database,
            auth=AdminAuth(verifier=None),
            processing=Processing(database, None, None),
            revisions=Revisions(database, None, None, None, submit=lambda t: t()),
            chat_config=CONFIGURED,
            chat_ai=self.openrouter.client(),
            chat_verifier=self.verifier,
        )
        self.announcements = FakeAnnouncements()
        app.state.announcements = self.announcements
        app.dependency_overrides[optional_author] = lambda: caller
        if caller is not None:
            app.dependency_overrides[require_author] = lambda: caller
        self.client = TestClient(app)
        self.caller = caller
        chat_settings.set_enabled(conn, True)
        self.slug = published_slug(conn)
        self.recipe_id = self._recipe_id()
        self.ids = brownie_ids(self.live_content())

    def _recipe_id(self) -> int:
        row = self.conn.execute("select id from recipes where slug = %s", (self.slug,)).fetchone()
        assert row is not None
        recipe_id: int = row[0]
        return recipe_id

    def live_content(self) -> dict[str, Any]:
        row = self.conn.execute(
            "select content from recipe_versions where recipe_id = %s order by number desc limit 1", (self.recipe_id,)
        ).fetchone()
        assert row is not None
        content: dict[str, Any] = row[0]
        return content

    def reply(self, *replies: Any) -> None:
        self.openrouter.replies.extend(replies)

    def post(self, kind: str = "message", text: str = "I don't have a sieve.", **body: Any) -> httpx2.Response:
        payload: dict[str, Any] = {"kind": kind, "level": "hobbyist", "scale": 1, **body}
        if kind == "message":
            payload.setdefault("text", text)
        return self.client.post(f"/recipes/api/recipes/{self.slug}/chat", json=payload)

    def turn(self, kind: str = "message", text: str = "I don't have a sieve.", **body: Any) -> "Stream":
        response = self.post(kind, text, **body)
        assert response.status_code == 200, response.text
        return Stream(response)

    def get(self) -> httpx2.Response:
        return self.client.get(f"/recipes/api/recipes/{self.slug}/chat")

    def delete(self) -> httpx2.Response:
        return self.client.delete(f"/recipes/api/recipes/{self.slug}/chat")

    def page(self, **params: Any) -> httpx2.Response:
        return self.client.get(f"/recipes/api/recipes/{self.slug}/chat/page", params=params)

    def anonymous_page(self, blob: str, **body: Any) -> httpx2.Response:
        return self.client.post(f"/recipes/api/recipes/{self.slug}/chat/page", json={"blob": blob, **body})

    def calls(self) -> list[dict[str, Any]]:
        with self.conn.cursor(row_factory=dict_row) as cursor:
            return cursor.execute(
                "select * from chat_calls where account_id is not distinct from %s and"
                " (account_id is not null or client_key = %s) order by id",
                (self.caller.user_id if self.caller else None, chat_limits.client_hmac(KEY, TEST_HOST)),
            ).fetchall()

    def chat_row(self) -> dict[str, Any]:
        assert self.caller is not None
        with self.conn.cursor(row_factory=dict_row) as cursor:
            row = cursor.execute(
                "select * from recipe_chats where account_id = %s and recipe_id = %s and cleared_at is null",
                (self.caller.user_id, self.recipe_id),
            ).fetchone()
        assert row is not None
        return row

    def turns(self) -> list[dict[str, Any]]:
        with self.conn.cursor(row_factory=dict_row) as cursor:
            return cursor.execute(
                "select * from chat_turns where chat_id = %s order by n", (self.chat_row()["id"],)
            ).fetchall()


class Stream:
    """A streamed reply's parts, in order, and whether it ended with `[DONE]`."""

    def __init__(self, response: httpx2.Response) -> None:
        self.response = response
        data = [line[len("data: ") :] for line in response.text.split("\n") if line.startswith("data: ")]
        self.done = bool(data) and data[-1] == "[DONE]"
        self.parts: list[dict[str, Any]] = [json.loads(d) for d in data if d != "[DONE]"]

    @property
    def types(self) -> list[str]:
        return [p["type"] for p in self.parts]

    def data(self, name: str) -> Any:
        return next(p["data"] for p in self.parts if p["type"] == f"data-{name}")

    @property
    def text(self) -> str:
        return "".join(p["delta"] for p in self.parts if p["type"] == "text-delta")

    @property
    def blob(self) -> str:
        blob: str = self.data("chat-state")["blob"]
        return blob


def brownie_ids(content: dict[str, Any]) -> dict[str, str]:
    """The published brownie's ids the tests use, read from its Version (they're row ids)."""
    method = original_method(content, "hobbyist")
    refs = {r["id"]: r for r in content["recipe"]["refs"]}
    sieve_ref, flour_ref = re.findall(r"\{(r\d+)\}", place_text(method, "5.1"))
    pan_ref = re.findall(r"\{(r\d+)\}", place_text(method, "1"))[0]
    return {
        "sieve": refs[sieve_ref]["target"],
        "pan": refs[pan_ref]["target"],
        "flour_ref": flour_ref,
    }


def drop_sieve(chat: Chat) -> list[dict[str, Any]]:
    whisk = f"Whisk the {{{chat.ids['flour_ref']}}} in rather than adding it all at once. This helps avoid clumps."
    return [
        {"op": "drop_equipment", "equipment": chat.ids["sieve"]},
        {"op": "step_text", "place": "5.1", "text": whisk},
    ]


def drop_pan(chat: Chat) -> list[dict[str, Any]]:
    return [{"op": "drop_equipment", "equipment": chat.ids["pan"]}]


def say(text: str = "You can skip the sieve.", **kwargs: Any) -> httpx2.Response:
    return answer_reply(pieces(answer(text, could_mean=[], **kwargs)))


@pytest.fixture
def author(conn: Conn) -> Author:
    return new_author(conn)


@pytest.fixture
def signed_in(conn: Conn, tmp_path: Path, author: Author) -> Chat:
    return Chat(conn, tmp_path, author, [])


@pytest.fixture
def anonymous(conn: Conn, tmp_path: Path) -> Chat:
    return Chat(conn, tmp_path, None, [])


# ---------- signed in: a message ----------


def test_a_message_with_no_edits_streams_in_order_and_is_stored_and_counted(signed_in: Chat) -> None:
    signed_in.reply(say(options=["Skip it", "Use a whisk instead"]))

    stream = signed_in.turn(turnstile=TOKEN)

    assert stream.response.headers["x-vercel-ai-ui-message-stream"] == "v1"
    assert "no-store" in stream.response.headers["cache-control"]
    assert stream.types[:2] == ["start", "text-start"]
    assert stream.types[-3:] == ["text-end", "data-options", "finish"] and stream.done
    metadata = stream.parts[0]["messageMetadata"]
    assert {k: metadata[k] for k in ("chat_used", "chat_limit", "day_used", "day_limit")} == {
        "chat_used": 1, "chat_limit": 10, "day_used": 1, "day_limit": 15,
    }
    assert stream.text == "You can skip the sieve."
    assert signed_in.verifier.calls == [(TOKEN, TEST_HOST)]
    [turn] = signed_in.turns()
    assert (turn["n"], turn["kind"], turn["reader_text"], turn["applied"], turn["note"]) == (1, "message", "I don't have a sieve.", False, None)
    assert turn["reply_clean"] == "You can skip the sieve." and turn["options"] == ["Skip it", "Use a whisk instead"]
    [call] = signed_in.calls()
    assert (call["outcome"], call["counted"], call["chat_key"]) == ("done", True, str(signed_in.chat_row()["id"]))
    assert float(call["cost"]) == CHAT_COST


def test_a_later_message_needs_no_turnstile(signed_in: Chat) -> None:
    signed_in.reply(say(), say("Yes."))
    signed_in.turn(turnstile=TOKEN)

    stream = signed_in.turn(text="And the pan?")

    assert stream.done and len(signed_in.verifier.calls) == 1
    assert [t["n"] for t in signed_in.turns()] == [1, 2]
    assert stream.parts[0]["messageMetadata"]["chat_used"] == 2


def test_a_tap_that_edits_writes_the_copy_and_says_what_changed(signed_in: Chat) -> None:
    signed_in.reply(say(options=["Use a whisk instead"]), say("Done.", edits=drop_sieve(signed_in)))
    signed_in.turn(turnstile=TOKEN)

    stream = signed_in.turn("tap", option="Use a whisk instead")

    assert stream.types[-3:] == ["text-end", "data-chat-edits", "finish"]
    assert stream.data("chat-edits") == {
        "lines": {"changed": 0, "added": 0, "removed": 0},
        "equipment": {"added": 0, "removed": 1},
        "levels": ["hobbyist"],
    }
    chat = signed_in.chat_row()
    assert chat["revision"] == 1
    assert chat["copy"]["dropped"]["equipment"] == [signed_in.ids["sieve"]]
    assert chat["level_states"]["hobbyist"] == "own_edits"
    tap = signed_in.turns()[-1]
    assert (tap["kind"], tap["option"], tap["applied"]) == ("tap", "Use a whisk instead", True)


def test_a_soft_finding_then_a_clean_retry_applies_the_retry_uncounted(signed_in: Chat) -> None:
    sloppy = [dict(op) for op in drop_sieve(signed_in)]
    sloppy[1]["text"] = sloppy[1]["text"].replace("in rather", "for 2 minutes rather")
    signed_in.reply(say("Done.", edits=sloppy), answer_reply([retry_answer(drop_sieve(signed_in))]))

    stream = signed_in.turn(turnstile=TOKEN)

    assert "data-chat-edits" in stream.types and "message-metadata" not in stream.types
    first, retry = signed_in.calls()
    assert (first["counted"], first["outcome"]) == (True, "done")
    assert (retry["counted"], retry["parent"], retry["outcome"]) == (False, first["id"], "done")
    turn = signed_in.turns()[-1]
    assert turn["findings"]["chosen"] == "retry" and turn["retry_edits"] == drop_sieve(signed_in)


def test_both_answers_failing_hard_apply_nothing_and_the_call_is_free(signed_in: Chat) -> None:
    signed_in.reply(say("Done.", edits=drop_pan(signed_in)), answer_reply([retry_answer(drop_pan(signed_in))]))

    stream = signed_in.turn(turnstile=TOKEN)

    assert stream.types[-4:] == ["text-end", "data-edits-failed", "message-metadata", "finish"] and stream.done
    assert stream.parts[-2]["messageMetadata"]["chat_used"] == 0
    chat = signed_in.chat_row()
    assert chat["revision"] == 0 and chat["copy"]["dropped"]["equipment"] == []
    [turn] = signed_in.turns()
    assert (turn["applied"], turn["note"]) == (False, FAILED_NOTE)
    assert [c["counted"] for c in signed_in.calls()] == [False, False]


@pytest.mark.parametrize(("value", "scale", "sent"), [("2", 1, [{"scale": 2}]), ("2", 2, []), ("0.5", 1, [])])
def test_switch_scale_only_for_an_offered_scale_other_than_the_current(
    signed_in: Chat, value: str, scale: int, sent: list[Any]
) -> None:
    signed_in.reply(say("A 9x13 is the 2x pan.", switch_scale=value))

    stream = signed_in.turn(turnstile=TOKEN, scale=scale)

    assert [p["data"] for p in stream.parts if p["type"] == "data-switch-scale"] == sent


# ---------- signed in: JSON before the stream ----------


def test_an_unpublished_recipe_is_404(signed_in: Chat) -> None:
    signed_in.slug = f"no-such-{uuid.uuid4()}"
    assert signed_in.post(turnstile=TOKEN).status_code == 404


def test_a_message_over_500_characters_is_400(signed_in: Chat) -> None:
    response = signed_in.post(text="x" * 501, turnstile=TOKEN)
    assert (response.status_code, response.json()["detail"]) == (400, TOO_LONG)
    assert signed_in.openrouter.requests == []


def test_only_the_latest_replys_untapped_options_can_be_tapped(signed_in: Chat) -> None:
    signed_in.reply(say(options=["Skip it", "Use a whisk instead"]), say("Ok.", options=["Thanks"]))
    signed_in.turn(turnstile=TOKEN)
    signed_in.turn("tap", option="Skip it")

    for label in ("Use a whisk instead", "Skip it", "Something else"):
        response = signed_in.post("tap", option=label)
        assert (response.status_code, response.json()["detail"]) == (400, UNKNOWN_OPTION)


def test_a_failed_turnstile_is_400_and_starts_nothing(signed_in: Chat) -> None:
    signed_in.verifier.passes = False
    response = signed_in.post(turnstile="bad")
    assert (response.status_code, response.json()["detail"]) == (400, CAPTCHA_FAILED)
    assert signed_in.calls() == []


def test_a_call_in_flight_is_409(signed_in: Chat) -> None:
    signed_in.reply(say())
    signed_in.turn(turnstile=TOKEN)
    signed_in.conn.execute(
        "insert into chat_calls (chat_key, account_id, kind) values (%s, %s, 'message')",
        (str(signed_in.chat_row()["id"]), signed_in.caller.user_id if signed_in.caller else None),
    )
    response = signed_in.post(text="Again?")
    assert (response.status_code, response.json()["detail"]) == (409, chat_limits.IN_FLIGHT)


def test_the_chat_limit_is_429_with_its_fields_and_no_retry_after(signed_in: Chat) -> None:
    signed_in.reply(say())
    signed_in.turn(turnstile=TOKEN)
    key = str(signed_in.chat_row()["id"])
    for _ in range(9):
        signed_in.conn.execute(
            "insert into chat_calls (chat_key, account_id, kind, outcome) values (%s, %s, 'message', 'done')",
            (key, signed_in.caller.user_id if signed_in.caller else None),
        )
    response = signed_in.post(text="One more?")
    assert response.status_code == 429 and "retry-after" not in response.headers
    assert {k: response.json()[k] for k in ("limit_kind", "used", "limit")} == {"limit_kind": "chat", "used": 10, "limit": 10}


def test_the_day_limit_is_429_with_retry_after(signed_in: Chat) -> None:
    assert signed_in.caller is not None
    for _ in range(15):
        signed_in.conn.execute(
            "insert into chat_calls (chat_key, account_id, kind, outcome) values (%s, %s, 'message', 'done')",
            (f"test-{uuid.uuid4()}", signed_in.caller.user_id),
        )
    response = signed_in.post(turnstile=TOKEN)
    assert response.status_code == 429 and int(response.headers["retry-after"]) > 0
    assert response.json()["limit_kind"] == "day"


def test_with_the_switch_off_it_is_503(signed_in: Chat) -> None:
    chat_settings.set_enabled(signed_in.conn, False)
    response = signed_in.post(turnstile=TOKEN)
    assert (response.status_code, response.json()["detail"]) == (503, chat_limits.NOT_AVAILABLE)


# ---------- signed in: OpenRouter failing ----------


def test_a_402_before_the_first_byte_is_a_json_503_free_then_resting(signed_in: Chat) -> None:
    signed_in.reply(status_reply(402))

    response = signed_in.post(turnstile=TOKEN)

    assert (response.status_code, response.json()["detail"]) == (503, RESTING)
    assert signed_in.announcements.out_of_credits_calls == 1
    assert [(c["outcome"], c["counted"]) for c in signed_in.calls()] == [("failed", False)]
    again = signed_in.post(turnstile=TOKEN)
    assert (again.status_code, again.json()["detail"]) == (503, RESTING)
    assert len(signed_in.openrouter.requests) == 1


IN_FLIGHT = {"reason": "in_flight_budget_exhausted", "limit_source": "openrouter_in_flight_budget"}


def test_an_in_flight_402_is_retried_and_never_emails_or_rests(signed_in: Chat) -> None:
    signed_in.reply(status_reply(402, metadata=IN_FLIGHT), say())
    stream = signed_in.turn(turnstile=TOKEN)
    assert stream.done and signed_in.openrouter.waits == [2.0]
    assert signed_in.announcements.out_of_credits_calls == 0


def test_an_in_flight_402_that_persists_is_a_json_429_busy_without_an_email(signed_in: Chat) -> None:
    signed_in.reply(*[status_reply(402, metadata=IN_FLIGHT)] * 3)

    response = signed_in.post(turnstile=TOKEN)

    assert (response.status_code, response.json()["detail"]) == (429, "The chat is busy. Try again in a minute.")
    assert signed_in.announcements.out_of_credits_calls == 0
    assert [(c["outcome"], c["counted"]) for c in signed_in.calls()] == [("failed", False)]
    signed_in.reply(say())
    assert signed_in.turn(turnstile=TOKEN).done  # not resting: the next message calls OpenRouter


@pytest.mark.parametrize(
    "metadata",
    [{"reason": "weight_exceeds_budget", "limit_source": "openrouter_credits"}, {"limit_source": "openrouter_key_limit"}],
    ids=["credits", "key limit"],
)
def test_a_credits_or_key_limit_402_still_rests_and_emails_once(signed_in: Chat, metadata: dict[str, str]) -> None:
    signed_in.reply(status_reply(402, metadata=metadata))
    response = signed_in.post(turnstile=TOKEN)
    assert (response.status_code, response.json()["detail"]) == (503, RESTING)
    assert signed_in.announcements.out_of_credits_calls == 1
    assert signed_in.post(turnstile=TOKEN).status_code == 503
    assert len(signed_in.openrouter.requests) == 1


def test_an_exhausted_429_before_the_first_byte_is_a_json_429_free(signed_in: Chat) -> None:
    signed_in.reply(status_reply(429), status_reply(429), status_reply(429))

    response = signed_in.post(turnstile=TOKEN)

    assert (response.status_code, response.json()["detail"]) == (429, "The chat is busy. Try again in a minute.")
    assert [(c["outcome"], c["counted"]) for c in signed_in.calls()] == [("failed", False)]


@pytest.mark.parametrize(
    ("reply", "text", "emails"),
    [
        (lambda: failing_stream_reply(['{"could_mean": [], "reply": "You'], "billing_error"), RESTING, 1),
        (lambda: failing_stream_reply(['{"could_mean": [], "reply": "You'], "rate_limit_error"), "The chat is busy. Try again in a minute.", 0),
        (lambda: answer_reply(['{"could_mean": [], "reply": "You'], stop_reason="max_tokens"), INTERRUPTED, 0),
    ],
)
def test_a_failure_during_the_stream_is_an_error_part_and_free(signed_in: Chat, reply: Any, text: str, emails: int) -> None:
    signed_in.reply(reply())

    stream = signed_in.turn(turnstile=TOKEN)

    assert stream.types[-2:] == ["message-metadata", "error"] and not stream.done
    assert stream.parts[-1]["errorText"] == text
    assert stream.parts[-2]["messageMetadata"]["chat_used"] == 0
    assert signed_in.announcements.out_of_credits_calls == emails
    assert [(c["outcome"], c["counted"]) for c in signed_in.calls()] == [("failed", False)]
    assert signed_in.turns() == []


def test_a_429_is_retried_before_the_first_delta(signed_in: Chat) -> None:
    signed_in.reply(status_reply(429), say())
    stream = signed_in.turn(turnstile=TOKEN)
    assert stream.done and signed_in.openrouter.waits == [2.0]


# ---------- signed in: GET, DELETE, chat/page ----------


def test_get_is_404_without_a_chat_and_for_a_chat_whose_first_call_failed(signed_in: Chat) -> None:
    assert signed_in.get().status_code == 404
    signed_in.reply(status_reply(400))
    signed_in.turn(turnstile=TOKEN)
    first_chat = signed_in.chat_row()["id"]
    assert signed_in.get().status_code == 404

    signed_in.reply(say())
    signed_in.turn(turnstile=TOKEN)

    assert signed_in.chat_row()["id"] == first_chat
    assert signed_in.get().status_code == 200


def test_get_rebuilds_the_messages_with_their_data_parts(signed_in: Chat) -> None:
    signed_in.reply(say(options=["Use a whisk instead"]), say("Done.", edits=drop_sieve(signed_in)))
    signed_in.turn(turnstile=TOKEN)
    signed_in.turn("tap", option="Use a whisk instead")

    response = signed_in.get()

    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    reply = response.json()
    assert [(m["role"], m["parts"][0]) for m in reply["messages"]] == [
        ("user", {"type": "text", "text": "I don't have a sieve."}),
        ("assistant", {"type": "text", "text": "You can skip the sieve."}),
        ("user", {"type": "text", "text": "Use a whisk instead"}),
        ("assistant", {"type": "text", "text": "Done."}),
    ]
    assert reply["messages"][1]["parts"][1] == {
        "type": "data-options", "data": {"options": ["Use a whisk instead"], "tapped": "Use a whisk instead"},
    }
    assert reply["messages"][3]["parts"][1]["type"] == "data-chat-edits"
    assert reply["version"] == reply["live_version"]
    state = reply["state"]
    assert (state["level"], state["has_edits"], state["level_states"]["hobbyist"]) == ("hobbyist", True, "own_edits")
    assert state["counts"]["chat_used"] == 2


def test_a_chat_on_a_backfilled_version_shows_no_republish_bar(signed_in: Chat) -> None:
    signed_in.conn.execute("delete from recipe_versions where recipe_id = %s", (signed_in.recipe_id,))
    assert versions.backfill_versions(signed_in.conn) >= 1
    signed_in.reply(say())
    signed_in.turn(turnstile=TOKEN)

    reply = signed_in.get().json()

    assert reply["version"] == reply["live_version"] and reply["version"]["number"] == 1


def test_start_over_then_a_new_message_needs_turnstile_again(signed_in: Chat) -> None:
    signed_in.reply(say(), say())
    signed_in.turn(turnstile=TOKEN)
    old = signed_in.chat_row()["id"]

    assert signed_in.delete().status_code == 204
    assert signed_in.get().status_code == 404
    signed_in.turn(turnstile=TOKEN)

    assert signed_in.chat_row()["id"] != old
    assert len(signed_in.verifier.calls) == 2


def test_chat_page_answers_original_and_changed(signed_in: Chat) -> None:
    assert signed_in.page().status_code == 404
    signed_in.reply(say("Done.", edits=drop_sieve(signed_in)))
    signed_in.turn(turnstile=TOKEN)

    changed = signed_in.page(view="changed")
    original = signed_in.page(view="original", scale="2", grams="false")

    assert changed.status_code == original.status_code == 200
    assert changed.headers["cache-control"] == "no-store"
    assert "removed" in [c for c in changed.json()["equipment_chat"] if c]
    assert all(c is None for c in original.json()["equipment_chat"])
    assert signed_in.page(scale="0.5").status_code == 404


def unavailable_scale(chat: Chat) -> str:
    """A Scale the live Version stores but can't make, as the query names it."""
    scales = chat.live_content()["scales"]
    factor = next((f for f, s in scales.items() if not s["available"]), None)
    if factor is None:
        pytest.skip("every Scale of the published brownie is available")
    return f"{float(factor):g}"


def test_chat_page_refuses_a_scale_that_cant_be_made(signed_in: Chat, anonymous: Chat) -> None:
    scale = unavailable_scale(signed_in)
    signed_in.reply(say("Done.", edits=drop_sieve(signed_in)))
    signed_in.turn(turnstile=TOKEN)
    anonymous.reply(say("Done.", edits=drop_sieve(anonymous)))
    blob = anonymous.turn(turnstile=TOKEN).blob

    for view in ("changed", "original"):
        assert signed_in.page(scale=scale, view=view).status_code == 404
        assert anonymous.anonymous_page(blob, scale=float(scale), view=view).status_code == 404


def test_an_anonymous_page_for_another_recipes_version_is_400(anonymous: Chat) -> None:
    anonymous.reply(say())
    payload = chat_blob.verify(anonymous.turn(turnstile=TOKEN).blob, KEY)
    row = anonymous.conn.execute(
        "select id from recipe_versions where recipe_id <> %s limit 1", (anonymous.recipe_id,)
    ).fetchone()
    other = chat_blob.sign({**payload, "version_id": row[0] if row else -1}, KEY)

    response = anonymous.anonymous_page(other)

    assert (response.status_code, response.json()["detail"]) == (400, BAD_BLOB)


def test_a_turn_refuses_to_write_over_a_copy_written_since_it_was_read(
    signed_in: Chat, monkeypatch: pytest.MonkeyPatch
) -> None:
    signed_in.reply(say())
    signed_in.turn(turnstile=TOKEN)
    chat_id = signed_in.chat_row()["id"]
    start_call = chat_limits.start_call

    def another_write_first(conn: Any, *args: Any, **kwargs: Any) -> Any:
        # Another call's turn commits its copy between this turn's read and its start.
        conn.execute("update recipe_chats set revision = revision + 1 where id = %s", (chat_id,))
        return start_call(conn, *args, **kwargs)

    monkeypatch.setattr(chat_limits, "start_call", another_write_first)
    signed_in.reply(say("Done.", edits=drop_sieve(signed_in)))
    stream = signed_in.turn(text="Skip the sieve then.")

    assert stream.parts[-1] == {"type": "error", "errorText": INTERRUPTED}
    chat = signed_in.chat_row()
    assert chat["revision"] == 1 and chat["copy"]["dropped"]["equipment"] == []
    assert (signed_in.calls()[-1]["outcome"], signed_in.calls()[-1]["counted"]) == ("failed", False)


def test_an_error_after_the_call_starts_ends_it_free_and_leaves_no_409(
    signed_in: Chat, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*_: Any) -> Any:
        raise RuntimeError("the prompt failed")

    monkeypatch.setattr(chat_api, "prompt", broken)
    response = signed_in.post(turnstile=TOKEN)

    assert response.status_code == 503
    [call] = signed_in.calls()
    assert (call["outcome"], call["counted"]) == ("failed", False)
    monkeypatch.undo()
    signed_in.reply(say())
    assert signed_in.post(turnstile=TOKEN).status_code == 200


def test_the_signed_in_routes_refuse_anonymous_callers(anonymous: Chat) -> None:
    for response in (anonymous.get(), anonymous.delete(), anonymous.page()):
        assert response.status_code == 401


# ---------- anonymous: the signed blob ----------


def test_an_anonymous_first_message_mints_a_key_and_returns_a_blob(anonymous: Chat) -> None:
    anonymous.reply(say(options=["Thanks"]))

    stream = anonymous.turn(turnstile=TOKEN)

    metadata = stream.parts[0]["messageMetadata"]
    key = metadata["chat_key"]
    assert stream.types[-3:] == ["data-options", "data-chat-state", "finish"]
    payload = chat_blob.verify(stream.blob, KEY)
    assert payload["chat_key"] == key and payload["turns"][0]["options"] == ["Thanks"]
    [call] = anonymous.calls()
    assert (call["chat_key"], call["account_id"], call["client_key"]) == (key, None, chat_limits.client_hmac(KEY, TEST_HOST))
    row = anonymous.conn.execute("select count(*) from chat_calls where client_key = %s", (TEST_HOST,)).fetchone()
    assert row is not None and row[0] == 0


def test_an_anonymous_later_call_sends_its_blob_without_turnstile(anonymous: Chat) -> None:
    anonymous.reply(say(options=["Use a whisk instead"]), say("Done.", edits=drop_sieve(anonymous)))
    first = anonymous.turn(turnstile=TOKEN)

    second = anonymous.turn("tap", option="Use a whisk instead", blob=first.blob)

    assert len(anonymous.verifier.calls) == 1
    assert "chat_key" not in second.parts[0]["messageMetadata"]
    assert second.types[-3:] == ["data-chat-edits", "data-chat-state", "finish"]
    payload = chat_blob.verify(second.blob, KEY)
    assert payload["copy"]["dropped"]["equipment"] == [anonymous.ids["sieve"]]
    assert [t["tapped"] for t in payload["turns"]] == ["Use a whisk instead", None]


def test_an_anonymous_turn_whose_edits_failed_still_returns_a_blob(anonymous: Chat) -> None:
    anonymous.reply(say("Done.", edits=drop_pan(anonymous)), answer_reply([retry_answer(drop_pan(anonymous))]))

    stream = anonymous.turn(turnstile=TOKEN)

    assert stream.types[-4:] == ["data-edits-failed", "data-chat-state", "message-metadata", "finish"]
    assert chat_blob.verify(stream.blob, KEY)["turns"][0]["note"] == FAILED_NOTE


def test_replaying_an_older_blob_still_counts_from_chat_calls(anonymous: Chat) -> None:
    anonymous.reply(say())
    first = anonymous.turn(turnstile=TOKEN)
    key = first.parts[0]["messageMetadata"]["chat_key"]
    for _ in range(9):
        anonymous.conn.execute(
            "insert into chat_calls (chat_key, client_key, kind, outcome) values (%s, %s, 'message', 'done')",
            (key, chat_limits.client_hmac(KEY, TEST_HOST)),
        )

    response = anonymous.post(text="Again", blob=first.blob)

    assert response.status_code == 429 and response.json()["limit_kind"] == "chat"


def test_an_expired_chat_is_400_chat_expired_but_its_page_still_renders(anonymous: Chat) -> None:
    anonymous.reply(say("Done.", edits=drop_sieve(anonymous)))
    first = anonymous.turn(turnstile=TOKEN)
    anonymous.conn.execute(
        "update chat_calls set started_at = started_at - interval '25 hours' where chat_key = %s",
        (first.parts[0]["messageMetadata"]["chat_key"],),
    )

    response = anonymous.post(text="Again", blob=first.blob)

    assert response.status_code == 400 and response.json() == {"detail": CHAT_EXPIRED, "code": "chat_expired"}
    page = anonymous.anonymous_page(first.blob)
    assert page.status_code == 200 and page.headers["cache-control"] == "no-store"
    assert "removed" in [c for c in page.json()["equipment_chat"] if c]


def test_a_blob_whose_calls_were_swept_is_400_chat_expired(anonymous: Chat) -> None:
    anonymous.reply(say())
    first = anonymous.turn(turnstile=TOKEN)
    # The startup sweep deletes anonymous rows after 30 days.
    anonymous.conn.execute("delete from chat_calls where chat_key = %s", (first.parts[0]["messageMetadata"]["chat_key"],))

    response = anonymous.post(text="Again", blob=first.blob)

    assert response.status_code == 400 and response.json() == {"detail": CHAT_EXPIRED, "code": "chat_expired"}


def test_a_changed_blob_is_400(anonymous: Chat) -> None:
    anonymous.reply(say())
    blob = anonymous.turn(turnstile=TOKEN).blob
    forged = blob[:-2] + ("A" if blob[-2] != "A" else "B") + blob[-1]

    for response in (anonymous.post(text="Again", blob=forged), anonymous.anonymous_page(forged)):
        assert (response.status_code, response.json()["detail"]) == (400, BAD_BLOB)


def test_an_anonymous_tap_is_checked_against_the_blobs_latest_options(anonymous: Chat) -> None:
    anonymous.reply(say(options=["Skip it"]))
    blob = anonymous.turn(turnstile=TOKEN).blob

    response = anonymous.post("tap", option="Something else", blob=blob)

    assert (response.status_code, response.json()["detail"]) == (400, UNKNOWN_OPTION)


def test_a_first_call_that_failed_goes_on_with_its_key(anonymous: Chat) -> None:
    anonymous.reply(status_reply(400), say())
    failed = anonymous.turn(turnstile=TOKEN)
    key = failed.parts[0]["messageMetadata"]["chat_key"]

    stream = anonymous.turn(chat_key=key, turnstile=TOKEN)

    assert chat_blob.verify(stream.blob, KEY)["chat_key"] == key


# ---------- the Level rewrite (§3.7, §5.3, §6.8) ----------


def other_level(chat: Chat) -> str:
    """A Level the published brownie has a Revision for (the rewrite's target)."""
    levels = [name for name in ("beginner", "expert") if name in chat.live_content()["revisions"]]
    if not levels:
        pytest.skip("the published brownie has no Beginner or Expert Revision")
    return levels[0]


def rewrite_of(chat: Chat, target: str) -> list[dict[str, Any]]:
    """Step ops for `target` that drop the sieve's Reference from its Original Method."""
    content = chat.live_content()
    method = original_method(content, target)
    sieve_ref = next(r["id"] for r in content["recipe"]["refs"] if r.get("target") == chat.ids["sieve"])
    ops = []
    for place in places_of(method):
        text = place_text(method, place)
        if f"{{{sieve_ref}}}" in text:
            ops.append({"op": "step_text", "place": place, "text": text.replace(f"{{{sieve_ref}}}", "bowl")})
    return ops


def rewrite_reply(edits: list[dict[str, Any]]) -> httpx2.Response:
    return answer_reply([json.dumps({"edits": edits, "new_refs": []})])


BAD_REWRITE = [{"op": "step_text", "place": "1", "text": "Use the {r999}."}]


def test_a_rewrite_streams_its_edits_sets_rewritten_counts_and_stays_out_of_the_log(signed_in: Chat) -> None:
    target = other_level(signed_in)
    signed_in.reply(say("Done.", edits=drop_sieve(signed_in)), rewrite_reply(rewrite_of(signed_in, target)))
    signed_in.turn(turnstile=TOKEN)

    stream = signed_in.turn("rewrite", target_level=target, level=target)

    assert stream.types == ["start", "data-chat-edits", "finish"] and stream.done
    assert stream.parts[0]["messageMetadata"]["chat_used"] == 2
    assert stream.data("chat-edits")["levels"] == [target]
    chat = signed_in.chat_row()
    assert chat["level_states"][target] == "rewritten" and chat["level_states"]["hobbyist"] == "own_edits"
    assert target in chat["copy"]["methods"]
    rewrite = signed_in.turns()[-1]
    assert (rewrite["kind"], rewrite["level"], rewrite["applied"], rewrite["reader_text"]) == ("rewrite", target, True, None)
    calls = signed_in.calls()
    assert (calls[-1]["kind"], calls[-1]["counted"]) == ("rewrite", True)
    assert len(signed_in.verifier.calls) == 1
    reply = signed_in.get().json()
    assert len(reply["messages"]) == 2 and reply["state"]["counts"]["chat_used"] == 2
    page = signed_in.page(level=target).json()
    assert page["level_states"][target] == "rewritten"


def test_a_rewrite_is_refused_at_own_edits_or_rewritten_and_without_step_edits(signed_in: Chat) -> None:
    target = other_level(signed_in)
    assert signed_in.post("rewrite", target_level=target, level=target).status_code == 400
    signed_in.reply(say("Done.", edits=drop_sieve(signed_in)), rewrite_reply(rewrite_of(signed_in, target)))
    signed_in.turn(turnstile=TOKEN)

    assert signed_in.post("rewrite", target_level="hobbyist").status_code == 400
    assert signed_in.post("rewrite", level=target).status_code == 400
    signed_in.turn("rewrite", target_level=target, level=target)
    refused = signed_in.post("rewrite", target_level=target, level=target)

    assert refused.status_code == 400 and refused.json()["detail"] == "These steps already have your changes."
    assert [c["kind"] for c in signed_in.calls()] == ["message", "rewrite"]


def test_a_failed_rewrite_is_free_with_corrected_counts_and_keeps_the_state(signed_in: Chat) -> None:
    target = other_level(signed_in)
    signed_in.reply(say("Done.", edits=drop_sieve(signed_in)), rewrite_reply(BAD_REWRITE), rewrite_reply(BAD_REWRITE))
    signed_in.turn(turnstile=TOKEN)

    stream = signed_in.turn("rewrite", target_level=target, level=target)

    assert stream.types == ["start", "data-edits-failed", "message-metadata", "finish"] and stream.done
    assert stream.parts[0]["messageMetadata"]["chat_used"] == 2
    assert stream.parts[-2]["messageMetadata"]["chat_used"] == 1
    chat = signed_in.chat_row()
    assert chat["level_states"][target] == "none" and chat["revision"] == 1
    first, retry = signed_in.calls()[-2:]
    assert (first["kind"], first["counted"]) == ("rewrite", False)
    assert (retry["parent"], retry["counted"]) == (first["id"], False)


def test_an_anonymous_rewrite_sends_its_blob(anonymous: Chat) -> None:
    target = other_level(anonymous)
    anonymous.reply(say("Done.", edits=drop_sieve(anonymous)), rewrite_reply(rewrite_of(anonymous, target)))
    first = anonymous.turn(turnstile=TOKEN)

    stream = anonymous.turn("rewrite", target_level=target, level=target, blob=first.blob)

    assert stream.types == ["start", "data-chat-edits", "data-chat-state", "finish"]
    payload = chat_blob.verify(stream.blob, KEY)
    assert payload["level_states"][target] == "rewritten"
    assert anonymous.post("rewrite", target_level=target, level=target).status_code == 400
