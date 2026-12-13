"""Chat edits (spec-reader-chat §4, §6.3, §6.4, §9.2): the copy a Recipe chat edits, the ops the
model writes, and the applier that makes them, all-or-nothing. Plain Python on dicts, like
`edits.py`: no database, no HTTP, so the checks (`chat_checks.py`), the chat page and the prompt
build on it alone.

**The Version's content** is `publish.snapshot`'s shape: `content["recipe"]` (the Hobbyist
Recipe: `groups`, `equipment`, `base_pan`, `refs`, `method`, ...), `content["revisions"]`
(level → `{method, hobbyist_hash, new_refs, sources}`; Beginner's `new_refs` are its own
References, numbered after Hobbyist's), `content["scales"]` and `content["overrides"]`.

**The copy** (`recipe_chats.copy`, or the anonymous chat's signed blob) holds only what a chat
can change, as JSON:

- `groups`: the Version's Ingredient groups and lines, in the stored shapes (`recipe_model.Group`,
  `Line`, `Measure`). Amounts are at 1×, unrounded. A changed or added line has the model's
  measures with `source` and `source_note` None, `unit_plural` from the unit and `primary` from
  the first measure. An added line is appended to its group under its spare id.
- `equipment`: the Version's Equipment; an added item `{id, name, size: ""}` (no `type`:
  `scaling._equipment_type` infers it) is appended under its spare id.
- `refs`: the Version's Hobbyist References with the chat's changes: `change_time` rewrites a
  duration's or temperature's `min`/`max` in place; a chat-added Reference is appended with its
  renumbered id (an added line's `{kind: ingredient, target: <spare id>, fraction: 1}`, an added
  item's `{kind: equipment, ...}` likewise, a new time, temperature or size as Processing stores
  one: `{kind: duration, unit: "min"}`, `{kind: temperature, unit: "F", convection: 0}`,
  `{kind: size, unit: "inch"}`).
- `changed_times`: the Reference ids `change_time` touched, so the Author's per-Scale overrides
  skip them (§9.1).
- `methods`: level → the Method (`[{text, substeps}]`) of each Level that has Step edits or a
  rewrite, copied whole from that Level's Original on its first edit. A Step the `step` op
  rewrote may have more, fewer or other Sub-steps than its Original (never more or fewer Steps):
  everything that reads the copy goes by the copy's own Sub-steps.
- `added`: `{lines: [ids], equipment: [ids]}`, spare ids in the order they were added.
- `changed`: `{lines: [ids]}`, Original lines a `change_line` rewrote (a `restore_line` takes
  one off again).
- `dropped`: `{lines: [ids], equipment: [ids]}`. A dropped line or item stays in `groups` or
  `equipment`, so the page can still label a Reference to it (shown struck through).

An added item that is later dropped is in both `added` and `dropped`.

**Ids** (`ChatIds`) are fixed for the whole chat, so the schema's enums (and the compiled
grammar) stay the same: the Version's own line, group and Equipment ids (row ids, not 1..n),
5 spare line ids and 3 spare Equipment ids numbered after the largest, the duration and
temperature References, the Step places (`"5"`, `"5.1"`) and the Steps (`"5"`) of every Level.

**Whole Steps** (§6.3): a Step of a Technique span (`techniques.whole_steps`; the spans the turn
reads, `technique_steps`) is rewritten only whole, by the `step` op (its text and its whole
Sub-step list, so Sub-steps may be dropped, added or reordered) or kept whole (`keep` at "5"). A
`step_text` or a `keep` on any of its places but the Step is refused (`technique_step`). Outside
spans, and in a chat without spans, `step_text` stays, and `step` works on any Step too.

**The applier** (`apply_turn`) runs one turn's ops on a deep copy and numbers the turn's new
References. It refuses (`Refused`, findings by name, each item a sentence for the retry's
prompt) rather than raise, and refuses the whole turn on any finding. The checks on the edited
Steps (blank text, undeclared `{nN}`, the soft checks) are `chat_checks.py`'s.
"""

import copy
import re
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator

from recipes_api.number_refs import number_ref
from recipes_api.parse_checks import PLACEHOLDER
from recipes_api.revision_checks import NEW_PLACEHOLDER
from recipes_api.revision_store import valid_new_ref
from recipes_api.scaling import FACTORS, QUARTER_CUP, TSP, VOLUME_PLURAL

LEVELS = ("hobbyist", "beginner", "expert")
LEVEL_STATES = ("none", "own_edits", "rewritten", "stale")
# The states whose Level shows the copy's Method; any other shows its Original (§9.2).
OWN_METHOD = ("own_edits", "rewritten")
SPARE_LINES = 5
SPARE_EQUIPMENT = 3
TIME_KINDS = ("duration", "temperature")
# The kinds of Reference a chat may add in Step text (`NewRef`), and the units the model writes.
NEW_REF_KINDS = ("duration", "temperature", "size")
NEW_REF_UNITS = ("min", "F", "inch")
MEASURE_UNITS = {"weight": ("g",), "volume": ("tsp", "tbsp", "cup"), "count": ("", "large")}
# The ops a Level rewrite may use (§6.2).
STEP_OPS = ("step_text", "step", "change_time")
# The ops that write Step text.
TEXT_OPS = ("step_text", "step")

Copy = dict[str, Any]
Content = Mapping[str, Any]
Method = list[dict[str, Any]]
Findings = dict[str, list[str]]


# ---------- the ops ----------


class _Op(BaseModel):
    model_config = ConfigDict(extra="forbid")


class MeasureIn(_Op):
    kind: Literal["weight", "volume", "count"]
    min: float
    max: float
    unit: Literal["g", "tsp", "tbsp", "cup", "", "large"]


class NewRef(_Op):
    """A brand-new time, temperature or size in Step text, declared as `{nN}` (§6.2): the
    model's, or one the number review made (§7.6)."""

    id: str
    kind: Literal["duration", "temperature", "size"]
    min: float
    max: float
    unit: str


class ChangeLine(_Op):
    op: Literal["change_line"]
    line: str
    item: str
    prep_note: str
    measures: list[MeasureIn]
    liquid: bool


class DropLine(_Op):
    op: Literal["drop_line"]
    line: str


class AddLine(_Op):
    op: Literal["add_line"]
    line: str
    group: str
    item: str
    prep_note: str
    measures: list[MeasureIn]
    liquid: bool
    ref: str


class RestoreLine(_Op):
    op: Literal["restore_line"]
    line: str


class DropEquipment(_Op):
    op: Literal["drop_equipment"]
    equipment: str


class AddEquipment(_Op):
    op: Literal["add_equipment"]
    equipment: str
    name: str
    ref: str


class RestoreEquipment(_Op):
    op: Literal["restore_equipment"]
    equipment: str


class StepText(_Op):
    op: Literal["step_text"]
    place: str
    text: str


class StepWhole(_Op):
    """A whole Step rewritten as one unit (§6.3): its own text and its whole Sub-step list, which
    may drop, add or reorder Sub-steps (none at all, too). `place` is a Step ("3"). The model
    writes it in `step_text`'s shape, the whole Step in `text`, one line each (`whole_step`)."""

    op: Literal["step"]
    place: str
    text: str
    substeps: list[str]

    @model_validator(mode="before")
    @classmethod
    def _from_lines(cls, data: Any) -> Any:
        return whole_step(data) if isinstance(data, Mapping) else data


# A number or bullet a line copied from the page's layout: "Step 3:", "3.", "3.1:", "3.1)", "- ",
# "* ". A number needs its mark and a space ("3. Stir"), so "2 eggs" or "1.5 cups" stays; "Step N"
# needs its mark then a space or the line's end, or the line's end alone, so "Step 2 minutes later
# stir", "Step 1.5 cups flour" and "Step 2-3 minutes later stir" stay.
LINE_NUMBER = re.compile(r"^\s*(?:step\s+\d+(?:\.\d+)*\s*(?:[:.)\-–](?:\s+|$)|$)|\d+(?:\.\d+)*\s*[:.)]\s+|\d+(?:\.\d+)*[:)](?!\d)|[-*•]\s+)", re.I)


def _unnumbered(line: str) -> str:
    """A line of a `step` op without a number or bullet copied in front of it."""
    return LINE_NUMBER.sub("", line, count=1).strip()


def whole_step(raw: Mapping[str, Any]) -> dict[str, Any]:
    """A `step` op as the model writes it, `{op, place, text}` with the whole Step in `text` (its
    own text on the first line, then each Sub-step on its own line, in order), as the op is kept:
    `{op, place, text, substeps}`. Blank lines are dropped, and a number or bullet copied in
    front of a line ("Step 3:", "3.1:", "- ") is taken off (`LINE_NUMBER`). One with `substeps`
    already is as it is; any other op too."""
    out = dict(raw)
    if out.get("op") != "step" or "substeps" in out or not isinstance(out.get("text"), str):
        return out
    lines = [_unnumbered(line) for line in out["text"].split("\n")]
    lines = [line for line in lines if line]
    return {**out, "text": lines[0] if lines else "", "substeps": lines[1:]}


class ChangeTime(_Op):
    op: Literal["change_time"]
    ref: str
    min: float
    max: float


class Keep(_Op):
    """An explicit "no change" for a place: it applies nothing, but says the place was read and
    stays right for the change (`chat_checks`' coverage check)."""

    op: Literal["keep"]
    place: str


Op = Annotated[
    ChangeLine
    | DropLine
    | AddLine
    | RestoreLine
    | DropEquipment
    | AddEquipment
    | RestoreEquipment
    | StepText
    | StepWhole
    | ChangeTime
    | Keep,
    Field(discriminator="op"),
]
OP_MODELS: tuple[type[_Op], ...] = (
    ChangeLine,
    DropLine,
    AddLine,
    RestoreLine,
    DropEquipment,
    AddEquipment,
    RestoreEquipment,
    StepText,
    StepWhole,
    ChangeTime,
    Keep,
)
_OPS = TypeAdapter(list[Op])
_NEW_REFS = TypeAdapter(list[NewRef])


def parse_ops(raw: Sequence[Mapping[str, Any]]) -> list[Op]:
    """The model's `edits`, checked for shape (pydantic.ValidationError if they aren't)."""
    return _OPS.validate_python(list(raw))


def parse_new_refs(raw: Sequence[Mapping[str, Any]]) -> list[NewRef]:
    return _NEW_REFS.validate_python(list(raw))


# ---------- ids ----------


def _number(item_id: str) -> int:
    return int(item_id[1:])


def _sorted_places(places: Iterable[str]) -> list[str]:
    return sorted(places, key=lambda p: tuple(int(x) for x in p.split(".")))


def places_of(method: Sequence[Mapping[str, Any]]) -> list[str]:
    """A Method's places: "5" for Step 5's own text, "5.1" for its first Sub-step."""
    out = []
    for i, step in enumerate(method, 1):
        out.append(str(i))
        out += [f"{i}.{j}" for j in range(1, len(step["substeps"]) + 1)]
    return out


def original_method(content: Content, level: str) -> Method:
    """The Original Method at `level`: Hobbyist's from the Recipe, Beginner's and Expert's from
    their Revision (Hobbyist's when the Version has none for that Level)."""
    revision = content["revisions"].get(level) if level != "hobbyist" else None
    method: Method = revision["method"] if revision else content["recipe"]["method"]
    return method


def revision_ref_ids(content: Content, level: str | None = None) -> list[str]:
    """The Revisions' own References (Beginner's new durations and sizes), of one Level or all."""
    return [
        ref["id"]
        for name, revision in content["revisions"].items()
        if level is None or name == level
        for ref in revision.get("new_refs", [])
    ]


def _lines(groups: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    return [line for group in groups for line in group["lines"]]


@dataclass(frozen=True)
class ChatIds:
    """Every id a chat's ops may name, fixed for the chat (the schema's enums, §6.2)."""

    lines: list[str]
    groups: list[str]
    equipment: list[str]
    spare_lines: list[str]
    spare_equipment: list[str]
    times: list[str]
    places: list[str]
    steps: list[str] = field(default_factory=list)

    @classmethod
    def for_version(cls, content: Content) -> "ChatIds":
        recipe = content["recipe"]
        lines = [line["id"] for line in _lines(recipe["groups"])]
        equipment = [e["id"] for e in recipe["equipment"]]
        top_line = max((_number(x) for x in lines), default=0)
        top_item = max((_number(x) for x in equipment), default=0)
        places: set[str] = set()
        steps = 0
        for level in LEVELS:
            method = original_method(content, level)
            places.update(places_of(method))
            steps = max(steps, len(method))
        return cls(
            lines=lines,
            groups=[g["id"] for g in recipe["groups"]],
            equipment=equipment,
            spare_lines=[f"i{top_line + n}" for n in range(1, SPARE_LINES + 1)],
            spare_equipment=[f"e{top_item + n}" for n in range(1, SPARE_EQUIPMENT + 1)],
            times=[r["id"] for r in recipe["refs"] if r["kind"] in TIME_KINDS],
            places=_sorted_places(places),
            steps=[str(n) for n in range(1, steps + 1)],
        )


# ---------- the schema of each op ----------


def _enum(values: Sequence[str]) -> dict[str, Any]:
    return {"type": "string", "enum": list(values)}


def _object(properties: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


MEASURE_SCHEMA = _object(
    {
        "kind": _enum(("weight", "volume", "count")),
        "min": {"type": "number"},
        "max": {"type": "number"},
        "unit": _enum(("g", "tsp", "tbsp", "cup", "", "large")),
    }
)
NEW_REF_SCHEMA = _object(
    {
        "id": {"type": "string"},
        "kind": _enum(NEW_REF_KINDS),
        "min": {"type": "number"},
        "max": {"type": "number"},
        "unit": {"type": "string"},
    }
)


def op_schemas(ids: ChatIds) -> dict[str, dict[str, Any]]:
    """Each op's JSON schema by name, strict (every property required, no others), with its id
    fields as enums of the chat's ids. The prompt slice joins them in one `anyOf`."""
    text, number, boolean = {"type": "string"}, {"type": "number"}, {"type": "boolean"}
    measures = {"type": "array", "items": MEASURE_SCHEMA}
    lines = _enum([*ids.lines, *ids.spare_lines])
    equipment = _enum([*ids.equipment, *ids.spare_equipment])

    def op(op_name: str, /, **fields: Any) -> dict[str, Any]:
        return _object({"op": {"type": "string", "const": op_name}, **fields})

    return {
        "change_line": op("change_line", line=lines, item=text, prep_note=text, measures=measures, liquid=boolean),
        "drop_line": op("drop_line", line=lines),
        "add_line": op(
            "add_line",
            line=_enum(ids.spare_lines),
            group=_enum(ids.groups),
            item=text,
            prep_note=text,
            measures=measures,
            liquid=boolean,
            ref=text,
        ),
        "restore_line": op("restore_line", line=lines),
        "drop_equipment": op("drop_equipment", equipment=equipment),
        "add_equipment": op("add_equipment", equipment=_enum(ids.spare_equipment), name=text, ref=text),
        "restore_equipment": op("restore_equipment", equipment=equipment),
        # `step` shares `step_text`'s branch, the whole Step in `text` one line each (`whole_step`):
        # a branch of its own, or a `substeps` array, makes the compiled grammar too large, and
        # the provider refuses every turn.
        "step_text": _object({"op": {"type": "string", "enum": ["step_text", "step"]}, "place": _enum(ids.places), "text": text}),
        "change_time": op("change_time", ref=_enum(ids.times), min=number, max=number),
        "keep": op("keep", place=_enum(ids.places)),
    }


# ---------- the copy and Level states ----------


def new_copy(content: Content) -> Copy:
    """A chat's copy before any edit: the Version's lines, Equipment and Hobbyist References."""
    recipe = content["recipe"]
    return {
        "groups": copy.deepcopy(recipe["groups"]),
        "equipment": copy.deepcopy(recipe["equipment"]),
        "refs": copy.deepcopy(recipe["refs"]),
        "changed_times": [],
        "methods": {},
        "added": {"lines": [], "equipment": []},
        "changed": {"lines": []},
        "dropped": {"lines": [], "equipment": []},
    }


def new_level_states(started_level: str | None = None) -> dict[str, str]:
    """Every Level at `none`: no Step edits of its own yet."""
    assert started_level is None or started_level in LEVELS
    return {level: "none" for level in LEVELS}


def shown_copy(chat_copy: Copy, level_states: Mapping[str, str]) -> Copy:
    """The copy as the page shows it (§9.2): a Level's Method only while its state is
    `own_edits` or `rewritten`. A stale Level's kept rewrite is left out, so a turn there reads
    and edits its Original Steps, not the stale ones."""
    methods = {level: m for level, m in chat_copy["methods"].items() if level_states.get(level, "none") in OWN_METHOD}
    return {**chat_copy, "methods": methods}


def has_edits(chat_copy: Copy) -> bool:
    return bool(
        chat_copy["changed_times"]
        or chat_copy["methods"]
        or chat_copy["changed"]["lines"]
        or any(chat_copy["added"].values())
        or any(chat_copy["dropped"].values())
    )


def next_level_states(
    states: Mapping[str, str], level: str, ops: Sequence[Op], rewrite_target: str | None = None
) -> dict[str, str]:
    """The Level states after an applied turn at `level` (§9.2). A passing rewrite sets its
    target `rewritten`; otherwise a turn with Step edits sets its own Level `own_edits`, and a
    Step edit at another Level or any drop turns every `rewritten` Level `stale`. An
    `own_edits` Level never goes stale."""
    after = {name: states.get(name, "none") for name in LEVELS}
    if rewrite_target is not None:
        after[rewrite_target] = "rewritten"
        return after
    step_edits = any(o.op in TEXT_OPS for o in ops)
    drops = any(o.op in ("drop_line", "drop_equipment") for o in ops)
    if step_edits or drops:
        for name, state in after.items():
            if state == "rewritten" and (drops or name != level):
                after[name] = "stale"
    if step_edits:
        after[level] = "own_edits"
    return after


# ---------- the applier ----------


@dataclass
class Applied:
    """A turn that applied: the new copy, the places its Step edits really changed at the turn's
    Level (not a `keep`, nor a `step_text` or `step` written out word for word; a `step` op's
    Step as "3"), the Steps among them a `step` op rewrote whole (`whole`), and the new
    References it numbered (`{nN}` → `rK`)."""

    copy: Copy
    places: list[str] = field(default_factory=list)
    numbered: dict[str, str] = field(default_factory=dict)
    whole: list[str] = field(default_factory=list)


@dataclass
class Refused:
    """A turn refused whole, with every problem found, by name (for the retry's prompt and
    `chat_turns.findings`)."""

    findings: Findings


class _Refusal(Exception):
    def __init__(self, check: str, message: str) -> None:
        super().__init__(message)
        self.check = check
        self.message = message


@dataclass
class _Turn:
    """What one turn's ops share while they run."""

    copy: Copy
    content: Content
    ids: ChatIds
    level: str
    factor: float
    technique_steps: frozenset[str] = frozenset()
    touched: set[str] = field(default_factory=set)
    places: list[str] = field(default_factory=list)
    whole: list[str] = field(default_factory=list)
    declared: dict[str, dict[str, Any]] = field(default_factory=dict)
    # Steps a `step` op addressed, and Steps one of whose places another op addressed.
    whole_steps: set[str] = field(default_factory=set)
    part_steps: set[str] = field(default_factory=set)

    @property
    def base_pan(self) -> str:
        return str(self.content["recipe"]["base_pan"]["equipment_id"])

    def original_line(self, line_id: str) -> dict[str, Any] | None:
        return next((x for x in _lines(self.content["recipe"]["groups"]) if x["id"] == line_id), None)

    def method(self) -> Method:
        """The turn's Level's Method as the copy has it now (its Original before any edit)."""
        found: Method = self.copy["methods"].get(self.level) or original_method(self.content, self.level)
        return found

    def line(self, line_id: str) -> dict[str, Any]:
        return next(x for x in _lines(self.copy["groups"]) if x["id"] == line_id)

    def touch(self, key: str, what: str) -> None:
        if key in self.touched:
            raise _Refusal("two_ops_on_one", f"{what} has more than one op this turn; send one.")
        self.touched.add(key)

    def declare(self, ref: str, value: dict[str, Any]) -> None:
        if not re.fullmatch(r"n\d+", ref):
            raise _Refusal("bad_new_ref", f"{ref!r} isn't a new placeholder id; use n1, n2 and so on.")
        if ref in self.declared:
            raise _Refusal("bad_new_ref", f"{ref} is declared twice this turn.")
        self.declared[ref] = value


def _known_line(turn: _Turn, op: str, line_id: str, *, restore: bool = False) -> dict[str, Any]:
    """An Original line, or an added one; refused when unknown, a spare not yet added, or
    dropped (unless restoring)."""
    if line_id in turn.ids.spare_lines and line_id not in turn.copy["added"]["lines"]:
        raise _Refusal("spare_not_added", f"{op} {line_id}: that line hasn't been added; add it with add_line first.")
    if line_id not in turn.ids.lines and line_id not in turn.ids.spare_lines:
        raise _Refusal("unknown_id", f"{op} {line_id}: there is no such line.")
    if not restore and line_id in turn.copy["dropped"]["lines"]:
        raise _Refusal("dropped_item", f"{op} {line_id}: that line was dropped; restore_line it first.")
    turn.touch(line_id, f"Line {line_id}")
    return turn.line(line_id)


def _known_item(turn: _Turn, op: str, item_id: str, *, restore: bool = False) -> dict[str, Any]:
    if item_id in turn.ids.spare_equipment and item_id not in turn.copy["added"]["equipment"]:
        raise _Refusal("spare_not_added", f"{op} {item_id}: that item hasn't been added; add it with add_equipment first.")
    if item_id not in turn.ids.equipment and item_id not in turn.ids.spare_equipment:
        raise _Refusal("unknown_id", f"{op} {item_id}: there is no such Equipment item.")
    if item_id == turn.base_pan:
        raise _Refusal("base_pan", f"{op} {item_id}: the Base pan can't be changed; point to a Scale that uses the pan instead.")
    if not restore and item_id in turn.copy["dropped"]["equipment"]:
        raise _Refusal("dropped_item", f"{op} {item_id}: that item was dropped; restore_equipment it first.")
    turn.touch(item_id, f"Equipment item {item_id}")
    return next(e for e in turn.copy["equipment"] if e["id"] == item_id)


def _next_spare(turn: _Turn, op: str, wanted: str, spares: list[str], added: list[str]) -> None:
    """Spare ids go to additions in order: `wanted` must be the next one not yet added."""
    free = [s for s in spares if s not in added]
    if not free:
        raise _Refusal("spare_ids", f"{op}: no more can be added in this chat.")
    if wanted != free[0]:
        raise _Refusal("spare_ids", f"{op} {wanted}: the next new id is {free[0]}; use that.")


def _stored_measures(turn: _Turn, op: str, measures: Sequence[MeasureIn]) -> list[dict[str, Any]]:
    """The model's measures (at the Reader's Scale) as stored: at 1×, unrounded."""
    out, kinds = [], set()
    for m in measures:
        if m.kind in kinds:
            raise _Refusal("measures", f"{op}: a line has at most one weight, one volume and one count.")
        kinds.add(m.kind)
        if m.unit not in MEASURE_UNITS[m.kind]:
            units = " or ".join(repr(u) for u in MEASURE_UNITS[m.kind])
            raise _Refusal("measures", f"{op}: a {m.kind} is in {units}, not {m.unit!r}.")
        if m.min <= 0 or m.max < m.min:
            raise _Refusal("measures", f"{op}: an amount must be more than 0, and a range must go up.")
        out.append(
            {
                "kind": m.kind,
                "min": m.min / turn.factor,
                "max": m.max / turn.factor,
                "unit": m.unit,
                "unit_plural": VOLUME_PLURAL[m.unit] if m.kind == "volume" else m.unit,
                "source": None,
                "source_note": None,
            }
        )
    return out


def _check_kinds(op: str, line_id: str, measures: list[dict[str, Any]], original: dict[str, Any] | None) -> None:
    kinds = {m["kind"] for m in measures}
    if original is not None:
        want = {m["kind"] for m in original["measures"]}
        if kinds != want:
            listed = ", ".join(sorted(want)) or "no measures"
            raise _Refusal("measure_kinds", f"{op} {line_id}: give the same kinds of measure as the line has ({listed}).")
        return
    # An added line: a weighed item (a volume of ¼ cup or more) needs its grams, so the
    # page's grams toggle keeps working.
    volume = next((m for m in measures if m["kind"] == "volume"), None)
    if volume is not None and "weight" not in kinds and volume["max"] * TSP[volume["unit"]] >= QUARTER_CUP:
        raise _Refusal("measure_kinds", f"{op} {line_id}: an item of ¼ cup or more needs its weight in grams too.")


def _change_line(turn: _Turn, o: ChangeLine) -> None:
    line = _known_line(turn, o.op, o.line)
    original = turn.original_line(o.line)
    measures = _stored_measures(turn, o.op, o.measures)
    _check_kinds(o.op, o.line, measures, original)
    item = o.item.strip()
    if not item:
        raise _Refusal("blank_item", f"{o.op} {o.line}: the item can't be empty.")
    if item != line["item"]:
        # The plural, brand and substitution note were about the old item.
        line.update(item_plural=item, brand="", substitution_note="")
    line.update(
        item=item,
        prep_note=o.prep_note.strip(),
        measures=measures,
        primary=measures[0]["kind"] if measures else "none",
        liquid=o.liquid,
    )
    if original is not None and o.line not in turn.copy["changed"]["lines"]:
        turn.copy["changed"]["lines"].append(o.line)


def _drop_line(turn: _Turn, o: DropLine) -> None:
    _known_line(turn, o.op, o.line)
    turn.copy["dropped"]["lines"].append(o.line)


def _restore_line(turn: _Turn, o: RestoreLine) -> None:
    line = _known_line(turn, o.op, o.line, restore=True)
    original = turn.original_line(o.line)
    if original is not None:
        line.clear()
        line.update(copy.deepcopy(original))
    turn.copy["changed"]["lines"] = [x for x in turn.copy["changed"]["lines"] if x != o.line]
    turn.copy["dropped"]["lines"] = [x for x in turn.copy["dropped"]["lines"] if x != o.line]


def _add_line(turn: _Turn, o: AddLine) -> None:
    turn.touch(o.line, f"Line {o.line}")
    if o.line not in turn.ids.spare_lines:
        raise _Refusal("spare_ids", f"{o.op} {o.line}: an added line takes a new id, not an existing line's.")
    _next_spare(turn, o.op, o.line, turn.ids.spare_lines, turn.copy["added"]["lines"])
    group = next((g for g in turn.copy["groups"] if g["id"] == o.group), None)
    if group is None:
        raise _Refusal("unknown_id", f"{o.op} {o.line}: there is no group {o.group}.")
    item = o.item.strip()
    if not item:
        raise _Refusal("blank_item", f"{o.op} {o.line}: the item can't be empty.")
    measures = _stored_measures(turn, o.op, o.measures)
    _check_kinds(o.op, o.line, measures, None)
    turn.declare(o.ref, {"kind": "ingredient", "target": o.line})
    group["lines"].append(
        {
            "id": o.line,
            "item": item,
            "item_plural": item,
            "brand": "",
            "prep_note": o.prep_note.strip(),
            "substitution_note": "",
            "optional": False,
            "liquid": o.liquid,
            "no_measure_phrase": "",
            "primary": measures[0]["kind"] if measures else "none",
            "measures": measures,
        }
    )
    turn.copy["added"]["lines"].append(o.line)


def _drop_equipment(turn: _Turn, o: DropEquipment) -> None:
    _known_item(turn, o.op, o.equipment)
    turn.copy["dropped"]["equipment"].append(o.equipment)


def _restore_equipment(turn: _Turn, o: RestoreEquipment) -> None:
    _known_item(turn, o.op, o.equipment, restore=True)
    turn.copy["dropped"]["equipment"] = [x for x in turn.copy["dropped"]["equipment"] if x != o.equipment]


def _add_equipment(turn: _Turn, o: AddEquipment) -> None:
    turn.touch(o.equipment, f"Equipment item {o.equipment}")
    if o.equipment == turn.base_pan:
        raise _Refusal("base_pan", f"{o.op} {o.equipment}: the Base pan can't be changed.")
    if o.equipment not in turn.ids.spare_equipment:
        raise _Refusal("spare_ids", f"{o.op} {o.equipment}: an added item takes a new id, not an existing item's.")
    _next_spare(turn, o.op, o.equipment, turn.ids.spare_equipment, turn.copy["added"]["equipment"])
    name = o.name.strip()
    if not name:
        raise _Refusal("blank_item", f"{o.op} {o.equipment}: the name can't be empty.")
    turn.declare(o.ref, {"kind": "equipment", "target": o.equipment})
    turn.copy["equipment"].append({"id": o.equipment, "name": name, "size": ""})
    turn.copy["added"]["equipment"].append(o.equipment)


def _known_place(turn: _Turn, op: str, place: str, *, whole: bool = False) -> None:
    """A place at the turn's Level (as the copy has it: a Step rewritten whole has its own
    Sub-steps), touched once. A place inside a Technique span's Step is addressed only whole:
    `whole` (a `step` op, or a `keep` at the Step)."""
    if place not in turn.ids.places and place not in turn.ids.steps:
        raise _Refusal("unknown_id", f"{op} {place}: there is no such step.")
    if place not in places_of(turn.method()):
        raise _Refusal("place_not_at_level", f"{op} {place}: there is no step {place} at this level.")
    step = place.partition(".")[0]
    if step in turn.technique_steps and not whole:
        raise _Refusal(
            "technique_step",
            f"{op} {place}: Step {step} is part of a technique, so it changes only whole: rewrite Step {step} with a"
            f' step op (its text and all its Sub-steps), or keep "{step}" if it stays right for the change.',
        )
    if whole:
        if step in turn.part_steps or step in turn.whole_steps:
            raise _Refusal("two_ops_on_one", f"Step {step} has more than one op this turn; send one.")
        turn.whole_steps.add(step)
    else:
        if step in turn.whole_steps:
            raise _Refusal("two_ops_on_one", f"Step {step} has more than one op this turn; send one.")
        turn.part_steps.add(step)
    turn.touch(f"place {place}", f"Step {place}")


def _keep(turn: _Turn, o: Keep) -> None:
    """A place that stays as it is (it addresses the place for coverage, §7.2): no Step edit.
    A keep at a Step ("3") keeps the whole Step."""
    _known_place(turn, o.op, o.place, whole="." not in o.place and o.place in turn.technique_steps)


def _unknown_placeholders(turn: _Turn, op: str, place: str, texts: Iterable[str]) -> None:
    known = {r["id"] for r in turn.copy["refs"]}
    if turn.level != "hobbyist":
        known |= set(revision_ref_ids(turn.content, turn.level))
    unknown = list(dict.fromkeys(f"r{n}" for text in texts for n in PLACEHOLDER.findall(text) if f"r{n}" not in known))
    if unknown:
        raise _Refusal("unknown_placeholder", f"{op} {place}: {', '.join('{' + r + '}' for r in unknown)} isn't in the recipe.")


def _edit_method(turn: _Turn) -> Method:
    """The turn's Level's Method in the copy, copied from its Original on its first edit."""
    methods = turn.copy["methods"]
    if turn.level not in methods:
        methods[turn.level] = copy.deepcopy(original_method(turn.content, turn.level))
    edited: Method = methods[turn.level]
    return edited


def _step(turn: _Turn, o: StepWhole) -> None:
    """A whole Step rewritten: its text and its whole Sub-step list (§6.3)."""
    if "." in o.place:
        raise _Refusal("unknown_id", f"{o.op} {o.place}: a step op takes a whole Step (\"{o.place.partition('.')[0]}\"), not a Sub-step.")
    _known_place(turn, o.op, o.place, whole=True)
    _unknown_placeholders(turn, o.op, o.place, [o.text, *o.substeps])
    n = int(o.place) - 1
    now = turn.method()[n]
    if o.text == now["text"] and list(o.substeps) == list(now["substeps"]):
        # Written out word for word (it addresses the Step for coverage, §7.2): no Step edit.
        return
    _edit_method(turn)[n] = {**now, "text": o.text, "substeps": list(o.substeps)}
    turn.places.append(o.place)
    turn.whole.append(o.place)


def _step_text(turn: _Turn, o: StepText) -> None:
    _known_place(turn, o.op, o.place)
    _unknown_placeholders(turn, o.op, o.place, [o.text])
    if o.text == place_text(turn.method(), o.place):
        # Written out word for word (it addresses the place for coverage, §7.2): no Step edit.
        return
    _set_place_text(_edit_method(turn), o.place, o.text)
    turn.places.append(o.place)


def _change_time(turn: _Turn, o: ChangeTime) -> None:
    ref = next((r for r in turn.copy["refs"] if r["id"] == o.ref and r["kind"] in TIME_KINDS), None)
    if ref is None:
        raise _Refusal("unknown_id", f"{o.op} {o.ref}: there is no such time or temperature.")
    turn.touch(f"ref {o.ref}", f"{{{o.ref}}}")
    if o.min <= 0 or o.max < o.min:
        raise _Refusal("bad_time", f"{o.op} {o.ref}: a time or temperature must be more than 0, and a range must go up.")
    if ref["kind"] == "temperature" and ref["convection"]:
        # The convection value keeps its distance from the conventional one.
        ref["convection"] = ref["convection"] + (o.min - ref["min"])
    ref["min"], ref["max"] = o.min, o.max
    if o.ref not in turn.copy["changed_times"]:
        turn.copy["changed_times"].append(o.ref)


OPERATIONS: dict[str, Callable[[_Turn, Any], None]] = {
    "change_line": _change_line,
    "drop_line": _drop_line,
    "add_line": _add_line,
    "restore_line": _restore_line,
    "drop_equipment": _drop_equipment,
    "add_equipment": _add_equipment,
    "restore_equipment": _restore_equipment,
    "step_text": _step_text,
    "step": _step,
    "change_time": _change_time,
    "keep": _keep,
}


def _number_new_refs(turn: _Turn, new_refs: Sequence[NewRef]) -> dict[str, str]:
    """Each declared and used `{nN}` becomes the next free `{rK}`, after every Reference in the
    copy and the Version's Revisions (§6.4); anything else written `{nN}` is left for the checks.
    A new time, temperature or size is stored as Processing stores one (`number_refs.number_ref`:
    minutes, °F with convection 0, inches); one whose unit can't be is left undeclared."""
    for ref in new_refs:
        value = number_ref(ref.kind, ref.min, ref.max, ref.unit)
        if (
            valid_new_ref(ref.model_dump(), NEW_REF_KINDS)
            and value is not None
            and ref.id not in turn.declared
            and re.fullmatch(r"n\d+", ref.id)
        ):
            turn.declared[ref.id] = value
    method = turn.copy["methods"].get(turn.level, [])
    written_places = changed_places(method, turn.places, turn.whole)
    written = [place_text(method, p) for p in written_places]
    used = {n for text in written for n in NEW_PLACEHOLDER.findall(text)}
    taken = [*(r["id"] for r in turn.copy["refs"]), *revision_ref_ids(turn.content)]
    next_number = max((_number(x) for x in taken), default=0) + 1
    mapping: dict[str, str] = {}
    for n_id, declared in turn.declared.items():
        if n_id not in used:
            continue
        r_id = f"r{next_number + len(mapping)}"
        mapping[n_id] = r_id
        if declared["kind"] in NEW_REF_KINDS:
            stored = {**declared, "fraction": 0.0, "convection": 0.0}
        else:  # an added line's or Equipment item's
            stored = {
                "kind": declared["kind"],
                "target": declared["target"],
                "fraction": 1.0,
                "min": 0.0,
                "max": 0.0,
                "unit": "",
                "convection": 0.0,
            }
        turn.copy["refs"].append({"id": r_id, **stored})

    def renumber(text: str) -> str:
        return NEW_PLACEHOLDER.sub(lambda m: f"{{{mapping[m[1]]}}}" if m[1] in mapping else m[0], text)

    for place in written_places:
        _set_place_text(method, place, renumber(place_text(method, place)))
    return mapping


def step_places(method: Method, step: str) -> list[str]:
    """A Step's places in a Method: "3", then "3.1", "3.2"... as it has them."""
    return [step, *(f"{step}.{k}" for k in range(1, len(method[int(step) - 1]["substeps"]) + 1))]


def changed_places(method: Method, places: Sequence[str], whole: Collection[str] = ()) -> list[str]:
    """The places a turn's Step edits wrote: each of `places`, a Step in `whole` as all of its
    places (its text and every Sub-step it has now)."""
    out: list[str] = []
    for place in places:
        out += step_places(method, place) if place in whole else [place]
    return list(dict.fromkeys(out))


def step_texts(method: Method, step: str) -> list[str]:
    """A Step's texts: its own, then each Sub-step's."""
    found = method[int(step) - 1]
    return [str(found["text"]), *(str(x) for x in found["substeps"])]


def place_text(method: Method, place: str) -> str:
    """The text at a place ("5" or "5.1") of a Method."""
    step_n, _, sub_n = place.partition(".")
    step = method[int(step_n) - 1]
    return str(step["substeps"][int(sub_n) - 1] if sub_n else step["text"])


def _set_place_text(method: Method, place: str, text: str) -> None:
    step_n, _, sub_n = place.partition(".")
    step = method[int(step_n) - 1]
    if sub_n:
        step["substeps"][int(sub_n) - 1] = text
    else:
        step["text"] = text


def apply_turn(
    chat_copy: Copy,
    original: Content,
    ops: Sequence[Op],
    new_refs: Sequence[NewRef],
    level: str,
    factor: float,
    technique_steps: Collection[str] = (),
) -> Applied | Refused:
    """One turn's ops made on a copy of `chat_copy`, all or nothing. Each op stops at its first
    problem, but every op is tried, so the findings list them all. `factor` is the Scale the
    Reader is at: the model's measures are divided by it. `technique_steps`: the Steps of the
    Technique spans the turn reads ("3"), which change only whole (`step` or `keep` at "3")."""
    if level not in LEVELS or factor not in FACTORS:
        raise ValueError(f"no Level {level!r} or Scale {factor!r}")
    turn = _Turn(
        copy.deepcopy(chat_copy), original, ChatIds.for_version(original), level, factor, frozenset(map(str, technique_steps))
    )
    findings: Findings = {}
    for o in ops:
        try:
            OPERATIONS[o.op](turn, o)
        except _Refusal as refusal:
            findings.setdefault(refusal.check, []).append(refusal.message)
    if findings:
        return Refused(findings)
    numbered = _number_new_refs(turn, new_refs)
    return Applied(turn.copy, turn.places, numbered, turn.whole)


def written_ops(ops: Sequence[Op], applied: Applied) -> list[Op]:
    """The ops of an applied turn less its `keep`s and its `step_text`s and `step`s that wrote a
    place out word for word: the ops that changed the copy, for the Level states and
    `data-chat-edits`. None at all: the turn changed nothing (§7.4)."""
    return [
        o for o in ops if not isinstance(o, Keep) and (not isinstance(o, (StepText, StepWhole)) or o.place in applied.places)
    ]


def edits_summary(ops: Sequence[Op], level: str) -> dict[str, Any]:
    """The `data-chat-edits` part's data for an applied turn (§5.3): how many lines and items
    it changed, added and removed, and the Level whose Steps it edited."""
    count = {name: sum(1 for o in ops if o.op == name) for name in OPERATIONS}
    return {
        "lines": {
            "changed": count["change_line"] + count["restore_line"],
            "added": count["add_line"],
            "removed": count["drop_line"],
        },
        "equipment": {
            "added": count["add_equipment"] + count["restore_equipment"],
            "removed": count["drop_equipment"],
        },
        "levels": [level] if count["step_text"] or count["step"] else [],
    }
