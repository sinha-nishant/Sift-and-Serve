"""Writes the API's OpenAPI document, from the app itself (the live app doesn't serve it:
`openapi_url=None`). web/'s `npm run gen:api` turns it into web/src/api-types.ts.

    uv run python scripts/openapi.py [out.json]    # stdout without a path
"""

import json
import sys

from recipes_api.main import app


def document() -> str:
    return json.dumps(app.openapi(), indent=2, ensure_ascii=False) + "\n"


if __name__ == "__main__":
    if len(sys.argv) > 1:
        with open(sys.argv[1], "w", encoding="utf-8") as out:
            out.write(document())
    else:
        sys.stdout.write(document())
