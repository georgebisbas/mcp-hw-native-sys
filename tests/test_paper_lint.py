"""Tests for the mechanical writing-rule checks (paper_lint).

Also pins the read-only guarantee: the paper modules must never be able to
run the paper build, so they must not import a subprocess facility at all.
"""

from __future__ import annotations

import ast
import os
from pathlib import Path

import pytest

from mcp_hwnative_sys import paper

_MODULES = ("mcp_hwnative_sys/paper.py", "mcp_hwnative_sys/paper_index.py")
_FORBIDDEN = {"subprocess", "os.system", "popen", "run_command", "git_command", "offload"}


def _checks(out, name):
    return [f for f in out["findings"] if f["check"] == name]


def test_paper_modules_never_import_a_subprocess_facility():
    root = Path(__file__).resolve().parents[1]
    offenders = []
    for relative in _MODULES:
        tree = ast.parse((root / relative).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""] + [alias.name for alias in node.names]
            else:
                continue
            for name in names:
                if name.split(".")[-1] in ("subprocess", "popen") or name in ("run_command", "git_command"):
                    offenders.append(f"{relative}: {name}")
    assert offenders == [], f"paper modules must stay read-only: {offenders}"


def test_em_dash_is_flagged_but_table_rules_and_fences_are_not(fake_paper_workspace):
    out = paper.paper_lint_impl()
    hits = _checks(out, "em_dash")
    assert len(hits) == 1
    assert "clear---except" in hits[0]["excerpt"]


def test_banned_phrase_is_flagged(fake_paper_workspace):
    assert any("the reader" in f["excerpt"] for f in _checks(paper.paper_lint_impl(), "banned_phrase"))


def test_literal_float_number_is_flagged(fake_paper_workspace):
    assert _checks(paper.paper_lint_impl(), "literal_float_number")


def test_placeholder_is_flagged(fake_paper_workspace):
    assert _checks(paper.paper_lint_impl(), "placeholder")


def test_broken_ref_and_missing_bibkey_are_flagged(fake_paper_workspace):
    out = paper.paper_lint_impl()
    assert _checks(out, "broken_ref")
    assert any("ghost1999" in f["excerpt"] for f in _checks(out, "missing_bibkey"))


def test_broken_section_ref_is_flagged(fake_paper_workspace):
    assert any("§9" in f["excerpt"] for f in _checks(paper.paper_lint_impl(), "broken_section_ref"))


def test_forward_section_ref_respects_the_exemption_list(fake_paper_workspace):
    # §1 is exempt, so its reference to §2 must not be reported.
    assert _checks(paper.paper_lint_impl(), "forward_section_ref") == []


def test_a_parent_referencing_its_own_subsection_is_not_a_forward_ref():
    assert paper._is_forward("6", "6.1") is False
    assert paper._is_forward("3.1", "4.2") is True


def test_undefined_acronym_respects_the_allowlist(fake_paper_workspace):
    hits = _checks(paper.paper_lint_impl(), "undefined_acronym")
    assert [h["excerpt"] for h in hits] == ["QZX"]


def test_number_conflict_only_fires_for_tracked_quantities(fake_paper_workspace):
    hits = _checks(paper.paper_lint_impl(), "number_conflict")
    assert len(hits) == 1
    assert hits[0]["excerpt"].startswith("contributions")
    assert hits[0]["severity"] == "advisory"


def test_checks_can_be_selected(fake_paper_workspace):
    out = paper.paper_lint_impl(checks="em_dash")
    assert {f["check"] for f in out["findings"]} == {"em_dash"}


def test_findings_are_capped_and_marked_truncated(fake_paper_workspace):
    out = paper.paper_lint_impl(max_findings=1)
    assert len(out["findings"]) == 1
    assert out["truncated"] is True
    assert out["counts"]["total"] > 1


def test_section_scope_keeps_whole_document_line_numbers(fake_paper_workspace):
    whole = paper.paper_lint_impl()
    scoped = paper.paper_lint_impl(section="2. Design")
    em_dash_whole = _checks(whole, "em_dash")[0]["line"]
    em_dash_scoped = _checks(scoped, "em_dash")[0]["line"]
    assert em_dash_scoped == em_dash_whole


def test_unknown_section_raises(fake_paper_workspace):
    with pytest.raises(ValueError, match="section"):
        paper.paper_lint_impl(section="99. Nope")


def test_tex_drift_reports_staleness_and_missing_headings(fake_paper_workspace):
    drift = paper.paper_lint_impl()["tex_drift"]
    assert drift["available"] is True
    assert drift["stale_by_mtime"] is False
    tex = fake_paper_workspace / "notes-repo" / "paper" / "latex" / "main.tex"
    tex.write_text("\\section{Introduction}\n", encoding="utf-8")
    manuscript = fake_paper_workspace / "notes-repo" / "paper" / "manuscript.md"
    os.utime(tex, (1_000_000, 1_000_000))
    os.utime(manuscript, (2_000_000, 2_000_000))
    drift = paper.paper_lint_impl()["tex_drift"]
    assert drift["stale_by_mtime"] is True
    assert "design" in drift["headings_missing_in_tex"]


def test_build_commands_are_reported_not_executed(fake_paper_workspace, monkeypatch):
    import subprocess

    def explode(*args, **kwargs):  # pragma: no cover - must never be reached
        raise AssertionError("paper_lint must not run a subprocess")

    monkeypatch.setattr(subprocess, "run", explode)
    monkeypatch.setattr(subprocess, "Popen", explode)
    out = paper.paper_lint_impl()
    purposes = {c["purpose"]: c for c in out["suggested_commands"]}
    assert purposes["pdf"]["write_capable"] is True
    assert "run_command(" in purposes["check"]["run_with"]


def test_agent_review_checklist_names_the_judgment_rules(fake_paper_workspace):
    rules = {item["rule"] for item in paper.paper_lint_impl()["agent_review_checklist"]}
    assert {"R0", "R3", "R4", "R6"} <= rules


@pytest.mark.workspace("pypto-3.0-notes")
def test_real_manuscript_has_no_mechanical_errors():
    out = paper.paper_lint_impl("pypto", max_findings=300)
    errors = [f for f in out["findings"] if f["severity"] == "error"]
    assert errors == [], errors
    assert out["tex_drift"]["headings_missing_in_tex"] == []


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
