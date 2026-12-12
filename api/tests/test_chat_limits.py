"""Recipe chat's limits that need no database (spec-reader-chat §10): the IP's HMAC and the
wait's wording. The counts themselves are in test_chat_config.py, against recipes-dev."""

import pytest

from recipes_api.chat_limits import client_hmac, day_used, hours_until


def test_the_ips_hmac_is_keyed_and_hides_the_address() -> None:
    one = client_hmac("key-one", "203.0.113.9")

    assert len(one) == 64 and "203" not in one
    assert one == client_hmac("key-one", "203.0.113.9")
    assert one != client_hmac("key-two", "203.0.113.9")
    assert one != client_hmac("key-one", "203.0.113.10")


def test_ipv6_callers_share_their_64() -> None:
    assert client_hmac("k", "2001:db8:1:2::1") == client_hmac("k", "2001:db8:1:2:ffff::9")
    assert client_hmac("k", "2001:db8:1:2::1") != client_hmac("k", "2001:db8:1:3::1")


@pytest.mark.parametrize(
    ("seconds", "hours"), [(1, 1), (1800, 1), (5399, 1), (5400, 2), (3.8 * 3600, 4), (23.9 * 3600, 24)]
)
def test_the_wait_is_whole_hours_at_least_one(seconds: float, hours: int) -> None:
    assert hours_until(seconds) == hours


def test_a_count_is_by_account_or_by_ip_never_both() -> None:
    with pytest.raises(ValueError):
        day_used(None, account_id="a", client="b")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        day_used(None)  # type: ignore[arg-type]
