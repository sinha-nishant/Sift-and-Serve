"""The Admin's out-of-credits email (spec-reader-chat §4, §10.4): any 402 from OpenRouter sends
at most one email a day, guarded by the `ai_credit_alerts` row so two processes can't both send.
recipes-dev's database in rolled-back transactions (two connections for two processes); a fake
Notifier, run inline."""

from collections.abc import Iterator
from typing import Any

import psycopg
import pytest
from fakes import OneConnectionDatabase
from test_waitlist_notify import FakeNotifier

from recipes_api.ai import CREDITS_URL
from recipes_api.db import DatabaseUrl
from recipes_api.notify import Announcements, admin_address, claim_daily_send

Conn = psycopg.Connection[Any]


class NotConfigured(FakeNotifier):
    configured = False


class NoDatabase:
    """Fails the test if anything is read."""

    def connection(self, timeout: float = 10.0) -> Any:
        raise AssertionError("the database was read")


def announcements(conn: Conn, notifier: FakeNotifier) -> Announcements:
    return Announcements(OneConnectionDatabase(conn), notifier, submit=lambda task: task())


def last_sent_hours_ago(conn: Conn, hours: float | None) -> None:
    conn.execute(
        "update ai_credit_alerts set last_sent_at = case when %s::float is null then null"
        " else now() - make_interval(secs => %s::float * 3600) end",
        (hours, hours),
    )


@pytest.fixture
def other_conn(db_url: DatabaseUrl) -> Iterator[Conn]:
    """A second process's connection, also rolled back."""
    with psycopg.connect(db_url, connect_timeout=10, sslmode="require") as conn:
        with conn.transaction(force_rollback=True):
            yield conn


def test_a_402_emails_the_admin_once_a_day(conn: Conn) -> None:
    last_sent_hours_ago(conn, None)
    notifier = FakeNotifier()

    announcements(conn, notifier).out_of_credits()
    announcements(conn, notifier).out_of_credits()

    assert len(notifier.sent) == 1
    to, subject, text = notifier.sent[0]
    assert to == admin_address(conn)
    assert subject == "Out of OpenRouter credits"
    assert CREDITS_URL in text
    assert "Recipe chat" in text and "Processing" in text and "Demo" in text


def test_after_a_day_the_next_402_emails_again(conn: Conn) -> None:
    last_sent_hours_ago(conn, None)
    notifier = FakeNotifier()
    announcements(conn, notifier).out_of_credits()

    last_sent_hours_ago(conn, 25)
    announcements(conn, notifier).out_of_credits()

    assert len(notifier.sent) == 2


def test_two_processes_send_one_email(conn: Conn, other_conn: Conn) -> None:
    last_sent_hours_ago(conn, None)
    first, second = FakeNotifier(), FakeNotifier()

    # Neither has committed: the second process doesn't wait for the first, and doesn't send.
    announcements(conn, first).out_of_credits()
    announcements(other_conn, second).out_of_credits()

    assert (len(first.sent), len(second.sent)) == (1, 0)


def test_the_claim_is_a_conditional_write(conn: Conn) -> None:
    last_sent_hours_ago(conn, 23)
    assert claim_daily_send(conn) is False

    last_sent_hours_ago(conn, 24.1)
    assert claim_daily_send(conn) is True
    assert claim_daily_send(conn) is False


def test_without_a_notifier_nothing_is_read_sent_or_claimed() -> None:
    notifier = NotConfigured()

    Announcements(NoDatabase(), notifier, submit=lambda task: task()).out_of_credits()

    assert notifier.sent == []


def test_a_failing_email_never_raises(conn: Conn) -> None:
    last_sent_hours_ago(conn, None)

    class Broken(FakeNotifier):
        def send(self, to: str, subject: str, text: str) -> None:
            raise RuntimeError("Resend is down")

    announcements(conn, Broken()).out_of_credits()


def test_a_failed_send_gives_the_day_back_so_the_next_402_emails(conn: Conn) -> None:
    last_sent_hours_ago(conn, None)

    class Broken(FakeNotifier):
        def send(self, to: str, subject: str, text: str) -> None:
            raise RuntimeError("Resend is down")

    announcements(conn, Broken()).out_of_credits()
    notifier = FakeNotifier()
    announcements(conn, notifier).out_of_credits()

    assert len(notifier.sent) == 1


def test_a_queue_that_refuses_never_raises() -> None:
    def refuse(task: Any) -> None:
        raise RuntimeError("shut down")

    Announcements(NoDatabase(), FakeNotifier(), submit=refuse).out_of_credits()
