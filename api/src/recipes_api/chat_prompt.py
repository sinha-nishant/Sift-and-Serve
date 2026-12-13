"""Everything the Recipe chat model is sent (spec-reader-chat §6.2, §6.5, §6.8, §7.5, §9.3), built
in code and tested without a network.

- **Schemas:** a turn's answer (`turn_schema`), the edits-only retry (`edits_schema`) and the
  Level rewrite (`rewrite_schema`). Strict: every property required, no others, one union (the
  ops' `anyOf`). Their enums come from the Version (`ChatIds`, `offered_scales`, its Technique
  spans at the Level), never from the copy, so they stay the same for the whole chat and the
  compiled grammar stays cached.
- **The prompt**, laid out for the cache: the system prompt (`SYSTEM`) and the Original Recipe
  block (`original_block`), both cached system blocks (`system_blocks`), then the chat as
  append-only turns (`messages`) with one moving breakpoint on the newest user turn.
- **"Recipe now"** (`recipe_now`): the changes so far, sent with each user turn. It is stored
  with the turn, since an earlier turn is resent byte for byte (the cache reads it).
- **The retry** (`retry_messages`) and **the Level rewrite** (`REWRITE_SYSTEM`, `rewrite_input`).

Improve the answers through this design, the model and effort, never by adding prompt rules
for specific cases (§6.5).
"""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from anthropic.types import MessageParam, TextBlockParam

from recipes_api import ai
from recipes_api.chat_edits import (
    LEVELS,
    NEW_REF_KINDS,
    NEW_REF_UNITS,
    STEP_OPS,
    ChatIds,
    Content,
    Copy,
    Method,
    _object,
    op_schemas,
    original_method,
    place_text,
    step_places,
)
from recipes_api.reader import labels_at
from recipes_api.recipe_view import SCALE_LABELS, duration_text, inches_text, scale_view, size_text, temperature_text
from recipes_api.scaling import FACTORS, Overrides, Scale
from recipes_api.techniques import spans_at
from recipes_api.versions import overrides_from_json, scale_from_json

# New placeholder ids a turn may declare in `new_refs` (`{n1}`..`{n8}`): one per spare line and
# Equipment id is plenty.
NEW_REF_IDS = tuple(f"n{n}" for n in range(1, 9))
NO_SWITCH = "none"
NO_CHANGES = "No changes yet."
FAILED_NOTE = "These edits could not be applied; the recipe did not change."
TAPPED = "Reader tapped your option: "
TURN_PROPERTIES = ("could_mean", "reply", "techniques", "edits", "new_refs", "options", "switch_scale")

Findings = Mapping[str, Sequence[str]]


# ---------- the schemas ----------


def scale_choice(factor: float) -> str:
    """A Scale as `switch_scale` names it: "0.5", "1", "2"."""
    return f"{factor:g}"


def switch_factor(value: str) -> float | None:
    """The Scale a `switch_scale` answer names, or None for "none" (or anything else)."""
    return next((f for f in FACTORS if scale_choice(f) == value), None)


def _scale_key(factor: float) -> str:
    return str(float(factor))


def offered_scales(content: Content) -> list[float]:
    """The Scales the Version offers, from its stored Scales (so an unavailable ½× is left out)."""
    stored = content["scales"]
    return [f for f in FACTORS if _scale_key(f) in stored and stored[_scale_key(f)]["available"]]


def _new_refs_schema() -> dict[str, Any]:
    return {
        "type": "array",
        "items": _object(
            {
                "id": {"type": "string", "enum": list(NEW_REF_IDS)},
                "kind": {"type": "string", "enum": list(NEW_REF_KINDS)},
                "min": {"type": "number"},
                "max": {"type": "number"},
                "unit": {"type": "string", "enum": list(NEW_REF_UNITS)},
            }
        ),
    }


def _edits(ids: ChatIds, only: Sequence[str] | None = None) -> dict[str, Any]:
    ops = op_schemas(ids)
    chosen = [schema for name, schema in ops.items() if only is None or name in only]
    return {"type": "array", "items": {"anyOf": chosen}}


def techniques_schema(spans: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """The Technique spans the turn's change affects (§6.2), by id: an enum of the Level's span
    ids. A plain list, not objects: an array of objects with its own enums here makes the
    compiled grammar too large, and the provider refuses every turn."""
    return {"type": "array", "items": {"type": "string", "enum": [str(span["id"]) for span in spans]}}


def turn_schema(ids: ChatIds, scales: Sequence[float], spans: Sequence[Mapping[str, Any]] = ()) -> dict[str, Any]:
    """A turn's answer (§6.2), properties in streaming order: `could_mean` first, then `reply`
    (streamed), then `techniques` (only when the Level has Technique spans), `edits`,
    `new_refs`, `options` and `switch_scale`."""
    items = [*ids.lines, *ids.spare_lines, *ids.equipment, *ids.spare_equipment]
    properties: dict[str, Any] = {
        "could_mean": {"type": "array", "items": {"type": "string", "enum": items}},
        "reply": {"type": "string"},
    }
    if spans:
        properties["techniques"] = techniques_schema(spans)
    properties |= {
        "edits": _edits(ids),
        "new_refs": _new_refs_schema(),
        "options": {"type": "array", "items": _object({"label": {"type": "string"}})},
        "switch_scale": {"type": "string", "enum": [NO_SWITCH, *(scale_choice(f) for f in scales)]},
    }
    return _object(properties)


def edits_schema(ids: ChatIds) -> dict[str, Any]:
    """The edits-only retry (§7.5): the same op union, no reply."""
    return _object({"edits": _edits(ids), "new_refs": _new_refs_schema()})


def rewrite_schema(ids: ChatIds) -> dict[str, Any]:
    """The Level rewrite (§6.8): Step ops only (no `keep`: the rewrite has no coverage check)."""
    return _object({"edits": _edits(ids, STEP_OPS), "new_refs": _new_refs_schema()})


# ---------- the system prompt ----------

SYSTEM = """You are the kitchen helper on a recipe website. A Reader is looking at one recipe and chats with you about the equipment and ingredients they have, so that the recipe works in their kitchen.

What you may change, as edits to the Reader's own copy of the recipe: Ingredient lines (a swap, a new amount, a drop, an addition), Equipment (a drop, an addition), times and temperatures, and the Method words that follow from those changes, at the Reader's Level. Nothing else. You never change the Base pan or the Scales. When the Reader asks about a pan, a Scale that already bakes in that pan is the answer: say so and set switch_scale to that Scale, with no edits. If no Scale uses that pan, explain and make no edit.

How to answer:
- A plain question about the recipe: answer it, with no edits.
- A topic unrelated to this recipe: decline politely, with no edits.
- The Reader lacks something and names no alternative: explain briefly and offer exactly 2 options, with no edits yet.
- The Reader proposes an alternative that is badly unsuited: say why, and offer 2 other options, with no edits.
- The Reader proposes a workable alternative, or taps one of your options: make the change. Edit every Ingredient line, Equipment item and Method sentence it touches, and only those.
- When the message could be about more than one line or item and the fix differs between them, ask which: one option per item, plus "Both" for two, or "All of them" for more.
- An option is a short label the Reader can tap; the tap comes back to you as their next message. Give no options when there is nothing to choose.
- Keep the reply short and friendly, in plain words, no markdown. Never write ids or placeholders in the reply or in an option, and don't describe the edits line by line: the page shows them.

Your answer, in this order:
- could_mean: the ids of the lines and Equipment items the Reader's message could be about.
- reply: what the Reader reads.
- techniques (when the recipe lists Techniques): the ids of the ones your change affects; empty when none. Each Technique lists the job each tool does in it; when your change alters how a technique is done, a tool's job may change with it, so write what the new way needs from that tool.
- edits: the ops below; empty when nothing changes.
- new_refs: new times, temperatures or sizes written in Step text; usually empty.
- options: the options to tap; usually empty.
- switch_scale: "none", or the Scale to switch to for a pan.

The ops, by the ids in the recipe:
- change_line: rewrite a line in place (item, prep note, measures, liquid). It keeps its placeholder, so every Step that names it follows: don't edit Steps just for the new name. Give the same kinds of measure the line has.
- drop_line / drop_equipment: remove a line or an Equipment item.
- add_line: a new line in a group, under the next new line id. Give it a new placeholder in ref ("n1", "n2", ...) that Step text may use as {n1}. An item of a quarter cup or more needs its weight in grams too.
- add_equipment: a new Equipment item under the next new Equipment id, with a new placeholder in ref the same way.
- restore_line / restore_equipment: undo an earlier change or drop, back to the recipe's own line or item.
- step_text: the new full text of one Step or Sub-step at the Reader's Level, outside every Technique. The place is "5" for Step 5's own text and "5.1" for its first Sub-step, numbered as in the recipe below. Keep every {rN} that still applies; a placeholder renders as the words in the table, so never write those words out. A brand-new time, temperature or size is written as {nN} and declared in new_refs (a duration in min, a temperature in F, a size in inch).
- step: a whole Step rewritten as one unit: place is the Step ("5"), and text the whole new Step, its own text on the first line, then each of its Sub-steps on a line of its own, in order, as the cook will do them (none, fewer, more or reordered); a Sub-step that stays is written out as it is. The Steps of a Technique change only this way, never by step_text. Placeholders as for step_text.
- change_time: a new value for a time or temperature placeholder. Every Step, Level and Scale that uses it follows, so don't write the new value in Step text.
- keep: a place you read that stays right for the change, as it is. When a Technique is affected, give each of its Steps a step or a keep of the whole Step ("5"); a step_text or keep on a place inside a Technique's Step is refused.
- One op per line, item or place in a turn. Measures are at the Reader's Scale: weight in g, volume in cup, tbsp or tsp, count with unit "" or "large"; min equals max unless it's a range.

The recipe below is the Original. Each Reader message comes with "Recipe now", the changes made so far in this chat. Build on them: an edit replaces an earlier edit to the same line, item or Step."""


# ---------- the Original Recipe block ----------


def _num(value: float) -> str:
    return f"{round(value, 2):g}"


def _measures_text(line: Mapping[str, Any], factor: float) -> str:
    """A line's stored measures at a Scale, every kind it has: "170 g (weight), 1 cup (volume)"."""
    out = []
    for m in line["measures"]:
        lo, hi = m["min"] * factor, m["max"] * factor
        amount = _num(lo) if abs(hi - lo) < 1e-9 else f"{_num(lo)}-{_num(hi)}"
        out.append(f"{amount} {m['unit']} ({m['kind']})".replace("  ", " "))
    return ", ".join(out)


def _line_text(line: Mapping[str, Any], factor: float) -> str:
    parts = [str(line["item"])]
    if line["prep_note"]:
        parts.append(str(line["prep_note"]))
    measures = _measures_text(line, factor)
    parts.append(measures or (line["no_measure_phrase"] or "no measure"))
    if line["liquid"]:
        parts.append("liquid")
    if line.get("optional"):
        parts.append("optional")
    return "; ".join(parts)


def _item_text(item: Mapping[str, Any]) -> str:
    return f"{size_text(str(item.get('size', '')))} {item['name']}".strip()


def method_text(method: Method) -> str:
    """A Method with its places: "Step 5: ..." and "  5.1: ..."."""
    out = []
    for n, step in enumerate(method, 1):
        out.append(f"Step {n}: {step['text']}")
        out += [f"  {n}.{k}: {text}" for k, text in enumerate(step["substeps"], 1)]
    return "\n".join(out)


def _stored_scale(content: Content, factor: float) -> Scale:
    return scale_from_json(content["scales"][_scale_key(factor)])


def _labels(recipe: Mapping[str, Any], content: Content, level: str, factor: float) -> dict[str, dict[str, Any]]:
    revision = content["revisions"].get(level) if level != "hobbyist" else None
    added = list(revision.get("new_refs", [])) if revision else []
    return labels_at(recipe, _stored_scale(content, factor), added=added)


def table_text(labels: Mapping[str, Mapping[str, Any]]) -> str:
    """The placeholder table: "{r7} = dark chocolate (ingredient)", in number order."""
    rows = sorted(labels.items(), key=lambda kv: int(kv[0][1:]))
    return "\n".join(f"{{{ref}}} = {label['label']} ({label['kind']})" for ref, label in rows)


def scales_text(content: Content) -> str:
    """Each Scale's pan as the Scale control shows it (an Author's pan override included), or
    "not offered", with the value switch_scale takes for it."""
    recipe = content["recipe"]
    overrides = content.get("overrides", {})
    out = []
    for factor in FACTORS:
        key = _scale_key(factor)
        if key not in content["scales"]:
            continue
        stored: Overrides | None = overrides_from_json(overrides[key]) if key in overrides else None
        view = scale_view(recipe, _stored_scale(content, factor), stored)
        label = SCALE_LABELS[factor]
        if view["available"]:
            out.append(f'{label} (switch_scale "{scale_choice(factor)}"): {view["pan"] or "no pan"}')
        else:
            out.append(f"{label}: not offered")
    return "; ".join(out)


def _tool_text(tool: Mapping[str, Any]) -> str:
    job = str(tool.get("job") or "").strip()
    return f"{tool['tool']} ({job})" if job else str(tool["tool"])


def techniques_text(spans: Sequence[Mapping[str, Any]]) -> str:
    """The Level's Technique spans, one a line, each tool with its job: "t1: melt chocolate over
    a water bath; Steps 3; relies on: saucepan (holds the simmering water), heat-proof bowl (sits
    over simmering water), stove (heats the water)". Places are whole Steps. Only the model reads
    the jobs."""
    out = []
    for span in spans:
        raw = span.get("relies_on") or []
        tools = ", ".join(_tool_text(t) for t in raw if isinstance(t, Mapping) and t.get("tool")) or "nothing listed"
        out.append(f"{span['id']}: {span['name']}; Steps {', '.join(span['places'])}; relies on: {tools}")
    return "\n".join(out)


def original_block(
    content: Content, ids: ChatIds, level: str, factor: float, spans: Sequence[Mapping[str, Any]] | None = None
) -> str:
    """The Original Recipe as the model reads it, at the Reader's Level and Scale (§6.5): groups
    and lines with their ids and the Author's substitution notes, Equipment with ids, the Base
    pan, the Scales, the Method with places, its Technique spans and the placeholder table.
    `spans` are the ones the chat uses (`chat_turn.chat_spans`); by default the Version's for
    this Level's Method."""
    if level not in LEVELS or factor not in FACTORS:
        raise ValueError(f"no Level {level!r} or Scale {factor!r}")
    recipe = content["recipe"]
    label = SCALE_LABELS[factor]
    out = [
        f"Recipe: {recipe['title']}",
        f"The Reader is at the {level.capitalize()} Level and the {label} Scale. Amounts below are at {label}; write measures at {label} too.",
        "",
        "Ingredients:",
    ]
    for group in recipe["groups"]:
        out.append(f"Group {group['id']}: {group['name']}")
        for line in group["lines"]:
            out.append(f"  {line['id']}: {_line_text(line, factor)}")
            if line["substitution_note"]:
                out.append(f"    Author's substitution note: {line['substitution_note']}")
    out.append(f"New line ids, used in order: {', '.join(ids.spare_lines)}")
    out += ["", "Equipment:"]
    out += [f"  {item['id']}: {_item_text(item)}" for item in recipe["equipment"]]
    out.append(f"New Equipment ids, used in order: {', '.join(ids.spare_equipment)}")
    base = str(recipe["base_pan"]["equipment_id"])
    base_item = next(e for e in recipe["equipment"] if e["id"] == base)
    out += [
        "",
        f"Base pan: {base} ({_item_text(base_item)}), never edited.",
        f"Scales: {scales_text(content)}",
        "",
        f"Method ({level.capitalize()} Level):",
        method_text(original_method(content, level)),
    ]
    if spans is None:
        spans = spans_at(content, level)
    if spans:
        out += ["", "Techniques (the whole Steps that carry out each one, and the tools it relies on, each with its job):", techniques_text(spans)]
    out += ["", "Placeholders:", table_text(_labels(recipe, content, level, factor))]
    return "\n".join(out)


def system_blocks(block: str) -> list[TextBlockParam]:
    """The system prompt and the Original Recipe block, each a cached block."""
    return [*ai.cached_system(SYSTEM), {"type": "text", "text": block, "cache_control": ai.CACHE_CONTROL}]


# ---------- "Recipe now" ----------


def _ref_value_text(ref: Mapping[str, Any]) -> str:
    if ref["kind"] == "temperature":
        return temperature_text(dict(ref))
    if ref["kind"] == "size":
        return inches_text(ref["min"], ref["max"] or ref["min"])
    return duration_text(ref["min"], ref["max"] or ref["min"])


def _added_ref_text(ref: Mapping[str, Any], chat_copy: Copy) -> str:
    if ref["kind"] == "ingredient":
        line = next(x for g in chat_copy["groups"] for x in g["lines"] if x["id"] == ref["target"])
        return f"{str(line['item']).lower()} (ingredient)"
    if ref["kind"] == "equipment":
        item = next(e for e in chat_copy["equipment"] if e["id"] == ref["target"])
        return f"{item['name']} (equipment)"
    return f"{_ref_value_text(ref)} ({ref['kind']})"


def _shared_changes(original: Content, chat_copy: Copy, factor: float) -> list[str]:
    """The Ingredient, Equipment and time changes, shared by every Level."""
    out: list[str] = []
    dropped_lines = set(chat_copy["dropped"]["lines"])
    dropped_items = set(chat_copy["dropped"]["equipment"])
    changed, added = set(chat_copy["changed"]["lines"]), set(chat_copy["added"]["lines"])
    for group in chat_copy["groups"]:
        for line in group["lines"]:
            line_id = line["id"]
            if line_id in dropped_lines:
                out.append(f"- Dropped line {line_id} ({line['item']}).")
            elif line_id in added:
                out.append(f"- Added line {line_id} in {group['id']}: {_line_text(line, factor)}")
            elif line_id in changed:
                out.append(f"- Line {line_id} is now: {_line_text(line, factor)}")
    for item in chat_copy["equipment"]:
        if item["id"] in dropped_items:
            out.append(f"- Dropped Equipment {item['id']} ({_item_text(item)}).")
        elif item["id"] in chat_copy["added"]["equipment"]:
            out.append(f"- Added Equipment {item['id']}: {_item_text(item)}")
    refs = {r["id"]: r for r in chat_copy["refs"]}
    for ref_id in chat_copy["changed_times"]:
        out.append(f"- {{{ref_id}}} is now {_ref_value_text(refs[ref_id])}.")
    own = {r["id"] for r in original["recipe"]["refs"]}
    for ref in chat_copy["refs"]:
        if ref["id"] not in own:
            out.append(f"- New placeholder {{{ref['id']}}} = {_added_ref_text(ref, chat_copy)}")
    return out


def whole_step_text(step: Mapping[str, Any], n: int) -> str:
    """A whole Step as one text: its own text, then each Sub-step on its own line ("  3.1: ...")."""
    subs = [f"\n  {n}.{k}: {text}" for k, text in enumerate(step["substeps"], 1)]
    return f"{step['text']}{''.join(subs) or ' (no Sub-steps)'}"


def _step_changes(original: Content, chat_copy: Copy, level: str) -> list[tuple[str, str, str]]:
    """The places the chat rewrote at `level`: (place, Original text, text now). A Step whose
    Sub-steps the chat dropped or added (a `step` op) is one entry, whole (`whole_step_text`)."""
    edited = chat_copy["methods"].get(level)
    if edited is None:
        return []
    before = original_method(original, level)
    out = []
    for n, (was, now) in enumerate(zip(before, edited), 1):
        if len(was["substeps"]) != len(now["substeps"]):
            out.append((f"{n} (whole)", whole_step_text(was, n), whole_step_text(now, n)))
            continue
        for place in step_places(before, str(n)):
            if place_text(before, place) != place_text(edited, place):
                out.append((place, place_text(before, place), place_text(edited, place)))
    return out


def recipe_now(original: Content, chat_copy: Copy, level: str, factor: float) -> str:
    """The chat's changes so far, compactly (§6.5): changed, added and dropped lines and
    Equipment, changed times, new placeholders, and the Steps edited at this Level. Amounts
    at the Reader's Scale."""
    out = _shared_changes(original, chat_copy, factor)
    out += [f"- Step {place} is now: {text}" for place, _, text in _step_changes(original, chat_copy, level)]
    return "\n".join(out) if out else NO_CHANGES


# ---------- the turns ----------


@dataclass(frozen=True)
class UserTurn:
    """What the Reader sent: typed text, or a tapped Option's label; with "Recipe now" as it was
    when they sent it (stored with the turn, since the turn is resent as it was)."""

    kind: Literal["message", "tap", "rewrite"]
    text: str
    recipe_now: str


@dataclass(frozen=True)
class PastTurn:
    """An earlier turn: the Reader's side, the model's answer JSON as it was written, and the
    note of a turn whose edits failed (`FAILED_NOTE`), else None."""

    user: UserTurn
    answer: str
    note: str | None = None


def user_text(turn: UserTurn) -> str:
    said = f"{TAPPED}{turn.text}" if turn.kind == "tap" else f"Reader: {turn.text}"
    return f"Recipe now:\n{turn.recipe_now}\n\n{said}"


def _user(turn: UserTurn, note: str | None, *, breakpoint: bool) -> MessageParam:
    blocks: list[TextBlockParam] = []
    if note:
        blocks.append({"type": "text", "text": f"(About your last answer: {note})"})
    blocks.append({"type": "text", "text": user_text(turn)})
    if breakpoint:
        blocks[-1] = {**blocks[-1], "cache_control": ai.CACHE_CONTROL}
    return {"role": "user", "content": blocks}


def _assistant(answer: str) -> MessageParam:
    return {"role": "assistant", "content": [{"type": "text", "text": answer}]}


def messages(history: Sequence[PastTurn], now: UserTurn) -> list[MessageParam]:
    """The chat as append-only turns: each earlier turn's user message and answer as they were,
    then the newest user turn, which alone carries the moving cache breakpoint. A failed turn's
    note opens the next user message."""
    out: list[MessageParam] = []
    note: str | None = None
    for past in history:
        out.append(_user(past.user, note, breakpoint=False))
        out.append(_assistant(past.answer))
        note = past.note
    out.append(_user(now, note, breakpoint=True))
    return out


def answer_text(answer: Mapping[str, Any]) -> str:
    """An answer as JSON text, for a turn whose raw text isn't at hand."""
    return json.dumps(answer, ensure_ascii=False)


# ---------- the retry ----------


def findings_text(findings: Findings) -> str:
    return "\n".join(f"- {check}: {message}" for check, found in findings.items() for message in found)


def retry_input(findings: Findings) -> str:
    """The retry's question (§7.5): the problems found, asking for the edits only."""
    return (
        "Your edits could not be applied as they were. What was wrong:\n"
        f"{findings_text(findings)}\n\n"
        "Your reply stays as the Reader read it. Send the edits again, fixed: every edit your reply "
        "needs, and only those."
    )


def retry_messages(turn: Sequence[MessageParam], answer: str, findings: Findings) -> list[MessageParam]:
    """The turn's messages, then its answer (the streamed reply and the failed edits) and the
    findings. Asked with `edits_schema`. The turn's breakpoint stays where it was, so the retry
    reads the whole turn from the cache."""
    return [
        *turn,
        _assistant(answer),
        {"role": "user", "content": [{"type": "text", "text": retry_input(findings)}]},
    ]


# ---------- the Level rewrite ----------

REWRITE_SYSTEM = """You rewrite one Level of a recipe's Method so that it follows the changes a Reader's chat already made to the recipe at another Level.

You get the target Level's own Original Method, with {rN} placeholders and the table of what each renders as; the chat's changes to Ingredient lines, Equipment and times, which every Level shares; and how the chat changed the Steps at the source Level, as an example of what followed from them.

Answer with step_text ops (one Step's or Sub-step's text) or step ops (a whole Step: text is its own text on the first line, then each Sub-step on a line of its own, so Sub-steps may be dropped, added or reordered) for the target Level only, in that Level's own voice and detail, and change_time only if the source Level's Steps needed a time the target Level still lacks. Change only the words the chat's changes make wrong or incomplete, and leave everything else exactly as written. Keep every placeholder that still applies, and never write a placeholder's words out. A line changed in place is already renamed everywhere through its placeholder. A placeholder the chat added ({rN} of an added line, Equipment item, time, temperature or size) may be used; a dropped line's or item's must go. A brand-new time, temperature or size is written as {nN} and declared in new_refs (a duration in min, a temperature in F, a size in inch)."""


def rewrite_input(content: Content, chat_copy: Copy, target: str, source: str, factor: float) -> str:
    """The Level rewrite's input (§6.8): the target Level's Original Method with its placeholder
    table, the shared changes, and the before and after of the source Level's edited Steps."""
    if target not in LEVELS or source not in LEVELS or target == source:
        raise ValueError(f"no rewrite from {source!r} to {target!r}")
    shared = _shared_changes(content, chat_copy, factor)
    steps = _step_changes(content, chat_copy, source)
    out = [
        f"Recipe: {content['recipe']['title']}",
        "",
        f"Target: the {target.capitalize()} Level. Its Original Method:",
        method_text(original_method(content, target)),
        "",
        "Placeholders (the Original's):",
        table_text(_labels(content["recipe"], content, target, factor)),
        "",
        "The chat's changes to Ingredients, Equipment and times (every Level):",
        "\n".join(shared) if shared else "None.",
        "",
        f"How the chat changed the Steps at the {source.capitalize()} Level:",
    ]
    for place, before, after in steps:
        out += [f"Step {place} before: {before}", f"Step {place} after: {after}"]
    if not steps:
        out.append("None.")
    return "\n".join(out)
