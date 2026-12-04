"""Tests for the corpus index and ranked retrieval (paper_context)."""

from __future__ import annotations

import pytest

from mcp_hwnative_sys import paper, paper_index


def test_frontmatter_scalars_and_lists():
    front = paper_index.parse_frontmatter(
        "---\ntitle: A Note\ntags:\n- one\n- two\ndeprecated: true\n---\n\nbody\n"
    )
    assert front["title"] == "A Note"
    assert front["tags"] == ["one", "two"]
    assert front["deprecated"] == "true"


def test_token_counts_are_word_level_not_substring():
    counts = paper_index._count_tokens("ring during stringing ring")
    assert counts["ring"] == 2


def test_context_requires_a_query_or_a_section(fake_paper_workspace):
    with pytest.raises(ValueError, match="query"):
        paper.paper_context_impl()


def test_context_rejects_an_unknown_scope(fake_paper_workspace):
    with pytest.raises(ValueError, match="scope"):
        paper.paper_context_impl(query="ring", scope="everything")


def test_title_match_outranks_body_match(fake_paper_workspace):
    results = paper.paper_context_impl(query="ring", scope="literature")["results"]
    assert results[0]["title"] == "Ring Schedules Everywhere"


def test_deprecated_notes_are_penalised_and_flagged(fake_paper_workspace):
    results = paper.paper_context_impl(query="mesh", scope="literature")["results"]
    obsolete = next(r for r in results if r["path"].endswith("old-note.md"))
    assert obsolete["deprecated"] is True
    assert any("deprecated" in reason for reason in obsolete["why"])


def test_excluded_directories_never_enter_the_index(fake_paper_workspace):
    paths = [r["path"] for r in paper.paper_context_impl(query="ring", max_results=25)["results"]]
    assert not any("pr_plans" in path for path in paths)


def test_scope_filters_by_corpus_kind(fake_paper_workspace):
    results = paper.paper_context_impl(query="ring mesh", scope="notes")["results"]
    assert {r["kind"] for r in results} == {"notes"}


def test_tag_filter_restricts_results(fake_paper_workspace):
    hit = paper.paper_context_impl(query="ring", tags="collectives")["results"]
    assert hit and all("collectives" in r["tags"] for r in hit)
    assert paper.paper_context_impl(query="ring", tags="nosuchtag")["results"] == []


def test_section_seeding_expands_the_query(fake_paper_workspace):
    out = paper.paper_context_impl(section="1.1 Scope")
    assert out["expanded_terms"]
    assert "mesh" in out["expanded_terms"] or "schedule" in out["expanded_terms"]


def test_literature_hits_carry_a_citation_candidate(fake_paper_workspace):
    results = paper.paper_context_impl(query="ring", scope="literature")["results"]
    candidate = results[0]["cite_candidate"]
    assert candidate["bibkey"] == "known2020"
    assert candidate["how"] == "doi"


def test_results_are_bounded_by_max_results_and_snippet_chars(fake_paper_workspace):
    out = paper.paper_context_impl(query="ring mesh schedules", max_results=2, snippet_chars=120)
    assert len(out["results"]) == 2
    assert all(len(r["snippet"]) <= 160 for r in out["results"])


def test_index_is_cached_between_calls(fake_paper_workspace, monkeypatch):
    calls = {"n": 0}
    original = paper_index._load_doc

    def counting(*args, **kwargs):
        calls["n"] += 1
        return original(*args, **kwargs)

    monkeypatch.setattr(paper_index, "_load_doc", counting)
    paper.paper_context_impl(query="ring")
    first = calls["n"]
    assert first > 0
    paper.paper_context_impl(query="mesh")
    assert calls["n"] == first


def test_only_changed_files_are_reread(fake_paper_workspace, monkeypatch):
    monkeypatch.setattr(paper_index, "_PAPER_INDEX_TTL_SECONDS", 0.0)
    paper.paper_context_impl(query="ring")
    calls = {"n": 0}
    original = paper_index._load_doc

    def counting(*args, **kwargs):
        calls["n"] += 1
        return original(*args, **kwargs)

    monkeypatch.setattr(paper_index, "_load_doc", counting)
    changed = fake_paper_workspace / "notes-repo" / "architecture" / "schedules.md"
    changed.write_text("# Schedules\n\nRewritten mesh content.\n", encoding="utf-8")
    paper.paper_context_impl(query="mesh")
    assert calls["n"] == 1


def test_oversized_files_are_skipped_and_reported(fake_paper_workspace, monkeypatch):
    big = fake_paper_workspace / "notes-repo" / "architecture" / "huge.md"
    big.write_text("# Huge\n\n" + ("ring " * 20000), encoding="utf-8")
    config = paper.load_papers_config()["papers"]["tiny"]
    monkeypatch.setitem(config["corpus_limits"], "max_file_bytes", 1000)
    paper_index.clear_paper_index_cache()
    out = paper.paper_context_impl(query="ring")
    assert any(entry["path"].endswith("huge.md") for entry in out["index"]["skipped"])


def test_scores_break_ties_on_path(fake_paper_workspace):
    results = paper.paper_context_impl(query="schedules", max_results=25)["results"]
    scores = [(-r["score"], r["path"]) for r in results]
    assert scores == sorted(scores)


@pytest.mark.workspace("pypto-3.0-notes")
def test_real_corpus_retrieval_is_ranked_and_bounded():
    out = paper.paper_context_impl(query="ring allreduce schedule", paper="pypto", max_results=5)
    assert out["index"]["documents"] > 50
    assert out["results"]
    assert len(out["results"]) <= 5


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
