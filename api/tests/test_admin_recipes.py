"""The Admin API's Processing routes: "Process my recipe" and the draft page's 5 s check.
recipes-dev's database in a rolled-back transaction, a fake AI, the Author's check overridden
(test_auth.py covers the check itself)."""

from datetime import datetime
from pathlib import Path
from typing import Any

import psycopg
import pytest
from fakes import admin_id, Answer, FakeAI, FakeSearch, OneConnectionDatabase, issue_texts, parsed, source, the_admin
from fastapi.testclient import TestClient

from recipes_api.ai import AIBudgetReached, AIUnavailable
from recipes_api.auth import AdminAuth, Author, require_author
from recipes_api.db import Database
from recipes_api.main import create_app
from recipes_api.revisions import Revisions
from recipes_api.processing import Processing
from recipes_api.working_copy import INTERRUPTED, STUCK, stage_running

Conn = psycopg.Connection[Any]


def app_client(
    tmp_path: Path, database: Database, processing: Processing, revisions: Revisions | None = None
) -> TestClient:
    app = create_app(
        web_dist=tmp_path,
        database=database,
        auth=AdminAuth(verifier=None),
        processing=processing,
        revisions=revisions or Revisions(database, None, None, None, submit=lambda t: t()),
    )
    with database.connection() as conn:
        admin = the_admin(conn)
    app.dependency_overrides[require_author] = lambda: admin
    return TestClient(app)


@pytest.fixture
def queued() -> list[Any]:
    return []


@pytest.fixture
def client(conn: Conn, tmp_path: Path, queued: list[Any]) -> TestClient:
    database = OneConnectionDatabase(conn)
    ai = FakeAI([Answer.of(parsed("pao-de-queijo"))])
    search = FakeSearch({"whole milk": 244, "olive oil": 216})
    return app_client(tmp_path, database, Processing(database, ai, search, submit=queued.append))


def test_processing_a_paste_answers_at_once_and_the_draft_page_follows_it(
    client: TestClient, queued: list[Any]
) -> None:
    started = client.post("/recipes/api/admin/recipes", json={"text": source("pao-de-queijo")})
    assert started.status_code == 202
    assert started.headers["cache-control"] == "no-store"
    recipe_id = started.json()["id"]

    waiting = client.get(f"/recipes/api/admin/recipes/{recipe_id}").json()
    assert waiting["recipe"]["state"] == "draft"
    assert waiting["processing"]["state"] == "waiting"
    assert waiting["processing"]["estimate_seconds"] == 60
    assert waiting["processing"]["estimate_max_seconds"] == 90
    # The page's clock ticks from the run's start; a waiting stage hasn't started.
    assert waiting["processing"]["started_at"] is None
    assert waiting["working_copy"] is None
    assert waiting["weight_lookups"] is None  # queued once Processing is done

    queued.pop()()  # the background task
    done = client.get(f"/recipes/api/admin/recipes/{recipe_id}").json()

    assert done["processing"]["state"] == "done"
    assert done["processing"]["progress"] == "Ingredients: 11 · Links: 18 · Steps: 8"
    started_at = datetime.fromisoformat(done["processing"]["started_at"])
    assert started_at.tzinfo is not None
    assert done["recipe"]["title"] == "Pão de Queijo"
    assert done["recipe"]["slug"].startswith("pao-de-queijo")
    draft = done["working_copy"]
    assert draft["title"] == "Pão de Queijo"
    assert [e["name"] for e in draft["equipment"] if e["is_base_pan"]] == ["half sheet pan"]
    flour = draft["groups"][0]["lines"][0]
    assert {k: v for k, v in flour.items() if k in ("item", "brand", "amount", "prep_note", "substitution_note", "optional", "looked_up")} == {
        "item": "Tapioca flour",
        "brand": "",
        "amount": "260 g (2¼ cups)",
        "prep_note": "",
        "substitution_note": "",
        "optional": False,
        "looked_up": [],
    }
    assert draft["method"][0]["text"] == "Preheat oven to {r2}."
    assert draft["references"]["r2"]["kind"] == "temperature"
    assert draft["references"]["r2"]["label"] == "400°F (200°C)"
    # The times are the Author's to fill in: Processing leaves them empty, a Must fix.
    assert draft["times"] == {
        "active": {"minutes": None, "text": ""},
        "total": {"minutes": None, "text": ""},
    }
    assert "Missing yield" in issue_texts(draft["issues"]["must_fix"])
    assert "Missing total time" in issue_texts(draft["issues"]["must_fix"])
    # Then the weight lookups: the milk and oil get grams, with their sources.
    assert done["weight_lookups"]["state"] == "done"
    milk = draft["groups"][0]["lines"][6]
    assert milk["amount"] == "⅞ cup (214 g)"
    assert milk["looked_up"] == [
        {"text": "214 g", "source": "https://example.com/whole-milk", "note": "Whole milk: per cup"}
    ]


def processed(client: TestClient, queued: list[Any]) -> int:
    recipe_id: int = client.post("/recipes/api/admin/recipes", json={"text": "pão"}).json()["id"]
    queued.pop()()
    return recipe_id


def test_the_draft_page_shows_the_computed_scales(client: TestClient, queued: list[Any]) -> None:
    recipe_id = processed(client, queued)
    view = client.get(f"/recipes/api/admin/recipes/{recipe_id}").json()["scales"]

    half, one, double = view["scales"]
    assert [s["label"] for s in (half, one, double)] == ["½×", "1×", "2×"]
    # A half sheet keeps the same sheet at ½× and uses two at 2×, with no warning.
    assert half["pan"] == "13×18 half sheet pan"
    assert double["pan"] == "two 13×18 half sheet pans"
    assert double["opening_note"] == "Divide the batter evenly between the two pans."
    assert not any(s["untested_warning"] for s in view["scales"])
    assert one["overrides"] is None
    assert double["overrides"] == {"pan": None, "bake_time": None, "oven_temperature": None, "stale": []}
    assert double["bake_time"] == "15–18 minutes"
    assert double["oven_temperature"] == "400°F (200°C)"
    # Tapioca flour, 260 g (2¼ cups), and 1½ eggs whose rest is for the egg wash.
    assert double["groups"][0]["lines"][0] == {
        "item": "Tapioca flour",
        "amount": "520 g (4½ cups)",
        "hint": "",
    }
    eggs = [ln for g in half["groups"] for ln in g["lines"] if ln["item"] == "Egg"]
    assert eggs == [{"item": "Egg", "amount": "¾ large", "hint": ""}]
    assert {"name": "rectangular pan", "size": "9x13"} in view["pan_options"]


def test_the_author_overrides_a_scale(client: TestClient, queued: list[Any]) -> None:
    recipe_id = processed(client, queued)
    response = client.put(
        f"/recipes/api/admin/recipes/{recipe_id}/scales/double",
        json={
            "pan": {"name": "rectangular pan", "size": "9x13", "count": 2},
            "bake_time": {"min": 20, "max": 24},
            "oven_temperature": 375,
        },
    )
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    double = response.json()["scales"]["scales"][2]
    assert double["pan"] == "two 9×13 rectangular pans"
    assert double["bake_time"] == "20–24 minutes"
    assert double["oven_temperature"] == "375°F (190°C)"
    assert double["overrides"] == {
        "pan": {"name": "rectangular pan", "size": "9x13", "count": 2},
        "bake_time": {"min": 20, "max": 24},
        "oven_temperature": 375,
        "stale": [],
    }
    # The page's next check sees the same.
    again = client.get(f"/recipes/api/admin/recipes/{recipe_id}").json()
    assert again["scales"]["scales"][2]["pan"] == "two 9×13 rectangular pans"

    cleared = client.put(f"/recipes/api/admin/recipes/{recipe_id}/scales/double", json={})
    assert cleared.json()["scales"]["scales"][2]["pan"] == "two 13×18 half sheet pans"


@pytest.mark.parametrize(
    ("scale", "body", "status"),
    [
        ("double", {"pan": {"name": "wok", "size": "14 inch"}}, 422),
        ("double", {"pan": {"name": "square pan", "size": "8x8", "count": 3}}, 422),
        ("double", {"bake_time": {"min": 30, "max": 20}}, 422),
        ("double", {"oven_temperature": 2000}, 422),
        ("triple", {}, 422),
    ],
)
def test_bad_overrides_are_refused(
    client: TestClient, queued: list[Any], scale: str, body: dict[str, Any], status: int
) -> None:
    recipe_id = processed(client, queued)
    response = client.put(f"/recipes/api/admin/recipes/{recipe_id}/scales/{scale}", json=body)
    assert response.status_code == status


def test_overrides_need_a_processed_recipe(client: TestClient) -> None:
    recipe_id = client.post("/recipes/api/admin/recipes", json={"text": "pão"}).json()["id"]
    url = f"/recipes/api/admin/recipes/{recipe_id}/scales/half"
    assert client.put(url, json={}).status_code == 409
    assert client.put("/recipes/api/admin/recipes/-1/scales/half", json={}).status_code == 404


def test_an_empty_paste_is_refused(client: TestClient) -> None:
    response = client.post("/recipes/api/admin/recipes", json={"text": "  \n "})
    assert response.status_code == 422
    assert response.json() == {"detail": "Paste a recipe first."}


def test_a_huge_paste_is_refused(client: TestClient) -> None:
    response = client.post("/recipes/api/admin/recipes", json={"text": "x" * 50_001})
    assert response.status_code == 422
    # A plain sentence for the page to show, not FastAPI's list of validation errors.
    assert response.json() == {"detail": "That's too long to be one recipe: keep it under 50,000 characters."}


def test_a_paste_at_the_limit_is_accepted(client: TestClient) -> None:
    response = client.post("/recipes/api/admin/recipes", json={"text": "x" * 50_000})
    assert response.status_code != 422


def test_an_unknown_recipe_is_404(client: TestClient) -> None:
    assert client.get("/recipes/api/admin/recipes/-1").status_code == 404


def test_without_an_ai_key_processing_is_503(conn: Conn, tmp_path: Path) -> None:
    database = OneConnectionDatabase(conn)
    client = app_client(tmp_path, database, Processing(database, None, submit=lambda t: t()))
    response = client.post("/recipes/api/admin/recipes", json={"text": "Brownies"})
    assert response.status_code == 503


def test_the_routes_need_the_author(tmp_path: Path) -> None:
    app = create_app(
        web_dist=tmp_path,
        database=Database(None),
        auth=AdminAuth(verifier=None),
        processing=Processing(Database(None), None, submit=lambda t: t()),
    )
    client = TestClient(app)
    # Not configured: refused before any route runs (503, never a pass).
    assert client.post("/recipes/api/admin/recipes", json={"text": "x"}).status_code == 503
    assert client.get("/recipes/api/admin/recipes/1").status_code == 503
    assert client.post("/recipes/api/admin/recipes/1/stages/processing/retry").status_code == 503


# ---------- failures and Retry (spec §6, Failures) ----------


def failing_client(conn: Conn, tmp_path: Path, answers: list[Answer], queued: list[Any]) -> TestClient:
    database = OneConnectionDatabase(conn)
    return app_client(tmp_path, database, Processing(database, FakeAI(answers), submit=queued.append))


def test_a_failed_stage_offers_retry_which_runs_it_again(conn: Conn, tmp_path: Path) -> None:
    queued: list[Any] = []
    client = failing_client(
        conn, tmp_path, [Answer(error=AIUnavailable()), Answer.of(parsed("pao-de-queijo"))], queued
    )
    recipe_id = client.post("/recipes/api/admin/recipes", json={"text": source("pao-de-queijo")}).json()["id"]
    queued.pop()()

    failed = client.get(f"/recipes/api/admin/recipes/{recipe_id}").json()["processing"]
    assert failed["state"] == "failed"
    assert failed["error"] == "Couldn't reach the AI service."
    assert failed["can_retry"] is True
    assert failed["error_link"] is None

    retried = client.post(f"/recipes/api/admin/recipes/{recipe_id}/stages/processing/retry")
    assert retried.status_code == 202
    assert retried.headers["cache-control"] == "no-store"
    waiting = client.get(f"/recipes/api/admin/recipes/{recipe_id}").json()["processing"]
    assert (waiting["state"], waiting["error"], waiting["can_retry"]) == ("waiting", None, False)
    # The new run hasn't started: no clock from the failed run's start.
    assert (waiting["started_at"], waiting["elapsed_seconds"]) == (None, None)

    queued.pop()()
    done = client.get(f"/recipes/api/admin/recipes/{recipe_id}").json()
    assert done["processing"]["state"] == "done"
    assert done["working_copy"]["title"] == "Pão de Queijo"

    # Done: nothing to retry.
    again = client.post(f"/recipes/api/admin/recipes/{recipe_id}/stages/processing/retry")
    assert again.status_code == 409
    assert again.json() == {"detail": "Only a stage that failed can be retried."}


def test_retry_of_an_unknown_recipe_or_stage_is_404(client: TestClient) -> None:
    assert client.post("/recipes/api/admin/recipes/-1/stages/processing/retry").status_code == 404
    assert client.post("/recipes/api/admin/recipes/1/stages/frosting/retry").status_code == 404


def test_spent_credits_link_to_openrouter_billing(conn: Conn, tmp_path: Path) -> None:
    queued: list[Any] = []
    client = failing_client(conn, tmp_path, [Answer(error=AIBudgetReached())], queued)
    recipe_id = client.post("/recipes/api/admin/recipes", json={"text": "Brownies"}).json()["id"]
    queued.pop()()

    failed = client.get(f"/recipes/api/admin/recipes/{recipe_id}").json()["processing"]
    assert failed["error"] == "Out of AI credits: add credits on OpenRouter."
    assert failed["error_link"] == {"label": "Add OpenRouter credits", "url": "https://openrouter.ai/credits"}
    assert failed["can_retry"] is True


def test_a_running_stage_quiet_for_60_s_shows_as_failed_with_retry(conn: Conn, tmp_path: Path) -> None:
    queued: list[Any] = []
    client = failing_client(conn, tmp_path, [], queued)
    recipe_id = client.post("/recipes/api/admin/recipes", json={"text": "Brownies"}).json()["id"]
    stage_running(conn, recipe_id)  # the task started, then hung

    conn.execute(
        "update publishing_stages set last_progress_at = clock_timestamp() - interval '59 seconds'"
        " where recipe_id = %s",
        (recipe_id,),
    )
    assert client.get(f"/recipes/api/admin/recipes/{recipe_id}").json()["processing"]["state"] == "running"

    conn.execute(
        "update publishing_stages set last_progress_at = clock_timestamp() - interval '61 seconds'"
        " where recipe_id = %s",
        (recipe_id,),
    )
    stuck = client.get(f"/recipes/api/admin/recipes/{recipe_id}").json()["processing"]
    assert (stuck["state"], stuck["error"], stuck["can_retry"]) == ("failed", STUCK, True)


def test_on_startup_running_stages_are_marked_interrupted(conn: Conn, tmp_path: Path) -> None:
    queued: list[Any] = []
    database = OneConnectionDatabase(conn)
    processing = Processing(database, FakeAI([]), submit=queued.append)
    recipe_id = processing.start("Brownies", admin_id(conn))
    stage_running(conn, recipe_id)

    with app_client(tmp_path, database, processing) as client:  # starts the app (its lifespan)
        stage = client.get(f"/recipes/api/admin/recipes/{recipe_id}").json()["processing"]

    assert (stage["state"], stage["error"], stage["can_retry"]) == ("failed", INTERRUPTED, True)
