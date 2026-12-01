"""Tests for multi-repo attribution in search_tracker (tracker.py)."""

from __future__ import annotations

import mcp_hwnative_sys.tracker as tracker


def test_search_requests_the_repository_json_field(monkeypatch):
    calls: list[list[str]] = []

    def fake_run_gh(args):
        calls.append(args)
        return [], None

    monkeypatch.setattr(tracker, "_run_gh", fake_run_gh)
    tracker.search_tracker_impl("query", repo="pypto,simpler", kind="issues")

    payload_fields = calls[0][calls[0].index("--json") + 1].split(",")
    assert "repository" in payload_fields


def test_hits_are_attributed_to_their_own_repository(monkeypatch):
    payload = [
        {
            "number": 7,
            "title": "runtime fix",
            "state": "OPEN",
            "url": "https://example/7",
            "updatedAt": "2026-01-01T00:00:00Z",
            "body": "body",
            "repository": {"nameWithOwner": "hw-native-sys/simpler"},
        }
    ]
    monkeypatch.setattr(tracker, "_run_gh", lambda args: (payload, None))

    result = tracker.search_tracker_impl("query", repo="pypto,simpler", kind="issues")
    assert result["hits"][0]["repo"] == "hw-native-sys/simpler"


def test_leading_dash_query_is_escaped(monkeypatch):
    calls: list[list[str]] = []

    def fake_run_gh(args):
        calls.append(args)
        return [], None

    monkeypatch.setattr(tracker, "_run_gh", fake_run_gh)
    tracker.search_tracker_impl("-label:bug", repo="pypto", kind="issues")
    assert calls[0][-2:] == ["--", "-label:bug"]
