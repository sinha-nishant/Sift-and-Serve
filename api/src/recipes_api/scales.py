"""A Recipe's stored scales (spec §3 Scales): `scaling.scale_recipe` run over the Working copy
and written to the scale tables, plus the Author's per-scale overrides.

- `recompute_scales` rewrites every computed scale row from the Working copy. Call it after
  anything that changes the Working copy (Processing's save, every Review edit, an override);
  the overrides themselves are kept.
- `set_overrides` saves or clears the Author's overrides for ½× or 2×, remembering what they
  replaced, then recomputes.
- `load_scales` reads the stored scales back as `scaling.Scale`s, keyed by factor, with the
  same ids as `working_copy.load_parsed` ("i<id>", "r<N>", "e<id>").
"""

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from recipes_api.parse_checks import ParsedRecipe
from recipes_api.scaling import (
    FACTORS,
    Amount,
    Overridable,
    Overrides,
    Pan,
    Scale,
    scale_recipe,
)
from recipes_api.working_copy import WORKING_COPY, Conn, _content_id, _rows, has_content, load_parsed

OVERRIDABLE_FACTORS = (0.5, 2.0)


def _dec(value: float | None) -> Decimal | None:
    """Exactly the float's value, so ⅓ cup reads back as the same float."""
    return None if value is None else Decimal(repr(float(value)))


def _float(value: Decimal | None) -> float | None:
    return None if value is None else float(value)


def _range(lo: Decimal | None, hi: Decimal | None) -> tuple[float, float] | None:
    return None if lo is None or hi is None else (float(lo), float(hi))


def _equipment_ids(conn: Conn) -> dict[str, int]:
    return {name: id_ for id_, name in conn.execute("select id, lower(name) from equipment")}


# ---------- overrides ----------


@dataclass(frozen=True)
class OverrideInput:
    """The Author's overrides for one scale as the Scales step sends them; None clears one."""

    pan: Pan | None = None
    bake_time: tuple[float, float] | None = None
    oven_temperature: float | None = None


class UnknownPan(ValueError):
    """The overriding pan isn't on the Equipment list."""


def _overrides(conn: Conn, content_id: int) -> dict[float, Overrides]:
    rows = _rows(
        conn,
        "select o.*, e.name as pan_name from scale_overrides o"
        " left join equipment e on e.id = o.pan_equipment_id where o.content_id = %s",
        (content_id,),
    )
    return {
        float(r["factor"]): Overrides(
            pan=None
            if r["pan_name"] is None
            else Pan(r["pan_name"], r["pan_size"], count=r["pan_count"]),
            bake_time=_range(r["bake_min"], r["bake_max"]),
            oven_temperature=_float(r["oven_temperature"]),
            was=Overridable(
                r["was_pan"],
                _range(r["was_bake_min"], r["was_bake_max"]),
                _float(r["was_oven_temperature"]),
            ),
        )
        for r in rows
    }


def set_overrides(conn: Conn, recipe_id: int, factor: float, given: OverrideInput) -> None:
    """Save the Author's overrides for ½× or 2× (or clear them when none is set), remembering
    the computed values they replace, then recompute the scales."""
    if factor not in OVERRIDABLE_FACTORS:
        raise ValueError(f"Only ½× and 2× take overrides, not {factor}")
    content_id = _content_id(conn, recipe_id)
    recipe = load_parsed(conn, recipe_id)
    assert recipe is not None
    conn.execute(
        "delete from scale_overrides where content_id = %s and factor = %s",
        (content_id, _dec(factor)),
    )
    if given.pan is not None or given.bake_time is not None or given.oven_temperature is not None:
        pan_id = None
        if given.pan is not None:
            pan_id = _equipment_ids(conn).get(given.pan.name.lower())
            if pan_id is None:
                raise UnknownPan(given.pan.name)
        was = scale_recipe(recipe, factor).overridable
        bake = given.bake_time
        conn.execute(
            "insert into scale_overrides (content_id, factor, pan_equipment_id, pan_size,"
            " pan_count, bake_min, bake_max, oven_temperature, was_pan, was_bake_min,"
            " was_bake_max, was_oven_temperature)"
            " values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (
                content_id,
                _dec(factor),
                pan_id,
                given.pan.size if given.pan else "",
                given.pan.count if given.pan else None,
                _dec(bake[0]) if bake else None,
                _dec(bake[1]) if bake else None,
                _dec(given.oven_temperature),
                was.pan,
                _dec(was.bake_time[0]) if was.bake_time else None,
                _dec(was.bake_time[1]) if was.bake_time else None,
                _dec(was.oven_temperature),
            ),
        )
    recompute_scales(conn, recipe_id)


# ---------- recomputing ----------


def _db_id(prefixed: str) -> int:
    return int(prefixed[1:])


def recompute_scales(conn: Conn, recipe_id: int) -> None:
    """Rewrite the Recipe's computed scales from its Working copy. Overrides are kept. Does
    nothing until Processing has filled the Working copy."""
    try:
        content_id = _content_id(conn, recipe_id)
    except LookupError:
        return
    # One recompute at a time per Working copy (two page loads may both find none stored).
    conn.execute("select id from recipe_contents where id = %s for update", (content_id,))
    recipe = load_parsed(conn, recipe_id)
    assert recipe is not None
    for table in ("scale_measures", "scale_references", "scale_equipment", "recipe_scales"):
        conn.execute(f"delete from {table} where content_id = %s", (content_id,))  # noqa: S608
    if not has_content(recipe):
        return
    overrides = _overrides(conn, content_id)
    for factor in FACTORS:
        _store(conn, content_id, recipe, scale_recipe(recipe, factor, overrides.get(factor)))


def _store(conn: Conn, content_id: int, recipe: ParsedRecipe, scale: Scale) -> None:
    factor = _dec(scale.factor)
    y, bake, o = scale.yield_amount, scale.bake_time, scale.overridable
    conn.execute(
        "insert into recipe_scales (content_id, factor, available, unavailable_reason,"
        " untested_warning, opening_note, yield_min, yield_max, bake_min, bake_max,"
        " oven_temperature, computed_pan, base_bake_min, base_bake_max, base_oven_temperature,"
        " stale_overrides) values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
        (
            content_id,
            factor,
            scale.available,
            scale.reason,
            scale.untested_warning,
            scale.opening_note,
            _dec(y.min) if y else None,
            _dec(y.max) if y else None,
            _dec(bake.min) if bake else None,
            _dec(bake.max if bake.max is not None else bake.min) if bake else None,
            _dec(scale.oven_temperature),
            o.pan,
            _dec(o.bake_time[0]) if o.bake_time else None,
            _dec(o.bake_time[1]) if o.bake_time else None,
            _dec(o.oven_temperature),
            list(scale.stale_overrides),
        ),
    )

    measure_ids = {
        (line_id, kind): mid
        for line_id, kind, mid in conn.execute(
            "select 'i' || l.id, m.kind::text, m.id from ingredient_measures m"
            " join ingredient_lines l on l.id = m.line_id"
            " join ingredient_groups g on g.id = l.group_id where g.content_id = %s",
            (content_id,),
        )
    }
    with conn.cursor() as cur:
        cur.executemany(
            "insert into scale_measures (content_id, measure_id, factor, min, max, unit,"
            " unit_plural, hint) values (%s, %s, %s, %s, %s, %s, %s, %s)",
            [
                (
                    content_id,
                    measure_ids[(line_id, kind)],
                    factor,
                    _dec(a.min),
                    _dec(a.max),
                    a.unit,
                    a.unit_plural,
                    scale.hints.get(line_id, "") if kind == "count" else "",
                )
                for line_id, amounts in scale.measures.items()
                for kind, a in amounts.items()
            ],
        )

    ref_ids = {
        f"r{n}": id_
        for n, id_ in conn.execute(
            "select ref_number, id from recipe_references where content_id = %s", (content_id,)
        )
    }
    with conn.cursor() as cur:
        cur.executemany(
            "insert into scale_references (content_id, reference_id, factor, measure_kind, min,"
            " max, unit, unit_plural, convection) values (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
            [
                (
                    content_id,
                    ref_ids[ref_id],
                    factor,
                    kind or None,
                    _dec(a.min),
                    _dec(a.max),
                    a.unit,
                    a.unit_plural,
                    _dec(a.convection),
                )
                for ref_id, amounts in scale.references.items()
                for kind, a in amounts.items()
            ],
        )

    equipment_ids = _equipment_ids(conn)
    with conn.cursor() as cur:
        cur.executemany(
            "insert into scale_equipment (content_id, recipe_equipment_id, factor, equipment_id,"
            " size, count, cups_used) values (%s, %s, %s, %s, %s, %s, %s)",
            [
                (
                    content_id,
                    _db_id(item_id),
                    factor,
                    equipment_ids[pan.name.lower()],
                    pan.size,
                    pan.count,
                    pan.cups_used,
                )
                for item_id, pan in scale.equipment.items()
                # An item proposed during Review (#44) isn't on the list until Publish, so it
                # has no scale row yet.
                if pan.name.lower() in equipment_ids
            ],
        )


# ---------- reading them back ----------


def _amount(r: dict[str, Any]) -> Amount:
    return Amount(
        float(r["min"]),
        _float(r["max"]),
        r["unit"],
        r["unit_plural"],
        _float(r.get("convection")),
    )


def load_scales(conn: Conn, recipe_id: int, role: str = WORKING_COPY) -> dict[float, Scale]:
    """The stored scales by factor (empty until they are computed), of the Working copy or,
    with `role` LIVE, of the live content."""
    content_id = _content_id(conn, recipe_id, role)
    scales = _rows(conn, "select * from recipe_scales where content_id = %s", (content_id,))
    measures = _rows(
        conn,
        "select s.*, 'i' || m.line_id as line_id, m.kind::text as kind from scale_measures s"
        " join ingredient_measures m on m.id = s.measure_id where s.content_id = %s",
        (content_id,),
    )
    lines = _rows(
        conn,
        "select 'i' || l.id as line_id from ingredient_lines l"
        " join ingredient_groups g on g.id = l.group_id where g.content_id = %s",
        (content_id,),
    )
    refs = _rows(
        conn,
        "select s.*, 'r' || r.ref_number as ref_id from scale_references s"
        " join recipe_references r on r.id = s.reference_id where s.content_id = %s",
        (content_id,),
    )
    # Ingredient References with no amount stored (the whole line, or a line with no measure).
    ingredient_refs = _rows(
        conn,
        "select 'r' || ref_number as ref_id from recipe_references where content_id = %s"
        " and kind = 'ingredient'",
        (content_id,),
    )
    equipment = _rows(
        conn,
        "select s.*, e.name from scale_equipment s join equipment e on e.id = s.equipment_id"
        " where s.content_id = %s",
        (content_id,),
    )
    base_pan = conn.execute(
        "select 'e' || id from recipe_equipment where content_id = %s and is_base_pan",
        (content_id,),
    ).fetchone()

    result: dict[float, Scale] = {}
    for s in scales:
        factor = float(s["factor"])
        at = [m for m in measures if m["factor"] == s["factor"]]
        by_line: dict[str, dict[str, Amount]] = {row["line_id"]: {} for row in lines}
        for m in at:
            by_line[m["line_id"]][m["kind"]] = _amount(m)
        by_ref: dict[str, dict[str, Amount]] = {r["ref_id"]: {} for r in ingredient_refs}
        for r in refs:
            if r["factor"] == s["factor"]:
                by_ref.setdefault(r["ref_id"], {})[r["measure_kind"] or ""] = _amount(r)
        items = {
            f"e{e['recipe_equipment_id']}": Pan(e["name"], e["size"], e["count"], e["cups_used"])
            for e in equipment
            if e["factor"] == s["factor"]
        }
        bake = _range(s["bake_min"], s["bake_max"])
        result[factor] = Scale(
            factor=factor,
            available=s["available"],
            reason=s["unavailable_reason"],
            pan=items.get(base_pan[0]) if base_pan and s["available"] else None,
            untested_warning=s["untested_warning"],
            opening_note=s["opening_note"],
            yield_amount=None
            if s["yield_min"] is None
            else Amount(
                float(s["yield_min"]),
                _float(s["yield_max"]),
                *_yield_units(conn, content_id),
            ),
            bake_time=None
            if bake is None
            else Amount(bake[0], None if bake[0] == bake[1] else bake[1], "min", "min"),
            oven_temperature=_float(s["oven_temperature"]),
            measures=by_line,
            hints={m["line_id"]: m["hint"] for m in at if m["hint"]},
            references=by_ref,
            equipment=items,
            overridable=Overridable(
                s["computed_pan"],
                _range(s["base_bake_min"], s["base_bake_max"]),
                _float(s["base_oven_temperature"]),
            ),
            stale_overrides=tuple(s["stale_overrides"]),
        )
    return result


def _yield_units(conn: Conn, content_id: int) -> tuple[str, str]:
    row = conn.execute(
        "select yield_unit, yield_unit_plural from recipe_contents where id = %s", (content_id,)
    ).fetchone()
    assert row is not None
    return row[0], row[1]


def load_overrides(conn: Conn, recipe_id: int, role: str = WORKING_COPY) -> dict[float, Overrides]:
    """The Author's overrides by factor (½× and 2× only)."""
    return _overrides(conn, _content_id(conn, recipe_id, role))
