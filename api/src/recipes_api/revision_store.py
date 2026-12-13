"""Revisions in the normalized tables (spec §3 Method): the Beginner and Expert Methods are Steps
in `method_steps` at their level, next to Hobbyist's.

- `save_revision` replaces one level's Revision: its Steps, Beginner's own new References
  (renumbered from the model's `{n1}` to the content's next free `{rN}`), the hash of the
  Hobbyist Method it was written from, and Beginner's cited pages.
- `load_revisions` reads them back, by level.

A Revision is stale when the Hobbyist Method's hash has moved on since it was written.
Functions take a connection and run in the caller's transaction.
"""

import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from recipes_api.revision_checks import NEW_PLACEHOLDER, NEW_REF_KINDS
from recipes_api.working_copy import WORKING_COPY, Conn, _content_id, _one, _rows, rows_batch

LEVELS = ("beginner", "expert")
UNITS = {"duration": "min", "size": "inch"}

Step = dict[str, Any]


def hobbyist_hash(method: Sequence[Mapping[str, Any]]) -> str:
    """The Hobbyist Method's fingerprint: text and Sub-steps, stripped as stored."""
    canonical = [
        {"text": s["text"].strip(), "substeps": [x.strip() for x in s["substeps"]]} for s in method
    ]
    return hashlib.sha256(json.dumps(canonical, ensure_ascii=False).encode()).hexdigest()


@dataclass
class Revision:
    """One level's Revision. `new_refs` are Beginner's own References, in the model's shape
    (`{id: "n1", kind, min, max, unit}`) before saving and as stored ("r31") after."""

    method: list[Step]
    hobbyist_hash: str
    new_refs: list[dict[str, Any]] = field(default_factory=list)
    sources: list[dict[str, str]] = field(default_factory=list)


def valid_new_ref(ref: dict[str, Any], kinds: Sequence[str] = NEW_REF_KINDS) -> bool:
    """A declared new Reference of one of `kinds` (a Revision's: durations and sizes; Recipe
    chat's takes temperatures too) with a value: more than 0, and a range that goes up."""
    lo, hi = ref.get("min"), ref.get("max")
    return (
        ref.get("kind") in kinds
        and isinstance(lo, (int, float))
        and isinstance(hi, (int, float))
        and lo > 0
        and hi >= lo
    )


def numbered(revision: Revision, first: int) -> tuple[list[Step], dict[str, dict[str, Any]]]:
    """The Method with each declared, valid and used `{nK}` renumbered from `{r<first>}` on,
    and those References by their new id. Anything else written as `{nK}` stays as it is, so
    the checks still see it."""
    used = {n for s in revision.method for t in [s["text"], *s["substeps"]] for n in NEW_PLACEHOLDER.findall(t)}
    mapping: dict[str, str] = {}
    refs: dict[str, dict[str, Any]] = {}
    for ref in revision.new_refs:
        if ref["id"] in used and ref["id"] not in mapping and valid_new_ref(ref):
            new_id = f"r{first + len(mapping)}"
            mapping[ref["id"]] = new_id
            refs[new_id] = {**ref, "id": new_id, "unit": UNITS[ref["kind"]]}

    def renumber(text: str) -> str:
        return NEW_PLACEHOLDER.sub(lambda m: f"{{{mapping[m[1]]}}}" if m[1] in mapping else m[0], text)

    method = [
        {"text": renumber(s["text"]), "substeps": [renumber(x) for x in s["substeps"]]}
        for s in revision.method
    ]
    return method, refs


def next_ref_number(conn: Conn, content_id: int) -> int:
    row = conn.execute(
        "select coalesce(max(ref_number), 0) + 1 from recipe_references where content_id = %s",
        (content_id,),
    ).fetchone()
    assert row is not None
    number: int = row[0]
    return number


def clean_method(method: list[Step]) -> list[Step]:
    """Blank Sub-steps dropped and text stripped, as the Steps table stores them."""
    return [
        {"text": s["text"].strip(), "substeps": [x.strip() for x in s["substeps"] if x.strip()]}
        for s in method
    ]


def storable(method: list[Step]) -> bool:
    """Every Step has text: the Steps table refuses a blank one."""
    return bool(method) and all(s["text"].strip() for s in method)


def save_revision(conn: Conn, recipe_id: int, level: str, revision: Revision) -> list[Step]:
    """Replace `level`'s Revision with `revision` (its Method must be `storable`). Returns the
    Method as stored, with Beginner's new References renumbered."""
    assert level in LEVELS
    content_id = _content_id(conn, recipe_id)
    conn.execute(
        "delete from method_steps where content_id = %s and level = %s", (content_id, level)
    )
    conn.execute(
        "delete from recipe_references where content_id = %s and added_by_level = %s",
        (content_id, level),
    )
    conn.execute(
        "delete from method_revisions where content_id = %s and level = %s", (content_id, level)
    )
    method, refs = numbered(
        Revision(clean_method(revision.method), revision.hobbyist_hash, revision.new_refs),
        next_ref_number(conn, content_id),
    )
    if level != "beginner":
        refs = {}
    for ref_id, ref in refs.items():
        conn.execute(
            "insert into recipe_references (content_id, ref_number, kind, min, max, unit,"
            " added_by_level) values (%s, %s, %s, %s, %s, %s, 'beginner')",
            (
                content_id,
                int(ref_id[1:]),
                ref["kind"],
                ref["min"],
                ref["max"] if ref["max"] > ref["min"] else None,
                ref["unit"],
            ),
        )
    for position, step in enumerate(method, 1):
        step_id = _one(
            conn,
            "insert into method_steps (content_id, level, position, text) values (%s, %s, %s, %s)"
            " returning id",
            (content_id, level, position, step["text"]),
        )
        for s_position, sub in enumerate(step["substeps"], 1):
            conn.execute(
                "insert into method_substeps (step_id, position, text) values (%s, %s, %s)",
                (step_id, s_position, sub),
            )
    conn.execute(
        "insert into method_revisions (content_id, level, hobbyist_hash) values (%s, %s, %s)",
        (content_id, level, revision.hobbyist_hash),
    )
    position = 0
    for source in revision.sources if level == "beginner" else []:
        url = source["url"].strip()
        if re.match(r"https?://", url):
            position += 1
            conn.execute(
                "insert into revision_sources (content_id, level, position, url, title)"
                " values (%s, %s, %s, %s, %s)",
                (content_id, level, position, url, source["title"].strip()),
            )
    return method


def load_revisions(conn: Conn, recipe_id: int, role: str = WORKING_COPY) -> dict[str, Revision]:
    """The Working copy's written Revisions, by level (none until each is first written); with
    `role` LIVE, the live content's."""
    content = "(select id from recipe_contents where recipe_id = %(recipe)s and role = %(role)s)"
    # One round trip; the rest is ignored when no Revision has been written.
    rows, steps, substeps, refs, sources = rows_batch(
        conn,
        [
            "select r.level::text, r.hobbyist_hash from method_revisions r"
            f" where r.content_id = {content}",
            "select id, level::text, text from method_steps"
            f" where content_id = {content} and level <> 'hobbyist' order by position",
            "select s.step_id, s.text from method_substeps s join method_steps m on m.id = s.step_id"
            f" where m.content_id = {content} and m.level <> 'hobbyist' order by s.position",
            "select ref_number, kind::text, min, max, unit, added_by_level::text from recipe_references"
            f" where content_id = {content} and added_by_level is not null order by ref_number",
            "select level::text, url, title from revision_sources"
            f" where content_id = {content} order by position",
        ],
        {"recipe": recipe_id, "role": role},
    )
    if not rows:
        return {}
    revisions = {}
    for row in rows:
        level = row["level"]
        revisions[level] = Revision(
            method=[
                {"text": s["text"], "substeps": [x["text"] for x in substeps if x["step_id"] == s["id"]]}
                for s in steps
                if s["level"] == level
            ],
            hobbyist_hash=row["hobbyist_hash"],
            new_refs=[
                {
                    "id": f"r{r['ref_number']}",
                    "kind": r["kind"],
                    "target": "",
                    "fraction": 0.0,
                    "min": float(r["min"]),
                    "max": float(r["max"] if r["max"] is not None else r["min"]),
                    "unit": r["unit"],
                    "convection": 0.0,
                }
                for r in refs
                if r["added_by_level"] == level
            ],
            sources=[{"url": s["url"], "title": s["title"]} for s in sources if s["level"] == level],
        )
    return revisions


# ---------- Revision notes: the Author's saved instructions for one level (#47) ----------

MAX_NOTE_CHARACTERS = 1000


def add_note(conn: Conn, recipe_id: int, level: str, text: str) -> int:
    """Save `text` (stripped, not blank) as a Revision note for `level`. Returns its id."""
    assert level in LEVELS and text.strip()
    return _one(
        conn,
        "insert into revision_notes (recipe_id, level, text) values (%s, %s, %s) returning id",
        (recipe_id, level, text.strip()),
    )


def edit_note(conn: Conn, recipe_id: int, note_id: int, text: str) -> bool:
    """Replace a note's text (stripped, not blank). False if the Recipe has no such note."""
    assert text.strip()
    cursor = conn.execute(
        "update revision_notes set text = %s, updated_at = now() where id = %s and recipe_id = %s",
        (text.strip(), note_id, recipe_id),
    )
    return cursor.rowcount > 0


def remove_note(conn: Conn, recipe_id: int, note_id: int) -> bool:
    """False if the Recipe has no such note."""
    cursor = conn.execute(
        "delete from revision_notes where id = %s and recipe_id = %s", (note_id, recipe_id)
    )
    return cursor.rowcount > 0


def load_notes(conn: Conn, recipe_id: int) -> dict[str, list[dict[str, Any]]]:
    """Each level's notes `{id, text}`, in the order they were added."""
    notes: dict[str, list[dict[str, Any]]] = {level: [] for level in LEVELS}
    for row in _rows(
        conn,
        "select id, level::text, text from revision_notes where recipe_id = %s order by id",
        (recipe_id,),
    ):
        notes[row["level"]].append({"id": row["id"], "text": row["text"]})
    return notes
