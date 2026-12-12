"""The restart check (spec §6 "Restarts wait", §14 deploy step 3; spec-reader-chat §10.5): how
many Publishing stages and Recipe chat calls a restart should wait for. Prints the number and exits 0; exits 1 if the database can't be
asked (the restart then goes ahead).

    python -m recipes_api.stage_check

ops/restart.sh runs it in a one-off container from the image it is about to start, before both
of its callers restart the app: a deploy and a certificate renewal. What counts is
`working_copy.active_stage_count` (running stages that aren't stuck, and just-queued ones) plus
`chat_calls.active_count` (running chat calls that aren't stuck).
Prints no database URL or error text, only the error's class name.
"""

import os
import sys

import psycopg

from recipes_api import chat_calls
from recipes_api.db import database_url
from recipes_api.working_copy import active_stage_count


def main() -> int:
    url = database_url(os.environ)
    if url is None:
        print("stage_check: no database URL", file=sys.stderr)
        return 1
    try:
        with psycopg.connect(url, connect_timeout=5, sslmode="require") as conn:
            count = active_stage_count(conn) + chat_calls.active_count(conn)
    except psycopg.Error as exc:
        print(f"stage_check: database unreachable ({type(exc).__name__})", file=sys.stderr)
        return 1
    print(count)
    return 0


if __name__ == "__main__":
    sys.exit(main())
