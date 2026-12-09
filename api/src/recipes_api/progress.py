"""Processing's progress text, saved once every 5 s (spec §6, Running and progress).

While the model thinks, its summarized thinking is collected, and each interval saves all of
the thinking that finished in that window (whole sentences, never cut short), in place of the
last window's. An unfinished sentence waits for the next window. Once the JSON starts
arriving, the progress shows counts in schema order: ingredients, links (References), steps.
The browser checks every 5 s and shows the latest save.

`ProgressBatcher` is fed the stream's deltas and calls `save(text)` at most once per interval
(and once more on `flush()` at the end). A save happens even when no new thinking arrived, so
the stage's last-progress time keeps moving while the call runs. The clock is injectable for
tests.
"""

import json
import math
import re
import time
from collections.abc import Callable, Mapping

from recipes_api.ai import UNAVAILABLE

INTERVAL_SECONDS = 5.0
_INGREDIENT = re.compile(r'"item_plural"')
_REFERENCE = re.compile(r'"convection"')
_STEP = re.compile(r'"substeps"')


def json_counts(partial_json: str) -> str:
    """Counts of what has fully arrived, in schema order: "Ingredients: 11 · Links: 16 · Steps: 3"
    (only the parts that have started). Counts the last key each object has."""
    parts = []
    if '"groups"' in partial_json:
        parts.append(f"Ingredients: {len(_INGREDIENT.findall(partial_json))}")
    if '"refs"' in partial_json:
        parts.append(f"Links: {len(_REFERENCE.findall(partial_json))}")
    method = partial_json.find('"method"')
    if method >= 0:
        parts.append(f"Steps: {len(_STEP.findall(partial_json, method))}")
    return " · ".join(parts) or "Writing out the recipe…"


_STRING = re.compile(r'"((?:[^"\\]|\\.)*)("?)(\s*:)?')
_PLACEHOLDER = re.compile(r"\{r(\d+)\}")
WRITING_CHARS = 220


def writing_text(partial_json: str, labels: Mapping[str, str]) -> str:
    """A Beginner or Expert answer as it is written: the step being written, its links as their
    words, the last WRITING_CHARS characters ("Step 3: …until the chocolate has melted"). The
    models answer without thinking at their effort, so this is their progress (spec §6)."""
    method = partial_json.find('"method"')
    if method < 0:
        return "Writing the steps…"
    # Beginner's new links and sources come after the steps: the line stays on the last step.
    end = min((i for i in (partial_json.find(k, method) for k in ('"new_refs"', '"sources"')) if i >= 0), default=None)
    partial_json = partial_json[:end]
    values = [
        m for m in _STRING.finditer(partial_json, method + len('"method"')) if not m[3]
    ]  # a key is followed by ":"; the rest are values
    steps = partial_json.count('"text"', method)
    if not values or not steps:
        return "Writing the steps…"
    raw = values[-1][1]
    raw = re.sub(r"\\u?[0-9a-fA-F]{0,3}$|\\$", "", raw)  # an escape cut off mid-stream
    try:
        text = json.loads(f'"{raw}"')
    except json.JSONDecodeError:
        text = raw
    text = re.sub(r"\{r?\d*$", "", text)  # a placeholder still arriving
    text = _PLACEHOLDER.sub(lambda m: labels.get(f"r{m[1]}", m[0]), " ".join(text.split()))
    if len(text) > WRITING_CHARS:
        cut = text[-WRITING_CHARS:]
        text = "…" + cut[cut.find(" ") + 1 :] if " " in cut else "…" + cut
    return f"Step {steps}: {text}" if text else f"Step {steps}"


class ProgressBatcher:
    def __init__(
        self,
        save: Callable[[str], None],
        clock: Callable[[], float] = time.monotonic,
        interval: float = INTERVAL_SECONDS,
    ) -> None:
        self._save = save
        self._clock = clock
        self._interval = interval
        self._last_save = clock()
        self._pending: list[str] = []
        self._json = ""
        self.text = ""
        # How the answer's JSON shows while it arrives: Processing's counts by default; a
        # Beginner or Expert rewrite shows the step being written (`writing_text`).
        self.render_json: Callable[[str], str] = json_counts

    def start_attempt(self, label: str) -> None:
        """A new call (the retry): say so now, in place of the last call's counts, and start
        the counts again from zero. Saved at once, so the next thought can't swallow it."""
        self._json = ""
        self._pending = []
        self.text = label
        self._last_save = self._clock()
        self._save(self.text)

    def retrying(self, delay: float) -> None:
        """The call failed and is retried after `delay` s (0 as the new attempt starts): say so
        now (which also moves the stage's last-progress time), and start the counts again for
        the next attempt."""
        self._json = ""
        self._pending = []
        wait = f" in {math.ceil(delay)} s" if delay >= 1 else ""
        self.text = f"{UNAVAILABLE} Trying again{wait}…"
        self._last_save = self._clock()
        self._save(self.text)

    def thinking(self, delta: str) -> None:
        self._pending.append(delta)
        self._maybe_save()

    def json(self, delta: str) -> None:
        self._json += delta
        self._maybe_save()

    def flush(self) -> None:
        """Save the current batch now, all of it (the end of a call)."""
        self._save_batch(whole=True)

    def _maybe_save(self) -> None:
        if self._clock() - self._last_save >= self._interval:
            self._save_batch(whole=False)

    def _save_batch(self, whole: bool) -> None:
        if self._json:
            self.text = self.render_json(self._json)
            self._pending = []
        else:
            pending = "".join(self._pending)
            # Mid-call, a batch ends at the last finished sentence; the rest waits for the next.
            cut = len(pending) if whole else _last_sentence_end(pending)
            if window := window_text(pending[:cut]):
                self.text = window
            self._pending = [pending[cut:]] if pending[cut:] else []
        self._last_save = self._clock()
        self._save(self.text)


_SENTENCE_END = re.compile(r"[.!?…](?=\s|$)|\n")


def _last_sentence_end(text: str) -> int:
    ends = [m.end() for m in _SENTENCE_END.finditer(text)]
    return ends[-1] if ends else 0


def window_text(text: str) -> str:
    """All of one window's thinking: each paragraph with its whitespace collapsed, blank lines
    dropped, paragraphs on their own lines. Nothing is cut."""
    paragraphs = (" ".join(line.split()) for line in text.split("\n"))
    return "\n".join(p for p in paragraphs if p)
