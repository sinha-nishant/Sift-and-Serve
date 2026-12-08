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

import math
import re
import time
from collections.abc import Callable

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
            self.text = json_counts(self._json)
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
