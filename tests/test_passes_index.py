"""Tests for pass-index building (mcp_hwnative_sys.passes_index)."""

from __future__ import annotations

from pathlib import Path

import pytest

from mcp_hwnative_sys import passes_index


def test_build_warns_when_pass_manager_missing(monkeypatch, tmp_path: Path):
    # workspace without pypto/python/pypto/ir/pass_manager.py -> warning, no passes.
    monkeypatch.setattr(passes_index, "workspace_root", lambda: tmp_path)
    result = passes_index.build_passes_index()
    assert result["passes"] == []
    assert "warning" in result and "not found" in result["warning"]


def test_build_warns_when_regex_matches_nothing(monkeypatch, tmp_path: Path):
    pm = tmp_path / "pypto" / "python" / "pypto" / "ir" / "pass_manager.py"
    pm.parent.mkdir(parents=True)
    pm.write_text("# refactored file with no PassSpec tuples\n")
    monkeypatch.setattr(passes_index, "workspace_root", lambda: tmp_path)
    result = passes_index.build_passes_index()
    assert result["passes"] == []
    assert "warning" in result and "0 passes" in result["warning"]


def test_stale_index_is_rebuilt_from_pass_manager(monkeypatch, tmp_path: Path):
    import json
    import os

    pm = tmp_path / "pypto" / "python" / "pypto" / "ir" / "pass_manager.py"
    pm.parent.mkdir(parents=True)
    pm.write_text("passes.foo_pass()\n", encoding="utf-8")
    index_path = tmp_path / "config" / "passes_index.json"
    index_path.parent.mkdir()
    index_path.write_text('{"passes": []}', encoding="utf-8")

    older = pm.stat().st_mtime - 86_400
    os.utime(index_path, (older, older))

    monkeypatch.setattr(passes_index, "workspace_root", lambda: tmp_path)
    monkeypatch.setattr(passes_index, "passes_index_path", lambda: index_path)

    result = passes_index.load_passes_index()
    assert [entry["name"] for entry in result["passes"]] == ["foo_pass"]
    assert passes_index.passes_index_is_stale() is False
    assert json.loads(index_path.read_text(encoding="utf-8"))["passes"]


def test_content_hash_detects_change_despite_newer_index_mtime(monkeypatch, tmp_path: Path):
    import os

    pm = tmp_path / "pypto" / "python" / "pypto" / "ir" / "pass_manager.py"
    pm.parent.mkdir(parents=True)
    pm.write_text("passes.foo_pass()\n", encoding="utf-8")
    index_path = tmp_path / "config" / "passes_index.json"
    index_path.parent.mkdir()

    monkeypatch.setattr(passes_index, "workspace_root", lambda: tmp_path)
    monkeypatch.setattr(passes_index, "passes_index_path", lambda: index_path)

    first = passes_index.load_passes_index()
    assert [entry["name"] for entry in first["passes"]] == ["foo_pass"]

    pm.write_text("passes.bar_pass()\n", encoding="utf-8")
    index_mtime = index_path.stat().st_mtime
    os.utime(pm, (index_mtime - 86_400, index_mtime - 86_400))
    os.utime(index_path, (index_mtime, index_mtime))

    result = passes_index.load_passes_index()
    assert [entry["name"] for entry in result["passes"]] == ["bar_pass"]


def test_corrupt_index_is_rebuilt(monkeypatch, tmp_path: Path):
    pm = tmp_path / "pypto" / "python" / "pypto" / "ir" / "pass_manager.py"
    pm.parent.mkdir(parents=True)
    pm.write_text("passes.foo_pass()\n", encoding="utf-8")
    index_path = tmp_path / "config" / "passes_index.json"
    index_path.parent.mkdir()
    index_path.write_text("{not json", encoding="utf-8")

    monkeypatch.setattr(passes_index, "workspace_root", lambda: tmp_path)
    monkeypatch.setattr(passes_index, "passes_index_path", lambda: index_path)

    result = passes_index.load_passes_index()
    assert [entry["name"] for entry in result["passes"]] == ["foo_pass"]


@pytest.mark.workspace
def test_healthy_index_has_no_warning():
    # The real workspace pass_manager.py yields passes and no warning.
    result = passes_index.build_passes_index()
    assert result["passes"], "expected passes from the real pass_manager.py"
    assert "warning" not in result


@pytest.mark.workspace
def test_pass_count_key_is_pypto_scoped():
    # pass_manager.py is the only pipeline ever scraped (no PTOAS/pto-isa/simpler
    # equivalent exists), so the count must be labeled as pypto-specific rather
    # than implying it's a generic cross-repo figure.
    result = passes_index.build_passes_index()
    assert "pypto_pass_count" in result
    assert result["pypto_pass_count"] == len(result["passes"])
    assert "pass_count" not in result


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
