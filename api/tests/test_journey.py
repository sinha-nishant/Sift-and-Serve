"""The whole Publishing flow end to end, over HTTP, on recorded model answers: the Author pastes
the brownie, Processing, its estimates and the weight lookups run, the Beginner and Expert
Revisions are written, the Author checks the estimates and fixes what Review asks, publishes,
and a Reader opens the page. No model is called: each stage replays a saved answer
(`fixtures/parsed/brownie.json` for Processing, the brownie Revision for both levels), so the
run is quick, free and the same every time. recipes-dev's database, rolled back at the end.

A failure here names the first step of the flow that broke; the stage tests say why."""

from pathlib import Path
from typing import Any

import psycopg
from fakes import (
    Answer,
    FakeAI,
    FakeResearch,
    FakeSearch,
    OneConnectionDatabase,
    brownie_revision,
    parsed,
    source,
    table_answer,
)
from fastapi.testclient import TestClient
from test_admin_recipes import app_client

from recipes_api.processing import Processing
from recipes_api.revisions import Revisions

Conn = psycopg.Connection[Any]

NOTES = [
    {"kind": "mistake", "point": "Overmixing makes brownies cakey.", "url": "https://example.com/mix", "title": "Mixing"},
]

# The estimates call's recorded answer for the brownie: its paste gives no yield or times.
ESTIMATES = Answer.of(
    {
        "yield": {
            "estimate": True,
            "quantity": 16,
            "unit": "brownie",
            "unit_plural": "brownies",
            "kind": "pieces",
            "basis": "8x8 pan cut 4 x 4",
        },
        "total_minutes": {"estimate": True, "minutes": 90, "basis": "prep 25 min + bake 25 min + cool 40 min"},
        "active_minutes": {"estimate": True, "minutes": 25, "basis": "melting and mixing"},
        "pan_size": {"estimate": True, "size": "8x8", "basis": "a small batch, 25 min bake"},
    }
)


def test_a_pasted_recipe_is_processed_reviewed_published_and_read(conn: Conn, tmp_path: Path) -> None:
    database = OneConnectionDatabase(conn)
    # Processing, then the weight lookups: no bundled table row fits, so the search finds each.
    lookups = [table_answer("none") for _ in range(4)]
    processing_ai = FakeAI([Answer.of(parsed("brownie")), *lookups], estimates=[ESTIMATES])
    search = FakeSearch({"water": 236, "dark chocolate": 170})
    revision = Answer.of({"method": brownie_revision(), "new_refs": [], "sources": []})
    revisions = Revisions(
        database,
        FakeAI([revision]),
        FakeAI([Answer.of({"method": brownie_revision()})]),
        FakeResearch(NOTES),
        submit=lambda task: task(),
        heartbeat_seconds=None,
    )
    client = app_client(tmp_path, database, Processing(database, processing_ai, search, submit=lambda t: t()), revisions)

    # 1. Paste: Processing, its estimates and the weight lookups run to the end.
    started = client.post("/recipes/api/admin/recipes", json={"text": source("brownie")})
    assert started.status_code == 202, started.text
    recipe_id = started.json()["id"]
    draft = client.get(f"/recipes/api/admin/recipes/{recipe_id}").json()
    assert draft["processing"]["state"] == "done", draft["processing"]
    assert draft["weight_lookups"]["state"] == "done", draft["weight_lookups"]

    # 2. Every estimate is a Check item, not a Must fix.
    checks = [item["text"] for item in draft["working_copy"]["issues"]["check"]]
    assert any(t.startswith("Estimated yield: 16 brownies") for t in checks), checks
    assert any(t.startswith("Estimated total time: 1 hr 30 min") for t in checks), checks
    assert any(t.startswith("Estimated Base pan size: 8x8") for t in checks), checks
    must = [item["text"] for item in draft["working_copy"]["issues"]["must_fix"]]
    assert not any(("yield" in t.lower() or "time" in t.lower()) for t in must), must

    # 3. The Author accepts each estimate.
    for field in ("yield", "total_time", "active_time", "pan_size"):
        accepted = client.post(f"/recipes/api/admin/recipes/{recipe_id}/edits", json={"op": "accept_estimate", "field": field})
        assert accepted.status_code == 200, (field, accepted.text)
    draft = client.get(f"/recipes/api/admin/recipes/{recipe_id}").json()
    assert not any(item["text"].startswith("Estimated") for item in draft["working_copy"]["issues"]["check"])

    # 4. What still blocks Publish, the Author fixes in Review: a new Category, if one was proposed.
    must = draft["working_copy"]["issues"]["must_fix"]
    assert must == [], [item["text"] for item in must]

    # 5. Beginner and Expert are written.
    written = client.post(f"/recipes/api/admin/recipes/{recipe_id}/revisions")
    assert written.status_code in (200, 202), written.text
    draft = client.get(f"/recipes/api/admin/recipes/{recipe_id}").json()
    states = {level: draft[level]["state"] for level in ("beginner", "expert")}
    assert states == {"beginner": "done", "expert": "done"}, states

    # 6. Publish, and a Reader opens the page with the estimated values.
    published = client.post(f"/recipes/api/admin/recipes/{recipe_id}/publish")
    assert published.status_code == 200, published.text
    slug = published.json()["recipe"]["slug"]
    page = client.get(f"/recipes/api/recipes/{slug}")
    assert page.status_code == 200, page.text
    recipe = page.json()
    assert recipe["makes"] == "16 brownies"
    assert recipe["pan"] == "8×8 square pan"
    assert len(recipe["method"]) == 12
