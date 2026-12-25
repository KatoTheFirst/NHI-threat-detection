from datetime import UTC, datetime, timedelta

import pytest

from app.analysis.behavior import (
    Observation,
    build_features,
    check_frequency,
    client_group,
    find_novelty,
    resource_group,
    source_group,
)
from app.db.models import EventOutcome

START = datetime(2026, 1, 5, tzinfo=UTC)  # thứ Hai
OK, DENIED = EventOutcome.SUCCEEDED, EventOutcome.DENIED


@pytest.mark.parametrize(
    ("bucket", "key", "expected"),
    [
        ("b", "reports/2026-01-15/a.csv", "b/reports/{n}-{n}-{n}/"),
        ("b", "reports/2027/02/x", "b/reports/{n}/{n}/"),
        ("b", "u/3f2504e0-4f89-41d3-9a0c-0305e82c3301/x", "b/u/{id}/"),
        ("b", "u/0123456789abcdef0123/x", "b/u/{id}/"),
        ("b", "facade/x", "b/facade/"),
        ("b", "a.txt", "b/"),
        ("b", None, "b"),
        (None, None, None),
    ],
)
def test_resource_group(bucket, key, expected):
    assert resource_group(bucket, key) == expected


def test_source_and_client_groups():
    assert source_group("192.0.2.77", None) == "net:192.0.2.0/24"
    assert source_group("2001:db8:1:2::3", None) == "net:2001:db8:1::/48"
    assert source_group("10.0.0.1", "vpce-1") == "vpce:vpce-1"
    assert source_group("s3.amazonaws.com", None) == "service:s3.amazonaws.com"
    assert source_group(None, None) is None
    assert client_group("[aws-cli/2.15.3 md/x]") == client_group("aws-cli/2.17") == "aws-cli/2"
    assert client_group("Boto3/1.34 x") == "boto3/1"
    assert client_group("curl") == "curl"
    assert client_group("[]") is None and client_group(None) is None


def daily(days=21, hour=1, count=lambda day: 20, **changes):
    values = {"api": "s3:Get", "outcome": OK, "resource": "r", "source": "n", "client": "c"}
    return [
        Observation(START + timedelta(days=day, hours=hour, seconds=i), **{**values, **changes})
        for day in range(days)
        for i in range(count(day))
    ]


def features(items, days=21, confirmed=True, **options):
    end = START + timedelta(days=days)
    return build_features(items, START, end, coverage_confirmed=confirmed, **options)[0]


def test_features_describe_history():
    items = daily() + daily(days=1, api="s3:Delete", outcome=DENIED)
    found, count = build_features(items, START, START + timedelta(days=21), coverage_confirmed=True)
    assert count == 440
    assert found["values"]["apis"] == {"s3:Get": 420}
    assert found["denied_apis"] == ["s3:Delete"]  # không vào tập bình thường
    assert found["hours_utc"][1] == 440
    assert found["success_rate"] == pytest.approx(420 / 440)
    assert found["failure_rate"] == pytest.approx(20 / 440)
    slots = found["frequency"]["s3:Get"]
    assert slots["weekday:1"] == {"n": 15, "median": 20, "mad": 0, "max": 20}
    assert slots["weekend:1"]["n"] == 6
    assert slots["weekday:14"] == {"n": 15, "median": 0, "mad": 0, "max": 0}


def test_empty_hours_are_zero_only_when_coverage_is_confirmed():
    slots = features(daily(), confirmed=False)["frequency"]["s3:Get"]
    assert set(slots) == {"weekday:1", "weekend:1", "any:1"}


def test_gaps_and_blocked_windows_are_not_counted_as_idle():
    first = START + timedelta(hours=1)
    gap = (
        START + timedelta(days=1, hours=1, minutes=30),
        START + timedelta(days=1, hours=1, minutes=40),
    )
    slots = features(daily(), gaps=[gap], blocked={("s3:Get", first)})["frequency"]["s3:Get"]
    assert slots["weekday:1"]["n"] == 13
    assert slots["weekday:14"]["n"] == 15


@pytest.mark.parametrize(
    ("items", "reason"),
    [
        (daily(days=1, count=lambda _: 29), "too_few_events"),
        (daily(days=4), "too_few_days"),
        (daily(days=5), None),
        (daily(source=None), None),
    ],
)
def test_sufficiency(items, reason):
    found = features(items)["sufficiency"]
    assert found["apis"]["reason"] == reason
    if items[0].source is None:
        assert found["sources"]["reason"] == "too_few_events"


def test_novelty_ignores_unknown_values_and_insufficient_features():
    history = features(daily(source=None))
    event = Observation(START, "s3:Put", OK, "other", "net", None)
    assert {n.feature for n in find_novelty(event, history)} == {"apis", "resources"}
    empty = features(daily(days=1))
    assert find_novelty(event, empty) == []


def test_api_denied_in_training_is_still_new():
    history = features(daily() + daily(api="s3:Delete", outcome=DENIED))
    [novelty] = find_novelty(Observation(START, "s3:Delete", OK), history)
    assert novelty.seen_denied


def slot(n=15, center=20, mad=0):
    return {"weekday:1": {"n": n, "median": center, "mad": mad, "max": center}}


MONDAY_1AM = START + timedelta(hours=1)


@pytest.mark.parametrize(
    ("observed", "slots", "unusual"),
    [
        (20, slot(), False),
        (35, slot(), False),  # MAD = 0: sàn sqrt(20) ≈ 4.47, ngưỡng khoảng 35.7
        (36, slot(), True),
        (0, slot(), False),  # chỉ xét phía tăng
        (4, slot(center=0), False),  # điểm cao nhưng chênh lệch quá nhỏ
        (5, slot(center=0), True),
        (50, slot(mad=10), False),  # lịch sử dao động mạnh
        (72, slot(mad=10), True),
        (999, slot(n=4), None),
        (999, {}, None),
    ],
)
def test_frequency(observed, slots, unusual):
    assert check_frequency(observed, MONDAY_1AM, slots).unusual is unusual


def test_score_equals_modified_z_score_when_mad_is_large():
    result = check_frequency(70, MONDAY_1AM, slot(mad=10))
    assert result.score == pytest.approx(0.6745 * 50 / 10, abs=0.01)
    assert not result.floor_used


def test_outliers_in_history_do_not_hide_a_burst():
    noisy = features(daily(count=lambda day: 2000 if day in (3, 9) else 20))
    assert check_frequency(200, MONDAY_1AM, noisy["frequency"]["s3:Get"]).unusual


def test_weekend_schedule_is_compared_separately_or_with_fallback():
    weekdays_only = daily(count=lambda day: 0 if day % 7 >= 5 else 100)
    history = features(weekdays_only)["frequency"]["s3:Get"]
    saturday = MONDAY_1AM + timedelta(days=5)
    assert check_frequency(100, MONDAY_1AM, history).unusual is False
    result = check_frequency(100, saturday, history)
    assert (result.unusual, result.slot) == (True, "weekend:1")

    short = features(daily(days=7, count=lambda _: 20), days=7)["frequency"]["s3:Get"]
    result = check_frequency(20, saturday, short)
    assert (result.unusual, result.slot, result.fallback) == (False, "any:1", True)
