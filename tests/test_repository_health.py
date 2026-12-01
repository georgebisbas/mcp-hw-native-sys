"""Tests for the single-invocation porcelain-v2 repository health probe."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from mcp_hwnative_sys import server

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git is required")


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
    )


def test_parses_branch_upstream_counts_and_status_entries():
    output = "\n".join(
        [
            "# branch.oid abcdef",
            "# branch.head feat/x",
            "# branch.upstream origin/feat/x",
            "# branch.ab +2 -3",
            "1 M. N... 100644 100644 100644 aaa bbb src/staged.py",
            "1 .M N... 100644 100644 100644 aaa bbb src/unstaged.py",
            "1 MM N... 100644 100644 100644 aaa bbb src/both.py",
            "2 R. N... 100644 100644 100644 aaa bbb R100 src/new.py\tsrc/old.py",
            "u UU N... 100644 100644 100644 100644 aaa bbb ccc src/conflict.py",
            "? untracked.txt",
            "! ignored.txt",
        ]
    )

    parsed = server._parse_porcelain_v2_branch(output)

    assert parsed["branch"] == "feat/x"
    assert parsed["upstream"] == "origin/feat/x"
    assert parsed["ahead"] == 2
    assert parsed["behind"] == 3
    assert parsed["staged"] == 4  # M., MM, R., UU
    assert parsed["unstaged"] == 3  # .M, MM, UU
    assert parsed["untracked"] == 1


def test_detached_head_is_reported_as_head():
    parsed = server._parse_porcelain_v2_branch("# branch.head (detached)\n")
    assert parsed["branch"] == "HEAD"
    assert parsed["upstream"] is None
    assert parsed["ahead"] == parsed["behind"] == 0


def test_repository_health_row_reads_a_real_repo(tmp_path: Path):
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "config", "user.email", "test@example.com")
    _git(tmp_path, "config", "user.name", "Test")
    (tmp_path / "a.txt").write_text("one\n", encoding="utf-8")
    _git(tmp_path, "add", "a.txt")
    _git(tmp_path, "commit", "-q", "-m", "initial")
    _git(tmp_path, "checkout", "-q", "-b", "feature")

    (tmp_path / "a.txt").write_text("two\n", encoding="utf-8")
    (tmp_path / "untracked.txt").write_text("new\n", encoding="utf-8")

    row = server._repository_health_row(
        server.RepoConfig("repo", tmp_path), tmp_path
    )

    assert row["branch"] == "feature"
    assert row["staged"] == 0
    assert row["unstaged"] == 1
    assert row["untracked"] == 1
    assert row["clean"] is False
    assert row["upstream"] is None
    assert "initial" in row["last_commit"]
