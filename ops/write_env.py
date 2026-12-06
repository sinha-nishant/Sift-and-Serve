#!/usr/bin/env python3
"""Rebuilds the app's .env from one Parameter Store path (SecureStrings, decrypted).

Run as root by ops/deploy.sh:  python3 write_env.py /recipes/dev /opt/recipes/.env

Uses Ubuntu's python3-boto3 and the server's Systems Manager role (the SSM Agent keeps its
credentials in /root/.aws/credentials). Every parameter directly under the path becomes one
NAME=value line; the names in REQUIRED must be there and non-empty. The file is replaced
atomically, owned by the app user, mode 0600.

Never prints, logs or raises with a value: errors name the parameter only.
"""

import argparse
import os
import pwd
import re
import sys
import tempfile
from pathlib import Path
from typing import Any

REQUIRED = (
    "SUPABASE_URL",
    "SUPABASE_PUBLISHABLE_KEY",
    "SUPABASE_SECRET_KEY",
    "SUPABASE_DIRECT_DB_URL",
    "SUPABASE_SESSION_POOLER_DB_URL",
    "AUTHOR_USER_ID",
    "AI_GATEWAY_API_KEY",
)
ENV_NAME = re.compile(r"^[A-Z_][A-Z0-9_]*$")


def fetch(ssm: Any, path: str) -> dict[str, str]:
    """Every parameter directly under `path`, by its last name segment."""
    params: dict[str, str] = {}
    pages = ssm.get_paginator("get_parameters_by_path").paginate(
        Path=path, WithDecryption=True, Recursive=False
    )
    for page in pages:
        for param in page["Parameters"]:
            params[param["Name"].rsplit("/", 1)[-1]] = param["Value"]
    return params


def render(params: dict[str, str]) -> str:
    """Docker --env-file text: NAME=value, one per line, no quoting."""
    missing = [name for name in REQUIRED if not params.get(name)]
    if missing:
        raise ValueError(f"missing or empty in Parameter Store: {', '.join(missing)}")
    for name, value in params.items():
        if not ENV_NAME.match(name):
            raise ValueError(f"not an environment variable name: {name!r}")
        if any(c in value for c in "\r\n\0"):
            raise ValueError(f"{name} has a line break or NUL in its value")
    return "".join(f"{name}={params[name]}\n" for name in sorted(params))


def write(content: str, dest: Path, uid: int, gid: int) -> None:
    """Replaces `dest` atomically; the new file is 0600 from the start (mkstemp)."""
    fd, tmp = tempfile.mkstemp(dir=dest.parent, prefix=".env.")
    try:
        with os.fdopen(fd, "w") as f:
            f.write(content)
        os.chown(tmp, uid, gid)
        os.chmod(tmp, 0o600)
        os.replace(tmp, dest)
    except BaseException:
        os.unlink(tmp)
        raise


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("path", help="Parameter Store path, e.g. /recipes/dev")
    parser.add_argument("dest", type=Path, help="the .env to replace")
    parser.add_argument("--owner", default="recipes", help="user (and group) to own it")
    parser.add_argument("--region", default="us-east-1")
    args = parser.parse_args()

    import boto3  # Ubuntu's python3-boto3; imported here so the tests don't need it

    try:
        params = fetch(boto3.client("ssm", region_name=args.region), args.path.rstrip("/"))
        content = render(params)
    except ValueError as error:
        print(f"write_env: {error}", file=sys.stderr)
        return 1
    owner = pwd.getpwnam(args.owner)
    write(content, args.dest, owner.pw_uid, owner.pw_gid)
    print(f"write_env: wrote {len(params)} names from {args.path} to {args.dest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
