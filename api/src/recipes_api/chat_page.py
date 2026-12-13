"""The Recipe page of a Recipe chat (spec-reader-chat §3.4, §3.5, §5.2, §8, §9): the chat's
Version as the Original, or with the chat's changes and their marks, as JSON in the shape of
`reader.recipe_page` plus the chat's fields (`replies.ChatRecipe`).

Everything comes from the Version's content (`publish.snapshot`'s shape) and the chat's copy
(`chat_edits`' docstring), never from the live Recipe. Pure: no database, no HTTP. The routes
fill in `photo` URLs, `version` and `live_version`.

- **Scales** (§9.1): "With my changes" computes the shown Scale from the copy, 1× included, with
  the Author's overrides, the Original's bake and oven References, and the chat's changed times
  left as written; pan, availability, yield and the warning stay the stored Scale's.
- **Levels** (§9.2): a Level the chat edited (`own_edits`) or rewrote (`rewritten`) shows the
  copy's Method; any other shows its Original Method. Every Level renders with the copy's
  References, so a swapped line or a chat-added time reaches it.
- **Marks** (§8): each Step and Sub-step is diffed, word by word, against the Original's (that
  Level's own at a rewritten Level), a Reference as one atom by kind and label. Within a Step,
  each text is diffed against the Original Step's text it matches (`_match`: the one it is word
  for word, else the same place, else the closest), so after a whole-Step rewrite (`step` op)
  a Sub-step that moved or stayed isn't marked, and one with no close match (a brand-new
  Sub-step) is all changed. The numbers (3.1, 3.2...) are the copy's own, in order. Lines, chips and
  Equipment tiles take their state from the copy's flags; a changed line's words are diffed too.
  A Reference to a dropped line or item keeps its Original label, `removed`.
"""

import copy as copying
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from difflib import SequenceMatcher
from typing import Any, Literal

from recipes_api.chat_edits import LEVELS, OWN_METHOD, Copy, has_edits, original_method
from recipes_api.parse_checks import PLACEHOLDER, ParsedRecipe
from recipes_api.reader import (
    Part,
    labels_at,
    line_amount,
    line_name,
    line_sources,
    parts,
    plain,
    recipe_page,
    scale_choices,
    shown_kinds,
)
from recipes_api.recipe_view import pan_text
from recipes_api.revision_store import Revision
from recipes_api.scaling import Amount, Overrides, Pan, Scale, _one_or_range, bake_refs, oven_refs, scale_recipe
from recipes_api.versions import overrides_from_json, scale_from_json

View = Literal["original", "changed"]
Labels = dict[str, dict[str, Any]]
# Words, runs of space, and each other character alone (as the prototype's `tokens`).
TOKEN = re.compile(r"\w+|\s+|[^\w\s]")
WORD = re.compile(r"\w")
# How close an Original text at another place of the Step must be for a text to be diffed
# against it: the share of the text's words kept from it, in order (`SequenceMatcher` blocks), so
# a Sub-step trimmed of a sentence still matches the one it came from. Below it, a text with no
# Original at its own place is all new.
MIN_MATCH = 0.5
# How much closer another place's Original text must be than the same place's to be chosen.
MATCH_MARGIN = 0.2
# The Levels in the control's order.
CONTROL_ORDER = ("beginner", "hobbyist", "expert")


# ---------- the Version ----------


@dataclass(frozen=True)
class VersionRecipe:
    """A Version's content as the page needs it: the Hobbyist Recipe, its Revisions, its stored
    Scales and the Author's overrides, by factor."""

    recipe: dict[str, Any]
    revisions: dict[str, Revision]
    scales: dict[float, Scale]
    overrides: dict[float, Overrides]


def version_recipe(content: Mapping[str, Any]) -> VersionRecipe:
    """The Version's own Recipe, Revisions, Scales and overrides (the keys are `str(float)`)."""
    return VersionRecipe(
        recipe=content["recipe"],
        revisions={level: Revision(**r) for level, r in content.get("revisions", {}).items()},
        scales={float(f): scale_from_json(s) for f, s in content["scales"].items()},
        overrides={float(f): overrides_from_json(o) for f, o in content.get("overrides", {}).items()},
    )


def levels_of(version: VersionRecipe) -> list[str]:
    return [level for level in CONTROL_ORDER if level == "hobbyist" or level in version.revisions]


# ---------- the copy as a Recipe, and its Scale ----------


def _gone(chat_copy: Copy) -> set[str]:
    return {*chat_copy["dropped"]["lines"], *chat_copy["dropped"]["equipment"]}


def _to_gone(ref: Mapping[str, Any], gone: set[str]) -> bool:
    return ref["kind"] in ("ingredient", "equipment") and ref["target"] in gone


def copy_recipe(original: ParsedRecipe, chat_copy: Copy) -> dict[str, Any]:
    """The Original Recipe with the copy's lines, Equipment and References, leaving out what the
    chat dropped and the References to it (they would name nothing)."""
    gone = _gone(chat_copy)
    return {
        **original,
        "groups": [
            {**g, "lines": [line for line in g["lines"] if line["id"] not in gone]} for g in chat_copy["groups"]
        ],
        "equipment": [e for e in chat_copy["equipment"] if e["id"] not in gone],
        "refs": [r for r in chat_copy["refs"] if not _to_gone(r, gone)],
    }


def copy_scale(version: VersionRecipe, chat_copy: Copy, factor: float) -> Scale:
    """The copy at `factor` (§9.1): every amount, time and temperature computed from the copy,
    with the Author's overrides on what the chat left as it was (the bake time too, unless the
    chat changed the bake time Reference); pan, availability, yield and warning from the stored
    Scale (the chat never changes the Base pan)."""
    stored = version.scales[factor]
    original = version.recipe
    bake_ids = bake_refs(original)
    computed = scale_recipe(
        copy_recipe(original, chat_copy),
        factor,
        version.overrides.get(factor),
        bake_ids=bake_ids,
        oven_ids=oven_refs(original, "temperature"),
        as_written=set(chat_copy["changed_times"]),
        original=stored.overridable,
    )
    equipment = dict(computed.equipment)
    base_id = original["base_pan"]["equipment_id"]
    if base_id in stored.equipment:
        equipment[base_id] = stored.equipment[base_id]
    bake_time = stored.bake_time
    if bake_ids and bake_ids[0] in chat_copy["changed_times"]:
        ref = next(r for r in chat_copy["refs"] if r["id"] == bake_ids[0])
        bake_time = Amount(*_one_or_range(ref["min"], ref["max"]), "min", "min")
    return replace(
        stored,
        measures=computed.measures,
        hints=computed.hints,
        references=computed.references,
        equipment=equipment,
        bake_time=bake_time,
    )


# ---------- the word diff ----------


def _placeholder_ids(text: str) -> list[str | None]:
    """The Reference id behind each Part `reader.parts` makes of `text`, None for plain text."""
    ids: list[str | None] = []
    at = 0
    for m in PLACEHOLDER.finditer(text):
        if m.start() > at:
            ids.append(None)
        ids.append(f"r{m[1]}")
        at = m.end()
    if at < len(text):
        ids.append(None)
    return ids


Atom = tuple[tuple[str, ...], Part]


def _text_atoms(text: str) -> list[Atom]:
    return [(("text", token), {"text": token}) for token in TOKEN.findall(text)]


def _step_atoms(text: str, labels: Labels, removed: set[str]) -> list[Atom]:
    """Step text as atoms: each word, space and mark alone, and each Reference whole, compared
    by kind and label (a swap keeps `{r8}` but changes its label)."""
    atoms: list[Atom] = []
    found = parts(text, labels)
    ids = _placeholder_ids(text)
    assert len(found) == len(ids)
    for part, ref_id in zip(found, ids):
        if ref_id is not None and "kind" in part:
            part = dict(part)
            if ref_id in removed:
                part["removed"] = True
            atoms.append((("ref", part["kind"], part["text"]), part))
        else:
            atoms += _text_atoms(part["text"])
    return atoms


def _is_word(atom: Atom) -> bool:
    return atom[0][0] == "ref" or bool(WORD.search(atom[1]["text"]))


def marked(before: Sequence[Atom], after: Sequence[Atom]) -> list[Part]:
    """`after` as Parts, `changed` on every run the diff against `before` inserted or replaced;
    all of it when no word of `before` survives. A removed Reference is never `changed`."""
    keys_before = [a[0] for a in before]
    keys_after = [a[0] for a in after]
    changed = [False] * len(after)
    if keys_before != keys_after:
        survived = False
        matcher = SequenceMatcher(None, keys_before, keys_after, autojunk=False)
        for tag, _i1, _i2, j1, j2 in matcher.get_opcodes():
            if tag == "equal":
                survived = survived or any(_is_word(after[j]) for j in range(j1, j2))
            elif tag in ("replace", "insert"):
                changed[j1:j2] = [True] * (j2 - j1)
        if not survived:
            changed = [True] * len(after)
    out: list[Part] = []
    for (key, part), is_changed in zip(after, changed):
        is_changed = is_changed and not part.get("removed")
        if key[0] == "text" and out and "kind" not in out[-1] and bool(out[-1].get("changed")) == is_changed:
            out[-1]["text"] += part["text"]
            continue
        part = dict(part)
        if is_changed:
            part["changed"] = True
        out.append(part)
    return out


def _words(atoms: Sequence[Atom]) -> list[tuple[str, ...]]:
    return [a[0] for a in atoms if _is_word(a)]


def _match(after: Sequence[Atom], befores: Sequence[Sequence[Atom]], same: int | None) -> Sequence[Atom]:
    """The Original text of the Step that `after` (the text at index `same` of the Step's texts,
    its own text first) is diffed against: one it is word for word (the same place first);
    else the closest, if it is at MIN_MATCH or more and closer than the same place's by
    MATCH_MARGIN; else the same place's, if it is at half MIN_MATCH or more; else (or for a
    place the Original Step lacks) none: all of it changed."""
    keys = [a[0] for a in after]
    exact = [i for i, b in enumerate(befores) if [a[0] for a in b] == keys]
    if exact:
        return befores[same if same in exact else exact[0]]
    words = _words(after)

    def ratio(i: int) -> float:
        blocks = SequenceMatcher(None, _words(befores[i]), words, autojunk=False).get_matching_blocks()
        return sum(b.size for b in blocks) / max(1, len(words))

    scores = {i: ratio(i) for i in range(len(befores))}
    best = max(scores, key=lambda i: (scores[i], i == same), default=None)
    if best is not None and scores[best] >= MIN_MATCH and (same is None or scores[best] >= scores[same] + MATCH_MARGIN):
        return befores[best]
    # The same place's only if it is somewhat alike: a brand-new text shares a few small words
    # with any, and would show only the rest as changed.
    return befores[same] if same is not None and scores[same] >= MIN_MATCH / 2 else []


def marked_text(before: str, after: str) -> list[Part]:
    """A line's field as Parts, the words the chat wrote `changed`."""
    return marked(_text_atoms(before), _text_atoms(after))


# ---------- lines, chips and tiles ----------


def _line(line: Mapping[str, Any], scale: Scale, labels: Labels, grams: bool) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """A line as `reader.recipe_page` shows it, and where its looked-up values came from."""
    amounts = scale.measures.get(line["id"], {})
    found = line_sources(dict(line), shown_kinds(dict(line), amounts, grams))
    row = {
        "amount": line_amount(dict(line), amounts, scale.hints.get(line["id"], ""), grams),
        "item": line_name(dict(line), amounts),
        "brand": line["brand"],
        "prep_note": plain(line["prep_note"], labels),
        "substitution_note": plain(line["substitution_note"], labels),
        "optional": line["optional"],
        "looked_up": bool(found),
    }
    return row, found


MARKED_FIELDS = ("amount", "item", "prep_note")


def _need_line_ids(recipe: ParsedRecipe, method: Sequence[Mapping[str, Any]]) -> list[list[str]]:
    """The line behind each "You'll need" chip, in `reader.needs`' order (one list per Step)."""
    refs = {r["id"]: r for r in recipe["refs"]}
    groups = {g["id"]: g for g in recipe["groups"]}

    def refs_in(step: Mapping[str, Any]) -> list[dict[str, Any]]:
        texts = [step["text"], *step["substeps"]]
        return [refs[f"r{n}"] for t in texts for n in PLACEHOLDER.findall(t) if f"r{n}" in refs]

    named = {r["target"] for s in method for r in refs_in(s) if r["kind"] == "ingredient"}
    shown: set[str] = set()
    result = []
    for step in method:
        ids: list[str] = []
        for ref in refs_in(step):
            if ref["kind"] == "ingredient":
                whole = abs(ref["fraction"] - 1) < 1e-9
                if whole and ref["target"] in shown:
                    continue
                if whole:
                    shown.add(ref["target"])
                ids.append(ref["target"])
            elif ref["kind"] == "group":
                for line in groups[ref["target"]]["lines"]:
                    if line["id"] not in named and line["id"] not in shown:
                        shown.add(line["id"])
                        ids.append(line["id"])
        result.append(ids)
    return result


def _line_state(chat_copy: Copy, line_id: str) -> str | None:
    if line_id in chat_copy["dropped"]["lines"]:
        return "removed"
    if line_id in chat_copy["added"]["lines"]:
        return "added"
    if line_id in chat_copy["changed"]["lines"]:
        return "changed"
    return None


# ---------- the page ----------


def _revision(version: VersionRecipe, level: str) -> Revision | None:
    if level == "hobbyist":
        return None
    revision = version.revisions.get(level)
    if revision is None:
        raise KeyError(f"the Version has no {level} Revision")
    return revision


def _original_page(
    version: VersionRecipe, slug: str, level: str, factor: float, grams: bool
) -> dict[str, Any]:
    """The Version's own page at the stored Scale, with no marks (§3.4)."""
    page = recipe_page(
        version.recipe, version.scales[factor], slug, level=level, revision=_revision(version, level), grams=grams
    )
    for group in page["groups"]:
        for line in group["lines"]:
            line.update(chat=None, marks=None)
    for step in page["method"]:
        for chip in step["needs"]:
            chip["chat"] = None
    page["equipment_chat"] = [None] * len(page["equipment"])
    return page


def _removed_labels(
    version: VersionRecipe, chat_copy: Copy, stored: Scale, grams: bool
) -> tuple[Labels, set[str]]:
    """The Original labels of References to what the chat dropped (an added item it dropped
    later has no Original, so its copy's own), and their ids."""
    gone = _gone(chat_copy)
    original = version.recipe
    original_refs = {r["id"]: r for r in original["refs"]}
    original_lines = {line["id"]: line for g in original["groups"] for line in g["lines"]}
    original_items = {e["id"]: e for e in original["equipment"]}
    refs = [original_refs.get(r["id"], r) for r in chat_copy["refs"] if _to_gone(r, gone)]
    if not refs:
        return {}, set()
    lines = [original_lines.get(line["id"], line) for g in chat_copy["groups"] for line in g["lines"]]
    items = [original_items.get(e["id"], e) for e in chat_copy["equipment"]]
    dropped = {
        **original,
        "groups": [{"id": "", "name": "", "lines": [x for x in lines if x["id"] in gone]}],
        "equipment": [x for x in items if x["id"] in gone],
        "refs": refs,
    }
    names = {x["id"]: str(x.get("item") or "") for x in lines} | {x["id"]: str(x.get("name") or "") for x in items}
    copy_names = {x["id"]: str(x.get("item") or "") for g in chat_copy["groups"] for x in g["lines"]}
    copy_names |= {x["id"]: str(x.get("name") or "") for x in chat_copy["equipment"]}
    return named_removed(labels_at(dropped, stored, grams), refs, names, copy_names), {r["id"] for r in refs}


def named_removed(
    labels: Mapping[str, Mapping[str, Any]], refs: Sequence[Mapping[str, Any]], *names: Mapping[str, str]
) -> Labels:
    """A safety net: a dropped line's or item's Reference never renders as an empty name. One
    with no label, or a blank one, takes the first name found for its target: the Original's,
    then the copy's, else the word for what it is ("ingredient", "item"), never an id."""
    out: dict[str, Any] = dict(labels)
    for ref in refs:
        label = out.get(ref["id"])
        if label is not None and str(label.get("label") or "").strip():
            continue
        name = next((n[ref["target"]] for n in names if (n.get(ref["target"]) or "").strip()), "")
        name = name or ("ingredient" if ref["kind"] == "ingredient" else "item")
        out[ref["id"]] = {**(label or {}), "kind": ref["kind"], "label": name.lower() if ref["kind"] == "ingredient" else name}
    return out


def _changed_page(
    content: Mapping[str, Any],
    version: VersionRecipe,
    chat_copy: Copy,
    level_states: Mapping[str, str],
    slug: str,
    level: str,
    factor: float,
    grams: bool,
) -> dict[str, Any]:
    """The copy's page at `factor` and `level`, marked (§3.5, §8)."""
    original = version.recipe
    stored = version.scales[factor]
    revision = _revision(version, level)
    added_refs = revision.new_refs if revision is not None else []
    scale = copy_scale(version, chat_copy, factor)
    recipe = copy_recipe(original, chat_copy)

    before_method = original_method(content, level)
    own = level_states.get(level, "none") in OWN_METHOD and level in chat_copy["methods"]
    method = chat_copy["methods"][level] if own else copying.deepcopy(before_method)

    if revision is None:
        page = recipe_page({**recipe, "method": method}, scale, slug, level=level, grams=grams)
    else:
        shown = Revision(method, revision.hobbyist_hash, revision.new_refs, revision.sources)
        page = recipe_page(recipe, scale, slug, level=level, revision=shown, grams=grams)

    before_labels = labels_at(original, stored, grams, added_refs)
    removed_labels, removed = _removed_labels(version, chat_copy, stored, grams)
    labels = {**labels_at(recipe, scale, grams, added_refs), **removed_labels}

    def diffed_step(before: Mapping[str, Any], after: Mapping[str, Any]) -> list[list[Part]]:
        """A Step's texts (its own, then each Sub-step's) marked against the Original Step's."""
        befores = [_step_atoms(t, before_labels, set()) for t in [before["text"], *before["substeps"]]]
        afters = [_step_atoms(t, labels, removed) for t in [after["text"], *after["substeps"]]]
        return [marked(_match(a, befores, i if i < len(befores) else None), a) for i, a in enumerate(afters)]

    states = {line["id"]: _line_state(chat_copy, line["id"]) for g in chat_copy["groups"] for line in g["lines"]}
    chip_lines = _need_line_ids(recipe, method)
    for n, (step, before, out) in enumerate(zip(method, before_method, page["method"])):
        lead, *subs = diffed_step(before, step)
        out["parts"] = lead
        for sub_parts, sub_out in zip(subs, out["substeps"]):
            sub_out["parts"] = sub_parts
        assert len(out["needs"]) == len(chip_lines[n])
        for chip, line_id in zip(out["needs"], chip_lines[n]):
            chip["chat"] = states.get(line_id)

    # Lines: every line of the copy in its place, a dropped one too (as the Original had it).
    original_lines = {line["id"]: line for g in original["groups"] for line in g["lines"]}
    gone_added = set(chat_copy["added"]["lines"]) & set(chat_copy["dropped"]["lines"])
    groups = []
    sources = []
    for g in chat_copy["groups"]:
        rows = []
        for line in g["lines"]:
            state = states[line["id"]]
            if line["id"] in gone_added:
                continue
            if state == "removed":
                row, _ = _line(original_lines[line["id"]], stored, before_labels, grams)
                row["looked_up"] = False
            else:
                row, found = _line(line, scale, labels, grams)
                if found:
                    sources.append({"item": line["item"].lower(), "sources": found})
            marks = None
            if state == "changed":
                was, _ = _line(original_lines[line["id"]], stored, before_labels, grams)
                marks = {f: marked_text(was[f], row[f]) for f in MARKED_FIELDS}
            rows.append({**row, "chat": state, "marks": marks})
        groups.append({"name": g["name"], "lines": rows})

    # Equipment: removed tiles in their place, added ones after the Original's.
    equipment: list[str] = []
    equipment_chat: list[str | None] = []
    dropped_items = set(chat_copy["dropped"]["equipment"])
    added_items = set(chat_copy["added"]["equipment"])
    for item in chat_copy["equipment"]:
        item_id = item["id"]
        if item_id in dropped_items and item_id in added_items:
            continue
        if item_id in dropped_items:
            pan = stored.equipment.get(item_id, Pan(item["name"], item["size"]))
            equipment_chat.append("removed")
        else:
            pan = scale.equipment.get(item_id, Pan(item["name"], item["size"]))
            equipment_chat.append("added" if item_id in added_items else None)
        equipment.append(pan_text(pan))

    return {**page, "groups": groups, "sources": sources, "equipment": equipment, "equipment_chat": equipment_chat}


def chat_page(
    content: Mapping[str, Any],
    chat_copy: Copy,
    level_states: Mapping[str, str],
    *,
    slug: str,
    level: str,
    factor: float,
    grams: bool,
    view: View,
    byline: str,
    version: Mapping[str, Any],
    live_version: Mapping[str, Any],
) -> dict[str, Any]:
    """The chat's page (`replies.ChatRecipe`): the Version's Recipe as the Original, or the copy
    with marks. `version` and `live_version` are `{number, published_at}`. KeyError for a Scale
    the Version doesn't store or a Level it has no Revision for; the route checks availability."""
    assert level in LEVELS
    found = version_recipe(content)
    if view == "original":
        page = _original_page(found, slug, level, factor, grams)
        scales = scale_choices(found.recipe, found.scales)
    else:
        page = _changed_page(content, found, chat_copy, level_states, slug, level, factor, grams)
        # The Batch size control's bake times from the copy too, as the page's (§9.1).
        copied = {f: copy_scale(found, chat_copy, f) for f in found.scales}
        scales = scale_choices(copy_recipe(found.recipe, chat_copy), copied)
    return {
        **page,
        # The Version's photo file names, or None; the route makes them URLs.
        "photo": content.get("photo"),
        "scales": scales,
        "levels": levels_of(found),
        "byline": byline,
        "version": dict(version),
        "live_version": dict(live_version),
        # The chat's state, for a tab with no `GET .../chat` (anonymous): the toggle shows only
        # with edits, the Level rewrite bar only at `none` and `stale` (§3.4, §3.7).
        "has_edits": has_edits(chat_copy),
        "level_states": {name: level_states.get(name, "none") for name in LEVELS},
    }
