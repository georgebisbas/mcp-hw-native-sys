"""Tests for citation search and auditing (cite_lookup)."""

from __future__ import annotations

import pytest

from mcp_hwnative_sys import paper, paper_index


def test_bib_parser_handles_comments_and_nested_braces():
    entries, duplicates = paper_index.parse_bib(
        "% banner\n@article{a2020,\n  title = {The {MPICH} Design},\n  year = {2020}\n}\n"
    )
    assert duplicates == []
    assert entries[0]["key"] == "a2020"
    assert entries[0]["title"] == "The MPICH Design"


def test_bib_parser_reports_duplicate_keys():
    _, duplicates = paper_index.parse_bib("@misc{x,title={A}}\n@misc{x,title={B}}\n")
    assert duplicates == ["x"]


def test_cited_keys_track_every_call_site():
    cited = paper_index.cited_keys("a \\cite{one,two}\nb \\citep{one}\n")
    assert cited["one"] == [1, 2]
    assert cited["two"] == [1]


def test_note_matches_bib_by_doi_then_arxiv_then_title():
    entries = [
        {"key": "doi_hit", "title": "Irrelevant", "doi": "10.1000/ring"},
        {"key": "arxiv_hit", "title": "Also Irrelevant", "eprint": "1806.08299"},
        {"key": "title_hit", "title": "Ring Schedules For Clusters"},
    ]
    assert paper_index.match_note_to_bib("x", "https://doi.org/10.1000/ring", entries)["bibkey"] == "doi_hit"
    assert paper_index.match_note_to_bib("x", "https://arxiv.org/abs/1806.08299", entries)["bibkey"] == "arxiv_hit"
    assert paper_index.match_note_to_bib("Ring Schedules for Clusters", "", entries)["bibkey"] == "title_hit"
    assert paper_index.match_note_to_bib("Something Else Entirely Here", "", entries) is None


def test_search_mode_reports_cited_state_and_a_ready_cite(fake_paper_workspace):
    out = paper.cite_lookup_impl(query="ring")
    known = next(m for m in out["bib_matches"] if m["bibkey"] == "known2020")
    assert known["cited"] is True
    assert known["cite_as"] == "\\cite{known2020}"


def test_missing_bibkey_is_surfaced(fake_paper_workspace):
    assert paper.cite_lookup_impl(query="ring")["cited_keys_missing_from_bib"] == ["ghost1999"]


def test_audit_lists_uncited_entries(fake_paper_workspace):
    out = paper.cite_lookup_impl(mode="audit")
    assert out["totals"]["bib_entries"] == 2
    assert [entry["bibkey"] for entry in out["uncited_bibkeys"]] == ["unused2021"]


def test_audit_lists_literature_with_no_matching_bib_entry(fake_paper_workspace):
    out = paper.cite_lookup_impl(mode="audit")
    unmatched = [item["path"] for item in out["uncited_literature"]]
    assert any(path.endswith("old-note.md") for path in unmatched)
    assert not any(path.endswith("ring-paper.md") for path in unmatched)
    stub = next(item for item in out["uncited_literature"] if item["path"].endswith("old-note.md"))
    assert stub["bibtex_stub"].startswith("@misc{")


def test_mode_is_validated(fake_paper_workspace):
    with pytest.raises(ValueError, match="mode"):
        paper.cite_lookup_impl(mode="guess")


def test_section_scope_flags_named_systems_without_a_citation(fake_paper_workspace):
    out = paper.cite_lookup_impl(query="engine", section="2. Design")
    assert "QZX" in out["section_scoped"]["named_systems_without_cite"]


@pytest.mark.workspace("pypto-3.0-notes")
def test_real_bibliography_audit():
    out = paper.cite_lookup_impl(mode="audit", paper="pypto", max_results=5)
    assert out["totals"]["bib_entries"] > 50
    assert out["totals"]["uncited"] > 0
    assert out["cited_keys_missing_from_bib"] == []


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
