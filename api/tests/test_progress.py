"""Processing's progress: one save per 5 s, each window's finished thinking in full first, then counts
(spec §6)."""

from recipes_api.progress import ProgressBatcher, json_counts, window_text, writing_text


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def make() -> tuple[ProgressBatcher, Clock, list[str]]:
    clock = Clock()
    saved: list[str] = []
    return ProgressBatcher(saved.append, clock=clock), clock, saved


def test_each_five_second_window_saves_all_of_its_finished_thinking() -> None:
    batcher, clock, saved = make()

    clock.now = 1.0
    batcher.thinking("I'm reading the ingredient list. ")
    clock.now = 3.0
    batcher.thinking("The flour is 260 grams.\n\n")
    assert saved == []  # nothing before 5 s

    clock.now = 5.2
    batcher.thinking("Next the")
    assert saved == ["I'm reading the ingredient list. The flour is 260 grams."]

    clock.now = 7.0
    batcher.thinking(" milk, 200 ml. ")
    clock.now = 10.3
    batcher.thinking("Then the eggs.")
    assert saved[-1] == "Next the milk, 200 ml. Then the eggs."
    assert len(saved) == 2


def test_window_text_keeps_every_paragraph_and_drops_blank_lines() -> None:
    assert window_text("One. Two!\n\n") == "One. Two!"
    assert window_text("Reading the list\n\nThe salt is   Diamond Crystal.") == (
        "Reading the list\nThe salt is Diamond Crystal."
    )
    assert window_text("   ") == ""


def test_a_long_window_is_never_cut() -> None:
    words = "The garlic is roasted in the milk and oil, which counts as a prep note. " * 10
    assert window_text(words) == words.strip()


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
    assert saved == ["Fixing what the checks found…", "I need to re-check the refs. Then the steps."]


def test_a_rewrite_shows_the_step_being_written_with_its_links_as_words() -> None:
    labels = {"r1": "the chocolate", "r2": "8×8 square pan"}
    assert writing_text('{"meth', labels) == "Writing the steps…"
    assert writing_text('{"method":[{"text":"Line the {r2} with', labels) == "Step 1: Line the 8×8 square pan with"
    # A substep, an escaped quote, and a placeholder still arriving.
    partial = '{"method":[{"text":"Line it.","substeps":["Melt {r1} \\"slowly\\" until {r'
    assert writing_text(partial, labels) == 'Step 1: Melt the chocolate "slowly" until'
    assert writing_text('{"method":[{"text":"a","substeps":[]},{"text":"Heat the \\u00', labels) == "Step 2: Heat the"
    # Long text keeps its end, from a word start; Beginner's new links after the steps don't show.
    long = writing_text('{"method":[{"text":"' + "word " * 80 + "end", labels)
    assert long.startswith("Step 1: …word") and long.endswith("end") and len(long) <= len("Step 1: …") + 220
    assert writing_text('{"method":[{"text":"Bake it.","substeps":[]}],"new_refs":[{"id":"r3', labels) == "Step 1: Bake it."
