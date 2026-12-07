"""Processing's progress: one save per 5 s, the latest thinking sentence first, then counts
(spec §6)."""

from recipes_api.progress import MAX_CHARS, ProgressBatcher, json_counts, latest_sentence


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def make() -> tuple[ProgressBatcher, Clock, list[str]]:
    clock = Clock()
    saved: list[str] = []
    return ProgressBatcher(saved.append, clock=clock), clock, saved


def test_the_latest_finished_sentence_is_saved_once_every_five_seconds() -> None:
    batcher, clock, saved = make()

    clock.now = 1.0
    batcher.thinking("I'm reading the ingredient list. ")
    clock.now = 3.0
    batcher.thinking("The flour is 260 grams.\n\n")
    assert saved == []  # nothing before 5 s

    clock.now = 5.2
    batcher.thinking("Next the")
    assert saved == ["The flour is 260 grams."]

    clock.now = 7.0
    batcher.thinking(" milk, 200 ml. ")
    clock.now = 10.3
    batcher.thinking("Then the eggs.")
    assert saved[-1] == "Then the eggs."
    assert len(saved) == 2


def test_latest_sentence_skips_blank_lines_and_headings_run_together() -> None:
    assert latest_sentence("One. Two!\n\n") == "Two!"
    assert latest_sentence("Reading the list\n\nThe salt is   Diamond Crystal.") == (
        "The salt is Diamond Crystal."
    )
    assert latest_sentence("   ") == ""


def test_a_long_sentence_is_cut_at_a_word_boundary() -> None:
    words = "The garlic is roasted in the milk and oil, which counts as a prep note" * 3 + "."
    shown = latest_sentence(words)
    assert len(shown) <= MAX_CHARS
    assert shown.endswith("…")
    assert words.startswith(shown[:-1])
    assert words[len(shown) - 1] in " ,;:"  # the cut falls between words
    assert MAX_CHARS - 20 < len(shown)


def test_a_batch_ends_at_a_finished_sentence_and_the_rest_waits() -> None:
    batcher, clock, saved = make()
    batcher.thinking("One sentence. And half of anoth")
    clock.now = 5.0
    batcher.thinking("er")
    assert saved == ["One sentence."]
    batcher.flush()  # the end of the call: the unfinished sentence is shown too
    assert saved[-1] == "And half of another"


def test_a_quiet_interval_saves_the_same_text_again() -> None:
    # Keeps the stage's last-progress time moving.
    batcher, clock, saved = make()
    batcher.thinking("Thinking about the pan.")
    clock.now = 5.0
    batcher.thinking("")
    clock.now = 10.0
    batcher.thinking("still")
    assert saved == ["Thinking about the pan.", "Thinking about the pan."]


def test_once_the_json_arrives_the_progress_shows_counts_in_schema_order() -> None:
    batcher, clock, saved = make()
    batcher.json('{"title": "Pão de Queijo", "groups": [{"id": "g1", "lines": [{"item_plural": "x"}')
    clock.now = 5.0
    batcher.json(', {"item_plural": "y"}]}], "refs": [{"convection": 0}')
    assert saved == ["Ingredients: 2 · Links: 1"]

    clock.now = 10.0
    batcher.json('], "method": [{"text": "a", "substeps": []}, {"text": "b", "substeps": []}')
    assert saved[-1] == "Ingredients: 2 · Links: 1 · Steps: 2"


def test_counts_before_any_list_has_started() -> None:
    assert json_counts('{"title": "x"') == "Writing out the recipe…"


def test_a_retry_starts_its_counts_again() -> None:
    batcher, clock, saved = make()
    batcher.json('{"groups": [{"item_plural": "a"}')
    batcher.start_attempt("Fixing what the checks found…")
    assert saved == ["Fixing what the checks found…"]  # shown at once, in place of the counts
    batcher.flush()
    assert saved[-1] == "Fixing what the checks found…"


def test_a_retry_label_is_not_lost_in_the_next_thought() -> None:
    batcher, clock, saved = make()
    batcher.start_attempt("Fixing what the checks found…")
    clock.now = 3.0
    batcher.thinking("I need to re-check the refs.")
    batcher.thinking(" Then the steps. And")
    clock.now = 5.0
    batcher.thinking(" more")
    assert saved == ["Fixing what the checks found…", "Then the steps."]
