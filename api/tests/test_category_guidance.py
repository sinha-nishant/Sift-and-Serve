"""The Category list seeded by migration, and Processing's guidance on choosing from it."""

import re
from pathlib import Path

from recipes_api.parse_prompt import SYSTEM_PROMPT

MIGRATIONS = Path(__file__).resolve().parents[2] / "supabase" / "migrations"
SEED = MIGRATIONS / "20261208150100_categories_for_indian_recipes.sql"


def seeded_categories() -> list[str]:
    insert = SEED.read_text().split("on conflict do nothing")[0]
    return re.findall(r"\('([^']+)'\)", insert)


def test_the_list_is_small_and_has_indian_sweets() -> None:
    names = seeded_categories()
    assert "Indian sweets" in names
    assert len(names) == len(set(names)) <= 10


def test_processing_is_told_what_each_seeded_category_holds() -> None:
    category = SYSTEM_PROMPT.split("CATEGORY\n")[1].split("\n\n")[0]
    for name in seeded_categories():
        assert f"{name}:" in category, name


def test_barfi_and_other_mithai_are_indian_sweets_never_candy() -> None:
    assert "coconut barfi is Indian sweets, never Candy" in SYSTEM_PROMPT
    guide = SYSTEM_PROMPT.split("Indian sweets:")[1].split("\n")[0]
    for sweet in ("barfi", "halwa", "ladoo", "peda"):
        assert sweet in guide
    # Nankhatai is a cookie; naan and pav are breads.
    assert "Cookies: cookies and biscuits, Indian ones included (nankhatai)" in SYSTEM_PROMPT
    assert "flatbreads (naan, pav)" in SYSTEM_PROMPT


def test_the_migration_moves_barfi_out_of_candy_only() -> None:
    sql = SEED.read_text()
    assert "barfi|burfi" in sql
    assert "lower(name) = 'candy'" in sql
