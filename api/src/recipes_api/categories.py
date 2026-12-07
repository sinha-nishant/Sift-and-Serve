"""The Categories list in the Admin area (spec §10, §3 Category).

The Author grows the list and can rename a Category; none is ever removed, so there is no
delete. Recipes, Working copies and Milestones all hold a Category by id, so a rename shows
its new name everywhere at once (home-page chips, recipe pages, Milestones) and a Milestone
restore never undoes it. A Category that Processing proposes stays on its Working copy
(`proposed_category`) and joins this list only when its Recipe is published (publish.py).
"""

from typing import Any

from recipes_api.working_copy import Conn

MAX_NAME_CHARACTERS = 60


class CategoryError(Exception):
    """A rename the Author can't make: `status` 404, 409 or 422, with what to tell them."""

    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail


def list_categories(conn: Conn) -> list[dict[str, Any]]:
    """Every Category, A to Z, with how many Recipes use it (live, or on a draft's or pending
    Working copy; any state) and how many published Recipes are in it."""
    rows = conn.execute(
        "with uses as ("
        "  select category_id, id as recipe_id from recipes where category_id is not null"
        "  union select category_id, recipe_id from recipe_contents where category_id is not null"
        ")"
        " select c.id, c.name, count(distinct u.recipe_id),"
        "  (select count(*) from recipes r where r.category_id = c.id and r.state = 'published')"
        " from categories c left join uses u on u.category_id = c.id"
        " group by c.id order by lower(c.name), c.id"
    )
    return [
        {"id": id_, "name": name, "recipes": recipes, "published": published}
        for id_, name, recipes, published in rows
    ]


def rename_category(conn: Conn, category_id: int, name: str) -> dict[str, Any]:
    """Rename one Category and answer with it as the list shows it. Another Category's name
    (case doesn't matter: "cookies" is "Cookies") is refused; a change of case alone is fine."""
    new_name = " ".join(name.split())
    if not new_name:
        raise CategoryError(422, "Name the Category.")
    current = conn.execute("select name from categories where id = %s", (category_id,)).fetchone()
    if current is None:
        raise CategoryError(404, "No such Category.")
    # A name Processing proposed may already be longer; a rename may keep it, not lengthen it.
    if len(new_name) > max(MAX_NAME_CHARACTERS, len(current[0])):
        raise CategoryError(422, f"Keep the name to {MAX_NAME_CHARACTERS} characters.")
    clash = conn.execute(
        "select name from categories where lower(name) = lower(%s) and id <> %s", (new_name, category_id)
    ).fetchone()
    if clash is not None:
        raise CategoryError(409, f"There's already a Category named “{clash[0]}”.")
    conn.execute("update categories set name = %s where id = %s", (new_name, category_id))
    return next(c for c in list_categories(conn) if c["id"] == category_id)
