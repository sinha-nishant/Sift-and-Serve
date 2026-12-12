"""The restart check that ops/restart.sh runs before a deploy or certificate restart."""

import psycopg
import pytest

from recipes_api import chat_calls, stage_check
from recipes_api.db import DIRECT_URL, POOLER_URL, USE_POOLER, DatabaseUrl


@pytest.fixture(autouse=True)
def no_database_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (DIRECT_URL, POOLER_URL, USE_POOLER):
        monkeypatch.delenv(name, raising=False)


def test_it_prints_how_many_stages_a_restart_should_wait_for(
    db_url: DatabaseUrl, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv(DIRECT_URL, db_url)
    assert stage_check.main() == 0
    assert capsys.readouterr().out.strip().isdigit()


def test_without_a_database_it_fails_so_the_restart_goes_ahead(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert stage_check.main() == 1
    assert capsys.readouterr().out == ""


def test_an_unreachable_database_fails_without_printing_the_url(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv(DIRECT_URL, "postgresql://user:secret-password@127.0.0.1:9/x")
    assert stage_check.main() == 1
    output = capsys.readouterr()
    assert output.out == ""
    assert "secret-password" not in output.err and "127.0.0.1" not in output.err


class _FakeConnection:
    def __enter__(self) -> "_FakeConnection":
        return self

    def __exit__(self, *_: object) -> None:
        return None


def test_it_adds_running_chat_calls_to_the_stages(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Spec-reader-chat §10.5. `main` opens its own connection, so a test's rolled-back rows
    can't reach it: the counts are faked here, and `chat_calls.active_count` is tested on its
    own (test_chat_calls.py)."""
    monkeypatch.setenv(DIRECT_URL, "postgresql://user@127.0.0.1:9/x")
    monkeypatch.setattr(psycopg, "connect", lambda *a, **k: _FakeConnection())
    monkeypatch.setattr(stage_check, "active_stage_count", lambda conn: 1)
    monkeypatch.setattr(chat_calls, "active_count", lambda conn: 2)

    assert stage_check.main() == 0
    assert capsys.readouterr().out.strip() == "3"
