"""Calendar-aware temporal ranking with fixed reference times and no model calls."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from mase.hybrid_recall import HybridReranker


def _scores(query: str, now: datetime, timestamps: dict[str, str]) -> dict[str, float]:
    rows = [{"id": key, "content": "meeting", "timestamp": value} for key, value in timestamps.items()]
    result = HybridReranker(alpha=0, beta=0, gamma=1).rerank(query, rows, query_time=now)
    return {row["id"]: row["hybrid_components"]["temporal"] for row in result}


@pytest.mark.parametrize("query", ["What did we do yesterday?", "昨天做了什么？"])
def test_yesterday_is_a_calendar_day_not_symmetric_recentness(query: str) -> None:
    now = datetime(2026, 10, 16, 12, tzinfo=timezone.utc)
    scores = _scores(query, now, {
        "yesterday": "2026-10-15T09:00:00+00:00",
        "today": "2026-10-16T09:00:00+00:00",
        "tomorrow": "2026-10-17T09:00:00+00:00",
    })
    assert scores == {"yesterday": 1.0, "today": 0.0, "tomorrow": 0.0}


@pytest.mark.parametrize("query", ["today", "今天"])
def test_today_excludes_yesterday_and_future_events(query: str) -> None:
    now = datetime(2026, 10, 16, 12, tzinfo=timezone.utc)
    scores = _scores(query, now, {
        "yesterday": "2026-10-15T23:59:59+00:00",
        "today": "2026-10-16T00:00:00+00:00",
        "future_today": "2026-10-16T15:00:00+00:00",
    })
    assert scores == {"yesterday": 0.0, "today": 1.0, "future_today": 0.0}


def test_week_boundaries_use_monday_and_distinguish_last_week() -> None:
    now = datetime(2026, 10, 19, 12, tzinfo=timezone.utc)
    rows = {
        "sunday": "2026-10-18T23:59:59+00:00",
        "monday": "2026-10-19T00:00:00+00:00",
    }
    assert _scores("last week", now, rows) == {"sunday": 1.0, "monday": 0.0}
    assert _scores("this week", now, rows) == {"sunday": 0.0, "monday": 1.0}


@pytest.mark.parametrize("query", ["last month", "上个月"])
def test_calendar_month_handles_leap_day(query: str) -> None:
    now = datetime(2024, 3, 15, 12, tzinfo=timezone.utc)
    scores = _scores(query, now, {
        "january": "2024-01-31T23:59:59+00:00",
        "february": "2024-02-29T12:00:00+00:00",
        "march": "2024-03-01T00:00:00+00:00",
    })
    assert scores == {"january": 0.0, "february": 1.0, "march": 0.0}


def test_reference_timezone_controls_day_boundaries() -> None:
    zone = timezone(timedelta(hours=10))
    now = datetime(2026, 10, 16, 1, tzinfo=zone)
    scores = _scores("昨天", now, {
        "yesterday_local": "2026-10-15T13:59:59Z",
        "today_local": "2026-10-15T14:00:00Z",
    })
    assert scores == {"yesterday_local": 1.0, "today_local": 0.0}


def test_naive_database_timestamps_are_interpreted_as_utc() -> None:
    now = datetime(2026, 10, 16, 1, tzinfo=timezone(timedelta(hours=10)))
    scores = _scores("yesterday", now, {
        "yesterday_local": "2026-10-15T13:59:59",
        "today_local": "2026-10-15T14:00:00",
    })
    assert scores == {"yesterday_local": 1.0, "today_local": 0.0}


def test_future_timestamp_gets_no_generic_recency_boost() -> None:
    now = datetime(2026, 10, 16, 12, tzinfo=timezone.utc)
    scores = _scores("recently", now, {
        "past": "2026-10-16T11:00:00Z",
        "future": "2026-10-16T13:00:00Z",
    })
    assert scores["past"] > scores["future"] == 0.0


@pytest.mark.parametrize("query", ["tomorrow", "明天"])
def test_explicit_future_query_can_select_future_day(query: str) -> None:
    now = datetime(2026, 10, 16, 12, tzinfo=timezone.utc)
    scores = _scores(query, now, {
        "today": "2026-10-16T11:00:00Z",
        "tomorrow": "2026-10-17T11:00:00Z",
    })
    assert scores == {"today": 0.0, "tomorrow": 1.0}
