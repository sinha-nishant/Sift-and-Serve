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
