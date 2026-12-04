"""Tests for the paper registry and outline (mcp_hwnative_sys.paper)."""

from __future__ import annotations

import os

import pytest

from mcp_hwnative_sys import paper


def test_unknown_paper_lists_available_ids(fake_paper_workspace):
    with pytest.raises(ValueError, match="Unknown paper 'nope'.*tiny"):
        paper.paper_outline_impl("nope")


def test_default_paper_is_used_when_none_given(fake_paper_workspace):
    out = paper.paper_outline_impl()
    assert out["paper"] == "tiny"
    assert out["papers"][0]["is_default"] is True


def test_outline_tree_starts_at_h2_and_rolls_up_words(fake_paper_workspace):
    out = paper.paper_outline_impl()
    ids = [section["id"] for section in out["sections"]]
    assert ids == ["", "1", "2"]  # Abstract carries no number
    introduction = out["sections"][1]
    assert [child["id"] for child in introduction["children"]] == ["1.1"]
    assert introduction["subtree_words"] > introduction["words"]
    assert out["totals"]["sections"] == 3


def test_outline_excludes_code_fences_and_table_rows_from_word_counts(fake_paper_workspace):
    design = next(s for s in paper.paper_outline_impl()["sections"] if s["id"] == "2")
    assert "not a heading" not in str(design)
    # The fenced comment and the two-column table must not inflate the count.
    assert design["words"] < 60


def test_outline_reports_placeholders_and_citations(fake_paper_workspace):
    design = next(s for s in paper.paper_outline_impl()["sections"] if s["id"] == "2")
    assert design["placeholders"] == ["TODO"]
    assert design["cite_keys"] == ["ghost1999"]
    assert paper.paper_outline_impl()["totals"]["bib_entries"] == 2


def test_outline_section_filter_returns_one_subtree(fake_paper_workspace):
    out = paper.paper_outline_impl(section="1")
    assert [s["id"] for s in out["sections"]] == ["1"]
    assert [c["id"] for c in out["sections"][0]["children"]] == ["1.1"]


def test_backlog_separates_open_from_resolved(fake_paper_workspace):
    backlog = paper.paper_outline_impl()["backlog"]
    assert backlog["open_count"] == 1
    assert backlog["resolved_count"] == 1
    item = backlog["open"][0]
    assert item["id"] == "RH-1"
    assert item["status"] == "SCAFFOLDED"
    assert item["status_note"] == "data pending"
    assert item["effort"] == "cheap"
    assert item["sections"] == ["2"]
    assert item["read_doc"]["section"].startswith("RH-1:")


def test_backlog_can_be_skipped(fake_paper_workspace):
    assert "backlog" not in paper.paper_outline_impl(include_backlog=False)


def test_tex_staleness_is_detected_by_mtime(fake_paper_workspace):
    manuscript = fake_paper_workspace / "notes-repo" / "paper" / "manuscript.md"
    tex = fake_paper_workspace / "notes-repo" / "paper" / "latex" / "main.tex"
    # Explicit mtimes: a same-second write is not a reliable ordering signal.
    os.utime(manuscript, (1_000_000, 1_000_000))
    os.utime(tex, (2_000_000, 2_000_000))
    assert paper.paper_outline_impl()["build"]["tex_stale_by_mtime"] is False
    os.utime(manuscript, (3_000_000, 3_000_000))
    assert paper.paper_outline_impl()["build"]["tex_stale_by_mtime"] is True


def test_section_completions_offer_numbers_and_titles(fake_paper_workspace):
    values = paper.paper_section_completions()
    assert "1.1" in values
    assert "2. Design" in values


def test_section_completions_never_raise_on_a_bad_paper(fake_paper_workspace):
    assert paper.paper_section_completions("nope") == []


@pytest.mark.workspace("pypto-3.0-notes")
def test_real_pypto_paper_outline():
    out = paper.paper_outline_impl("pypto")
    assert out["totals"]["sections"] >= 8
    assert out["totals"]["bib_entries"] > 50
    assert out["backlog"]["open_count"] >= 1
    assert all(item["id"].startswith("RH-") for item in out["backlog"]["open"])


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
