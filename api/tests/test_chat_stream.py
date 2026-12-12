"""The UI message stream (spec-reader-chat §5.3), the reply's words out of the growing JSON
(§6.6) and the id filter (§6.7).

The golden stream files in `web/src/reader/chat/fixtures/` are written from `GOLDEN` here and
read by the web's `streamContract.test.ts` through the pinned `ai`. Regenerate them with
`UPDATE_GOLDEN=1 uv run pytest tests/test_chat_stream.py`."""

import asyncio
import json
import os
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Literal

import pytest
from fastapi import Depends, FastAPI
from fastapi.sse import EventSourceResponse, ServerSentEvent
from fastapi.testclient import TestClient

from recipes_api import chat_stream as ui
from recipes_api.chat_stream import DONE, PING, IdFilter, ReplyReader, clean_ids, wire_bytes

FIXTURES = Path(__file__).resolve().parents[2] / "web" / "src" / "reader" / "chat" / "fixtures"

COUNTS = {"chat_used": 3, "chat_limit": 10, "day_used": 5, "day_limit": 15, "next_free_in_hours": None}
FREE = {**COUNTS, "chat_used": 2, "day_used": 4}
FIRST = {"chat_used": 1, "chat_limit": 10, "day_used": 1, "day_limit": 15, "next_free_in_hours": None}
BLOB = "eyJjaGF0X2tleSI6Ii4uLiJ9.c2lnbmF0dXJl"
EDITS = {"lines": {"changed": 1, "added": 0, "removed": 0}, "equipment": {"added": 1, "removed": 1}, "levels": ["hobbyist"]}


def reply_parts(*deltas: str) -> list[ServerSentEvent]:
    return [
        ui.event(ui.text_start()),
        *(ui.event(ui.text_delta(d)) for d in deltas),
        ui.event(ui.text_end()),
    ]


GOLDEN: dict[str, list[ServerSentEvent | Literal["ping"]]] = {
    # A typed message on a signed-in chat: the reply, its Options, and a ping while it thinks.
    "message.sse": [
        ui.event(ui.start("msg-1", COUNTS)),
        PING,
        *reply_parts("You can skip ", "the sieve: whisk the ", "cocoa into the flour."),
        ui.event(ui.data("options", {"options": ["Skip the sieve", "Use a whisk instead"]})),
        ui.event(ui.finish()),
        DONE,
    ],
    # A tap that edits, at another Scale; the call turned out free, so the counts are corrected.
    "tap-with-edits.sse": [
        ui.event(ui.start("msg-2", COUNTS)),
        *reply_parts("Done. ", "I've switched to the 9x13 pan."),
        ui.event(ui.data("switch-scale", {"scale": 2})),
        PING,
        ui.event(ui.data("chat-edits", EDITS)),
        ui.event(ui.metadata(FREE)),
        ui.event(ui.finish()),
        DONE,
    ],
    # A Level rewrite: no text.
    "rewrite.sse": [
        ui.event(ui.start("msg-3", COUNTS)),
        ui.event(ui.data("chat-edits", {**EDITS, "levels": ["beginner"]})),
        ui.event(ui.finish()),
        DONE,
    ],
    # A failure after the first words: corrected counts, then the panel's copy.
    "error-mid-stream.sse": [
        ui.event(ui.start("msg-4", COUNTS)),
        ui.event(ui.text_start()),
        ui.event(ui.text_delta("You can ")),
        ui.event(ui.metadata(FREE)),
        ui.event(ui.error("The reply was interrupted.")),
    ],
    # An anonymous chat's first message: the chat key in `start`, the blob at the end.
    "anonymous-first.sse": [
        ui.event(ui.start("msg-5", {**FIRST, "chat_key": "k3y-from-the-server"})),
        *reply_parts("Use coconut oil ", "in place of the butter."),
        ui.event(ui.data("options", {"options": ["Use coconut oil"]})),
        ui.event(ui.data("chat-state", {"blob": BLOB})),
        ui.event(ui.finish()),
        DONE,
    ],
    # An anonymous turn whose edits failed the checks twice: the reply stays, the blob still comes.
    "edits-failed.sse": [
        ui.event(ui.start("msg-6", COUNTS)),
        *reply_parts("Here's the change."),
        ui.event(ui.data("edits-failed", {})),
        ui.event(ui.data("chat-state", {"blob": BLOB})),
        ui.event(ui.metadata(FREE)),
        ui.event(ui.finish()),
        DONE,
    ],
}


# ---------- the parts ----------


def test_each_part_is_one_compact_json_data_event() -> None:
    assert wire_bytes([ui.event(ui.text_delta("café (½ cup)"))]) == (
        'data: {"type":"text-delta","id":"reply","delta":"café (½ cup)"}\n\n'.encode()
    )
    assert wire_bytes([DONE, PING]) == b"data: [DONE]\n\n: ping\n\n"


def test_the_part_shapes_match_the_ai_sdk() -> None:
    assert ui.start("m", COUNTS) == {"type": "start", "messageId": "m", "messageMetadata": COUNTS}
    assert ui.data("switch-scale", {"scale": 2}) == {"type": "data-switch-scale", "data": {"scale": 2}}
    assert ui.metadata(FREE) == {"type": "message-metadata", "messageMetadata": FREE}
    assert ui.error("x") == {"type": "error", "errorText": "x"}
    assert ui.finish() == {"type": "finish"}
    assert ui.HEADERS["x-vercel-ai-ui-message-stream"] == "v1"


@pytest.mark.parametrize("name", sorted(GOLDEN))
def test_the_golden_stream_files_are_what_the_encoder_sends(name: str) -> None:
    expected = wire_bytes(GOLDEN[name])
    path = FIXTURES / name
    if os.environ.get("UPDATE_GOLDEN"):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(expected)
    assert path.read_bytes() == expected


def test_wire_bytes_are_what_fastapi_sends(monkeypatch: pytest.MonkeyPatch) -> None:
    """The route's way of streaming: `EventSourceResponse`, the header from `stream_headers`, and a
    keep-alive comment while the generator waits."""
    monkeypatch.setattr("fastapi.routing._PING_INTERVAL", 0.05)
    events = [ui.event(ui.start("m", COUNTS)), *reply_parts("Hi."), ui.event(ui.finish()), DONE]
    app = FastAPI()

    @app.post("/stream", response_class=EventSourceResponse, dependencies=[Depends(ui.stream_headers)])
    async def stream() -> AsyncIterator[ServerSentEvent]:
        yield events[0]
        await asyncio.sleep(0.08)  # one ping
        for e in events[1:]:
            yield e

    reply = TestClient(app).post("/stream")

    assert reply.headers["content-type"].startswith("text/event-stream")
    assert reply.headers["x-vercel-ai-ui-message-stream"] == "v1"
    # One ping, or more on a slow machine, each where FastAPI sends it.
    assert reply.content.startswith(wire_bytes([events[0], PING]))
    assert reply.content.replace(wire_bytes([PING]), b"") == wire_bytes(events)


# ---------- ReplyReader ----------

ANSWER = json.dumps(
    {
        "could_mean": ["i4", "i5"],
        "reply": 'Use "cocoa" — 2 tbsp of it.\nOr café crème 😀.',
        "edits": [{"op": "drop_line", "line": "i4"}],
        "new_refs": [],
        "options": [{"label": "Skip it"}],
        "switch_scale": "none",
    },
    ensure_ascii=False,
)


def read_all(chunks: list[str | bytes]) -> tuple[list[str], ReplyReader]:
    reader = ReplyReader()
    return [reader.feed(c) for c in chunks], reader


@pytest.mark.parametrize("size", [1, 2, 3, 7, 50])
def test_the_reader_emits_only_the_new_reply_words_at_any_split(size: int) -> None:
    chunks: list[str | bytes] = [ANSWER[i : i + size] for i in range(0, len(ANSWER), size)]
    out, reader = read_all(chunks)
    assert "".join(out) == 'Use "cocoa" — 2 tbsp of it.\nOr café crème 😀.'
    assert reader.value()["options"] == [{"label": "Skip it"}]


def test_nothing_is_emitted_while_could_mean_streams() -> None:
    out, _ = read_all(['{"could_mean": ["i', '4", "i5"', "], ", '"reply": "Use', ' it"'])
    assert out == ["", "", "", "Use", " it"]


def test_a_split_inside_an_escape_waits_for_the_whole_character() -> None:
    escaped = json.dumps({"could_mean": [], "reply": 'a "b" é \U0001f600', "edits": []})  # ASCII escapes
    assert "\\ud83d\\ude00" in escaped
    for cut in range(len(escaped)):
        out, reader = read_all([escaped[:cut], escaped[cut:]])
        assert "".join(out) == 'a "b" é 😀', cut


def test_a_split_inside_a_multibyte_character_waits_for_its_bytes() -> None:
    raw = ANSWER.encode()
    for cut in range(len(raw)):
        out, _ = read_all([raw[:cut], raw[cut:]])
        assert "".join(out) == 'Use "cocoa" — 2 tbsp of it.\nOr café crème 😀.', cut


def test_the_whole_answer_needs_the_json_to_close() -> None:
    _, reader = read_all([ANSWER[:-1]])
    with pytest.raises(ValueError):
        reader.value()


# ---------- IdFilter (§6.7, §14.1) ----------

LABELS = {
    "i4": "dark chocolate",
    "i12": "flaky salt",
    "i1": "butter",
    "e2": "fine-mesh sieve",
    "g1": "the batter",
    "r8": "8-inch square pan",
    "n1": "coconut oil",
}


def stream_through(chunks: list[str], labels: dict[str, str] = LABELS) -> tuple[list[str], IdFilter]:
    ids = IdFilter(labels)
    out = [ids.feed(c) for c in chunks]
    out.append(ids.end())
    return out, ids


def test_a_parenthesised_id_goes_with_its_brackets_and_the_space_before() -> None:
    assert clean_ids("the dark chocolate (i4) makes it rich.", LABELS) == ("the dark chocolate makes it rich.", 1)
    assert clean_ids("Sift (e2, {r8}) first.", LABELS) == ("Sift first.", 1)


def test_a_bare_id_or_placeholder_becomes_its_words() -> None:
    assert clean_ids("Grease the {r8} and melt i1.", LABELS) == ("Grease the 8-inch square pan and melt butter.", 2)
    assert clean_ids("Stir {n1} into g1.", LABELS) == ("Stir coconut oil into the batter.", 2)


def test_an_unknown_id_is_removed_and_ordinary_words_are_kept() -> None:
    assert clean_ids("Add i99 now.", LABELS) == ("Add  now.", 1)
    assert clean_ids("in 9x13 or 2 eggs (about 100 g) at 350°F; e.g. i.e.", LABELS) == (
        "in 9x13 or 2 eggs (about 100 g) at 350°F; e.g. i.e.",
        0,
    )


@pytest.mark.parametrize(
    "chunks",
    [
        ["the dark chocolate (i", "4) makes"],
        ["the dark chocolate ", "(i4) makes"],
        ["the dark chocolate", " (", "i4", ")", " makes"],
    ],
)
def test_ids_split_across_deltas(chunks: list[str]) -> None:
    out, ids = stream_through(chunks)
    assert "".join(out) == "the dark chocolate makes"
    assert ids.removed == 1


def test_i1_is_held_until_it_cant_become_i12() -> None:
    out, _ = stream_through(["Sprinkle i1", "2 on top."])
    assert out == ["Sprinkle ", "flaky salt on top.", ""]


def test_an_open_placeholder_is_held_until_it_closes() -> None:
    out, _ = stream_through(["Grease the {r", "8} well."])
    assert out == ["Grease the ", "8-inch square pan well.", ""]


def test_a_held_id_is_released_at_the_end() -> None:
    out, _ = stream_through(["Melt the i1"])
    assert out == ["Melt the ", "butter"]


def test_words_that_only_look_like_an_id_start_are_released_with_the_next_delta() -> None:
    out, ids = stream_through(["Whisk the e", "ggs in (about ", "a minute)."])
    assert "".join(out) == "Whisk the eggs in (about a minute)."
    assert out[0] == "Whisk the "
    assert ids.removed == 0


def test_an_id_like_run_after_a_released_word_stays_part_of_that_word() -> None:
    # "Ra" can't start an id, so it goes out at once; "g1" then continues the word "Rag1".
    out, ids = stream_through(["Mix the Ra", "g1 well, then i1."])
    assert "".join(out) == "Mix the Rag1 well, then butter."
    assert ids.removed == 1


def test_option_labels_are_cleaned_too() -> None:
    assert clean_ids("Skip the sieve (e2)", LABELS) == ("Skip the sieve", 1)
    assert clean_ids("Use n1", LABELS) == ("Use coconut oil", 1)
