"""The AI SDK UI message stream Recipe chat speaks (spec-reader-chat §5.3, §6.6, §6.7).

The route yields `event(part)` for each part, then `DONE`, from a FastAPI path operation with
`response_class=EventSourceResponse` and the `stream_headers` dependency. Each part is one SSE `data: <json>`
event; FastAPI adds its `: ping` comment every 15 s while the generator is idle, which `ai`'s
`parseJsonEventStream` skips (the web's `streamContract.test.ts` proves it on the golden files in
`web/src/reader/chat/fixtures/`). The part names are checked against the pinned `ai` 7.1.4's
`uiMessageChunkSchema`. Not vercel/ai's `next-fastapi` example, which speaks the old `0:` format.

Two filters sit between the model's JSON and the Reader:

- `ReplyReader` reads the growing JSON (`jiter`, `partial_mode="trailing-strings"`) and hands back
  only the new characters of `reply` (`could_mean` comes first and is never shown).
- `IdFilter` keeps ids from ever reaching the Reader: a parenthesised id goes with its brackets
  and the space before it, a bare id or a `{rN}`/`{nN}` placeholder becomes its display words,
  and a trailing fragment that could still grow into one (`i1` before `i12`, an open `{r`) is held
  until the next delta or the end. `clean_ids` runs the same rules on a whole string (the stored
  reply, Option labels).
"""

import json
import re
from collections.abc import Iterable, Mapping
from typing import Any, Literal

import jiter
from fastapi import Response
from fastapi.sse import KEEPALIVE_COMMENT, ServerSentEvent, format_sse_event

# The response's header, beside FastAPI's own `text/event-stream`, `Cache-Control` and
# `X-Accel-Buffering`. Set by the `stream_headers` dependency: an SSE path operation's body runs
# only once the response has started, too late for headers.
HEADERS = {"x-vercel-ai-ui-message-stream": "v1"}
# The one text part of a reply.
TEXT_ID = "reply"

Part = dict[str, Any]


def stream_headers(response: Response) -> None:
    """A dependency for the chat's streaming routes (`dependencies=[Depends(stream_headers)]`):
    the UI message stream's header."""
    response.headers.update(HEADERS)


DataName = Literal["options", "switch-scale", "chat-edits", "edits-failed", "chat-state"]


# ---------- the parts (§5.3) ----------


def start(message_id: str, metadata: Mapping[str, Any]) -> Part:
    """The first part: the reply's id, and the counts with this call counted (`chat_key` too on
    an anonymous chat's first call)."""
    return {"type": "start", "messageId": message_id, "messageMetadata": dict(metadata)}


def text_start(text_id: str = TEXT_ID) -> Part:
    return {"type": "text-start", "id": text_id}


def text_delta(delta: str, text_id: str = TEXT_ID) -> Part:
    return {"type": "text-delta", "id": text_id, "delta": delta}


def text_end(text_id: str = TEXT_ID) -> Part:
    return {"type": "text-end", "id": text_id}


def data(name: DataName, payload: Mapping[str, Any]) -> Part:
    """`data-options`, `data-switch-scale`, `data-chat-edits`, `data-edits-failed` or
    `data-chat-state`."""
    return {"type": f"data-{name}", "data": dict(payload)}


def metadata(counts: Mapping[str, Any]) -> Part:
    """The corrected counts, when the call turned out free or failed (§10.3)."""
    return {"type": "message-metadata", "messageMetadata": dict(counts)}


def finish() -> Part:
    return {"type": "finish"}


def error(text: str) -> Part:
    """A failure during the stream: the panel's copy (§3.3), never provider details."""
    return {"type": "error", "errorText": text}


def event(part: Part) -> ServerSentEvent:
    """One part as the SSE event the route yields: `data: <compact json>`."""
    return ServerSentEvent(raw_data=json.dumps(part, ensure_ascii=False, separators=(",", ":")))


# The stream's end, after `finish` or `error`.
DONE = ServerSentEvent(raw_data="[DONE]")
# Stands for FastAPI's keep-alive comment in `wire_bytes`.
PING: Literal["ping"] = "ping"


def wire_bytes(items: Iterable[ServerSentEvent | Literal["ping"]]) -> bytes:
    """The exact bytes FastAPI's `EventSourceResponse` sends for these events (as the route
    yields them: `event(part)`s and `DONE`), with `PING` as its `: ping` keep-alive comment. For
    the golden stream files the web's contract test reads."""
    return b"".join(
        KEEPALIVE_COMMENT if isinstance(item, str) else format_sse_event(data_str=item.raw_data) for item in items
    )


# ---------- the reply's words out of the growing JSON (§6.6) ----------


class ReplyReader:
    """Feed it the answer's JSON text deltas; it returns the new characters of `reply` as they
    arrive (nothing while `could_mean` streams). `value()` is the whole answer once it closes."""

    def __init__(self) -> None:
        self._buf = bytearray()
        self._reply = ""
        self._closed = False

    def feed(self, delta: str | bytes) -> str:
        self._buf += delta.encode() if isinstance(delta, str) else delta
        if self._closed:
            return ""
        try:
            partial = jiter.from_json(bytes(self._buf), partial_mode="trailing-strings")
        except ValueError:
            return ""
        if not isinstance(partial, dict) or not isinstance(partial.get("reply"), str):
            return ""
        reply: str = partial["reply"]
        # The reply has closed once a later field has begun.
        self._closed = list(partial)[-1] != "reply"
        if not reply.startswith(self._reply):  # never expected: a partial string only grows
            return ""
        new, self._reply = reply[len(self._reply) :], reply
        return new

    @property
    def reply(self) -> str:
        """The reply so far."""
        return self._reply

    def value(self) -> Any:
        """The whole answer. Raises ValueError if the JSON hasn't closed or isn't valid."""
        return jiter.from_json(bytes(self._buf))


# ---------- the id filter (§6.7) ----------

_ID = r"(?:\{[iegrn]\d+\}|[iegrn]\d+)"
# "(i4)", "({r8})", "(i4, i5)", with one whitespace before it.
_PARENTHESISED = re.compile(rf"\s?\(\s*{_ID}(?:\s*,\s*{_ID})*\s*\)")
_BRACED = re.compile(r"\{([iegrn]\d+)\}")
_BARE = re.compile(r"(?<![A-Za-z0-9_])([iegrn]\d+)(?![A-Za-z0-9_])")
_WORD_CHAR = re.compile(r"[A-Za-z0-9_]")
# Suffixes that could still grow into something the filter changes.
_OPEN_PARENTHESIS = re.compile(r"\s?\([\s,{}iegrn0-9]*")
_OPEN_BRACE = re.compile(r"\{(?:[iegrn]\d*)?")
_BARE_START = re.compile(r"[iegrn]\d*")
# Longest held fragment: more than this can't be one id list in brackets.
_MAX_HOLD = 40


class IdFilter:
    """The streaming id filter. `labels` maps each id the Reader may see mentioned (line ids
    `iN`, Equipment ids `eN`, group ids `gN`, placeholders `rN`/`nN`) to its display words; an
    unknown id is removed. `removed` counts what was taken out or replaced, for the log."""

    def __init__(self, labels: Mapping[str, str]) -> None:
        self.labels = labels
        self.removed = 0
        self._held = ""
        # The last character released: a bare id at the start of the next piece is part of a
        # word when it follows a letter ("Mix the Ra" then "g1 ..." is "Rag1", not an id).
        self._before = ""

    def feed(self, text: str) -> str:
        buf = self._held + text
        hold = _hold_from(buf)
        self._held = buf[hold:]
        return self._clean(buf[:hold])

    def end(self) -> str:
        """Releases whatever is held, cleaned."""
        held, self._held = self._held, ""
        return self._clean(held)

    def _clean(self, text: str) -> str:
        def drop(_: re.Match[str]) -> str:
            self.removed += 1
            return ""

        def words(m: re.Match[str]) -> str:
            self.removed += 1
            return self.labels.get(m.group(1), "")

        def bare(m: re.Match[str]) -> str:
            if m.start() == 0 and _WORD_CHAR.fullmatch(self._before):
                return m.group(0)
            return words(m)

        text = _PARENTHESISED.sub(drop, text)
        text = _BRACED.sub(words, text)
        text = _BARE.sub(bare, text)
        if text:
            self._before = text[-1]
        return text


def _hold_from(buf: str) -> int:
    """Where the trailing fragment that could still grow into an id begins (len(buf) if none)."""
    viable = []
    paren = buf.rfind("(")
    if paren >= 0:
        begin = paren - 1 if paren > 0 and buf[paren - 1].isspace() else paren
        if _OPEN_PARENTHESIS.fullmatch(buf[begin:]):
            viable.append(begin)
    brace = buf.rfind("{")
    if brace >= 0 and _OPEN_BRACE.fullmatch(buf[brace:]):
        viable.append(brace)
    run = len(buf)
    while run > 0 and (buf[run - 1].isalnum() or buf[run - 1] == "_"):
        run -= 1
    if run < len(buf) and _BARE_START.fullmatch(buf[run:]):
        viable.append(run)
    if buf and buf[-1].isspace():
        viable.append(len(buf) - 1)  # might be the space before "(i4)"
    return min((at for at in viable if len(buf) - at <= _MAX_HOLD), default=len(buf))


def clean_ids(text: str, labels: Mapping[str, str]) -> tuple[str, int]:
    """A whole string through the id filter: the clean text and how many ids were removed."""
    ids = IdFilter(labels)
    clean = ids.feed(text) + ids.end()
    return clean, ids.removed
