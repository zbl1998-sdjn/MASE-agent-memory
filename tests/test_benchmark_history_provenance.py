"""Conversation ingestion preserves source metadata and session boundaries."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from benchmarks.runner import _ingest_turns_into_mase
from benchmarks.schemas import BenchmarkTurn
from mase.benchmark_notetaker import BenchmarkNotetaker


def _ingest(tmp_path, monkeypatch, turns):
    monkeypatch.setenv("MASE_MEMORY_LAYOUT", "sqlite")
    monkeypatch.setenv("MASE_GOVERNANCE_DUAL_WRITE", "0")
    notetaker = BenchmarkNotetaker(db_path=tmp_path / "history.sqlite3")
    _ingest_turns_into_mase(SimpleNamespace(notetaker_agent=notetaker), turns)
    rows = notetaker.fetch_all_chronological()
    for row in rows:
        row["decoded_metadata"] = json.loads(row["metadata"])
    return rows


def test_orphan_assistant_keeps_own_source_without_user_attribution(tmp_path, monkeypatch):
    turn = BenchmarkTurn(
        role="assistant", content="The observatory is open after sunset.",
        timestamp="2024/02/14 (Wed) 19:30", session_id="session-sky",
    )
    rows = _ingest(tmp_path, monkeypatch, [turn])
    assert len(rows) == 1
    row = rows[0]
    assert row["role"] == "assistant"
    assert row["content"].startswith("Assistant: " + turn.content)
    assert "User:" not in row["content"]
    assert row["decoded_metadata"]["session_id"] == turn.session_id
    assert row["decoded_metadata"]["timestamp"] == turn.timestamp
    assert row["decoded_metadata"]["source"] == "benchmark_history"


def test_different_nonempty_sessions_do_not_form_a_dialogue_pair(tmp_path, monkeypatch):
    user = BenchmarkTurn("user", "My parcel is stored in locker forty.", "2024-03-02", "session-parcel")
    assistant = BenchmarkTurn("assistant", "The archive closes at six.", "2024-07-05", "session-archive")
    rows = _ingest(tmp_path, monkeypatch, [user, assistant])
    assert len(rows) == 2
    assert [row["role"] for row in rows] == ["user", "assistant"]
    assert rows[0]["content"].startswith("User: " + user.content)
    assert "Assistant:" not in rows[0]["content"]
    assert rows[1]["content"].startswith("Assistant: " + assistant.content)
    assert "User:" not in rows[1]["content"]
    assert [row["decoded_metadata"]["session_id"] for row in rows] == [user.session_id, assistant.session_id]
    assert [row["decoded_metadata"]["timestamp"] for row in rows] == [user.timestamp, assistant.timestamp]
    assert [row["decoded_metadata"]["benchmark_turn_index"] for row in rows] == [1, 2]
    assert rows[0]["decoded_metadata"]["source"] == "benchmark_history_incomplete"


def test_normal_same_session_pair_preserves_both_roles_and_order(tmp_path, monkeypatch):
    user = BenchmarkTurn("user", "I adopted a grey rabbit.", "2024-01-12", "session-pet")
    assistant = BenchmarkTurn("assistant", "A quiet space will help it settle.", "2024-01-12", "session-pet")
    rows = _ingest(tmp_path, monkeypatch, [user, assistant])
    assert len(rows) == 1
    assert rows[0]["content"].startswith("User: " + user.content + "\nAssistant: " + assistant.content)
    assert rows[0]["decoded_metadata"]["session_id"] == "session-pet"
    assert rows[0]["decoded_metadata"]["timestamp"] == user.timestamp


def test_consecutive_users_and_trailing_user_preserve_every_turn(tmp_path, monkeypatch):
    turns = [
        BenchmarkTurn("user", "I prefer the blue notebook.", "2024-04-01", "session-stationery"),
        BenchmarkTurn("user", "The green notebook is now my choice.", "2024-04-02", "session-stationery"),
        BenchmarkTurn("assistant", "I have noted your latest choice.", "2024-04-02", "session-stationery"),
        BenchmarkTurn("user", "My train leaves at noon.", "2024-05-09", "session-travel"),
    ]
    rows = _ingest(tmp_path, monkeypatch, turns)
    assert len(rows) == 3
    expected_bodies = [
        "User: " + turns[0].content,
        "User: " + turns[1].content + "\nAssistant: " + turns[2].content,
        "User: " + turns[3].content,
    ]
    assert all(row["content"].startswith(body) for row, body in zip(rows, expected_bodies, strict=True))
    assert [row["decoded_metadata"]["timestamp"] for row in rows] == ["2024-04-01", "2024-04-02", "2024-05-09"]
    assert [row["decoded_metadata"]["session_id"] for row in rows] == ["session-stationery", "session-stationery", "session-travel"]
    assert [row["decoded_metadata"]["benchmark_turn_index"] for row in rows] == [1, 2, 3]


@pytest.mark.parametrize("user_session,assistant_session", [
    (None, "session-next"), ("session-first", None), (None, None),
])
def test_unknown_session_metadata_preserves_existing_pairing(tmp_path, monkeypatch, user_session, assistant_session):
    turns = [
        BenchmarkTurn("user", "The ticket is confirmed.", "2024-08-01", user_session),
        BenchmarkTurn("assistant", "Keep the receipt for entry.", "2024-08-01", assistant_session),
    ]
    rows = _ingest(tmp_path, monkeypatch, turns)
    assert len(rows) == 1
    assert rows[0]["content"].startswith("User: " + turns[0].content + "\nAssistant: " + turns[1].content)
