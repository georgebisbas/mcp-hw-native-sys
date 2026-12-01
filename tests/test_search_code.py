"""Tests for search_code's ripgrep JSON parsing and pagination."""

from __future__ import annotations

import asyncio
import shutil

import pytest

from mcp_hwnative_sys import server

pytestmark = pytest.mark.skipif(shutil.which("rg") is None, reason="ripgrep is required")


def _search(*args, **kwargs):
    # search_code is an async tool (offloaded off the event loop).
    return asyncio.run(server.search_code(*args, **kwargs))


@pytest.fixture()
def one_repo(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "a.py").write_text(
        "alpha\nbeta match\ngamma\ndelta\nepsilon match\nzeta\n",
        encoding="utf-8",
    )
    (repo / "b.py").write_text("one match\ntwo\n", encoding="utf-8")
    monkeypatch.setattr(
        server,
        "_repo_index",
        lambda: (tmp_path, {"repo": server.RepoConfig("repo", repo)}),
    )
    return repo


def test_context_mode_returns_real_surrounding_lines(one_repo):
    result = _search("match", repo="repo", mode="context", context_lines=1)

    assert result["total_match_count"] == 3
    assert result["truncated"] is False

    by_file = {}
    for match in result["matches"]:
        by_file.setdefault(match["file"], []).append(match)

    b_match = by_file["repo/b.py"][0]
    assert b_match["text"] == "one match"
    assert b_match["context_before"] == []
    assert [line["text"] for line in b_match["context_after"]] == ["two"]

    a_match = by_file["repo/a.py"][0]
    assert [line["text"] for line in a_match["context_before"]] == ["alpha"]
    assert [line["text"] for line in a_match["context_after"]] == ["gamma"]


def test_locations_mode_omits_line_text(one_repo):
    result = _search("match", repo="repo")
    assert all("text" not in match for match in result["matches"])
    assert all("context_before" not in match for match in result["matches"])


def test_pagination_metadata_and_file_counts_are_exact(one_repo):
    result = _search(
        "match",
        repo="repo",
        max_results=1,
        offset=1,
        group_by_file=True,
    )

    assert result["match_count"] == 1
    assert result["total_match_count"] == 3
    assert result["truncated"] is True
    assert result["next_offset"] == 2

    counts = {row["file"]: row["match_count"] for row in result["files"]}
    assert counts == {"repo/a.py": 2, "repo/b.py": 1}


def test_exact_limit_is_not_reported_as_truncated(one_repo):
    result = _search("match", repo="repo", max_results=3)
    assert result["total_match_count"] == 3
    assert result["truncated"] is False


def test_query_starting_with_dash_is_not_parsed_as_a_flag(one_repo):
    (one_repo / "dash.py").write_text("-needle\nother\n", encoding="utf-8")
    result = _search("-needle", repo="repo")
    assert result["match_count"] == 1
    assert result["matches"][0]["file"].endswith("dash.py")


def test_stats_are_reported(one_repo):
    result = _search("match", repo="repo")
    assert result["stats"]["matches"] == 3
    assert result["stats"]["files_with_matches"] >= 2
