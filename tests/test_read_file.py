"""Tests for streaming pagination in read_file (server.py)."""

from __future__ import annotations

import asyncio

from mcp_hwnative_sys import server


def _read(**kwargs):
    # read_file is an async tool (offloaded off the event loop).
    return asyncio.run(server.read_file(**kwargs))


def _pin_repo(monkeypatch, tmp_path):
    repo = server.RepoConfig("repo", tmp_path)
    monkeypatch.setattr(server, "_require_repo", lambda name: (tmp_path, repo))


def test_read_file_reports_exact_totals_and_next_offset(monkeypatch, tmp_path):
    _pin_repo(monkeypatch, tmp_path)
    (tmp_path / "f.txt").write_text(
        "".join(f"line{i}\n" for i in range(10)), encoding="utf-8"
    )

    result = _read(repo="repo", path="f.txt", offset=2, max_lines=3)

    assert result["total_lines"] == 10
    assert result["returned_lines"] == 3
    assert result["content"] == "line2\nline3\nline4"
    assert result["truncated"] is True
    assert result["next_offset"] == 5


def test_read_file_offset_past_eof_is_not_truncated(monkeypatch, tmp_path):
    _pin_repo(monkeypatch, tmp_path)
    (tmp_path / "f.txt").write_text(
        "".join(f"line{i}\n" for i in range(10)), encoding="utf-8"
    )

    result = _read(repo="repo", path="f.txt", offset=100, max_lines=3)

    assert result["total_lines"] == 10
    assert result["returned_lines"] == 0
    assert result["truncated"] is False
    assert "next_offset" not in result


def test_read_file_rejects_path_escape(monkeypatch, tmp_path):
    _pin_repo(monkeypatch, tmp_path)
    monkeypatch.setattr(server, "_require_repo", lambda name: (tmp_path, server.RepoConfig("repo", tmp_path / "repo")))
    (tmp_path / "repo").mkdir()
    (tmp_path / "secret.txt").write_text("nope", encoding="utf-8")

    try:
        _read(repo="repo", path="../secret.txt")
    except ValueError as exc:
        assert "escapes repository root" in str(exc)
    else:  # pragma: no cover - safety regression guard
        raise AssertionError("path escape was accepted")
