"""Skip ``@pytest.mark.workspace`` tests when the sibling repos they read are absent.

``@pytest.mark.workspace("simpler", "PTOAS")`` names the repos a test needs;
a bare ``@pytest.mark.workspace`` never skips. A partial checkout then reports a skip with the missing repos instead of a
failure; on the full workspace (pre-commit hook, ``tools/check_fresh.sh``)
nothing is skipped.
"""

from __future__ import annotations

import pytest

from mcp_hwnative_sys.paths import load_repos_config, workspace_root


def _missing_repos(required: tuple[str, ...]) -> list[str]:
    config = load_repos_config()
    registered = config.get("repositories", {})
    root = workspace_root(config)
    return [n for n in required if not (root / str(registered.get(n, n))).is_dir()]


def pytest_runtest_setup(item: pytest.Item) -> None:
    marker = item.get_closest_marker("workspace")
    if marker is None or not marker.args:
        return
    missing = _missing_repos(tuple(marker.args))
    if missing:
        pytest.skip(f"workspace repo(s) not checked out: {', '.join(missing)}")


@pytest.fixture()
def fake_paper_workspace(tmp_path, monkeypatch):
    """A miniature paper workspace: manuscript, notes, bib, tex, and a corpus.

    Mirrors the real layout (``<repo>/paper/...`` plus a literature vault and
    an ephemeral ``pr_plans/`` directory) so the paper tools can be exercised
    without the private sibling repos. Returns the workspace root.
    """
    from mcp_hwnative_sys import paper, paper_index

    ws = tmp_path / "ws"
    paper_dir = ws / "notes-repo" / "paper"
    (paper_dir / "latex").mkdir(parents=True)
    (paper_dir / "manuscript.md").write_text(
        "# Tiny Paper: A Study\n"
        "\n"
        "## Abstract\n"
        "\n"
        "We study ring schedules on tiled accelerators \\cite{known2020}.\n"
        "\n"
        "## 1. Introduction\n"
        "\n"
        "The paper has 3 contributions. See §2 and §9 for details.\n"
        "\n"
        "### 1.1 Scope\n"
        "\n"
        "A mesh schedule moves 2 chunks per round.\n"
        "\n"
        "## 2. Design\n"
        "\n"
        "The design is clear---except where it is not, and the reader may wonder.\n"
        "The paper has 4 contributions. Table 3 shows the layout. TODO: finish.\n"
        "The QZX engine and the QZX pipeline both matter. See \\cite{ghost1999}.\n"
        "Figure \\ref{fig:missing} shows nothing.\n"
        "\n"
        "| a | b |\n"
        "|---|---|\n"
        "| 1 | 2 |\n"
        "\n"
        "```\n"
        "# not a heading --- and not an em-dash\n"
        "```\n",
        encoding="utf-8",
    )
    (paper_dir / "notes.md").write_text(
        "# Author notes\n"
        "\n"
        "## Reviewer-Hardening Backlog\n"
        "\n"
        "### RH-1: Measure the thing (§2) · effort: cheap · **[SCAFFOLDED — data pending]**\n"
        "\n"
        "Body.\n"
        "\n"
        "### RH-2: Already done · effort: cheap · **[RESOLVED]**\n"
        "\n"
        "Body.\n",
        encoding="utf-8",
    )
    (paper_dir / "references.bib").write_text(
        "% a comment banner\n"
        "@article{known2020,\n"
        "  title = {Ring Schedules for {MPICH} Clusters},\n"
        "  author = {Someone, A.},\n"
        "  year = {2020},\n"
        "  doi = {10.1000/ring}\n"
        "}\n"
        "\n"
        "@misc{unused2021,\n"
        "  title = {An Unused Reference},\n"
        "  year = {2021}\n"
        "}\n",
        encoding="utf-8",
    )
    (paper_dir / "SKILL.md").write_text("---\nname: paper-writing\ndescription: rules\n---\n", encoding="utf-8")
    (paper_dir / "latex" / "main.tex").write_text(
        "\\section{Introduction}\n\\subsection{Scope}\n\\section{Design}\n", encoding="utf-8"
    )

    vault = ws / "notes-repo" / "research" / "notes"
    vault.mkdir(parents=True)
    (vault / "ring-paper.md").write_text(
        "---\ntitle: Ring Schedules Everywhere\ntags:\n- collectives\nstatus: evergreen\n"
        "source: https://doi.org/10.1000/ring\n---\n\n# Ring Schedules Everywhere\n\nRing ring ring.\n",
        encoding="utf-8",
    )
    (vault / "old-note.md").write_text(
        "---\ntitle: Obsolete Mesh Note\ntags:\n- collectives\ndeprecated: true\n"
        "source: https://example.org/mesh\n---\n\n# Obsolete Mesh Note\n\nMesh mesh.\n",
        encoding="utf-8",
    )
    arch = ws / "notes-repo" / "architecture"
    arch.mkdir(parents=True)
    (arch / "schedules.md").write_text("# Schedules\n\nMesh and ring schedules on the device.\n", encoding="utf-8")
    ephemeral = ws / "notes-repo" / "pr_plans"
    ephemeral.mkdir(parents=True)
    (ephemeral / "plan.md").write_text("# Plan\n\nring mesh schedules everywhere.\n", encoding="utf-8")

    config = {
        "version": "1.0.0",
        "default_paper": "tiny",
        "papers": {
            "tiny": {
                "title": "Tiny Paper",
                "repo": "notes-repo",
                "root": "notes-repo/paper",
                "manuscript": "notes-repo/paper/manuscript.md",
                "author_notes": "notes-repo/paper/notes.md",
                "bib": "notes-repo/paper/references.bib",
                "rules_skill": "notes-repo/paper/SKILL.md",
                "generated_tex": "notes-repo/paper/latex/main.tex",
                "build": {"cwd": "notes-repo", "commands": {"check": "make -C paper check", "pdf": "make -C paper pdf"}},
                "corpus_roots": [
                    {"path": "notes-repo/research/notes", "kind": "literature", "weight": 1.3},
                    {"path": "notes-repo/paper", "kind": "paper", "weight": 1.2},
                    {"path": "notes-repo/architecture", "kind": "notes", "weight": 1.0},
                ],
                "corpus_exclude": ["notes-repo/pr_plans", "notes-repo/paper/latex"],
                "corpus_limits": {"max_file_bytes": 1048576, "max_files": 100, "max_total_bytes": 1048576},
                "backlog": {
                    "section": "Reviewer-Hardening Backlog",
                    "item_pattern": r"^#{3,4}\s+(?P<id>RH-\d+[a-z]?):\s*(?P<title>.*?)\s*$",
                    "status_pattern": r"\*\*\[(?P<status>[^\]]+)\]\*\*",
                    "effort_pattern": r"effort:\s*(?P<effort>[a-z]+)",
                    "open_statuses": ["SCAFFOLDED", "DEFERRED", "PARTIAL"],
                },
                "lint": {
                    "acronym_allowlist": ["DSL"],
                    "project_names": ["Tiny"],
                    "tex_structural_exceptions": ["abstract"],
                    "forward_ref_exempt_sections": ["Abstract", "1", "1.1"],
                    "tracked_quantities": ["contributions"],
                    "long_sentence_words": 45,
                    "parenthetical_words": 12,
                },
            }
        },
    }
    monkeypatch.setattr(paper, "load_papers_config", lambda: config)
    monkeypatch.setattr(paper, "workspace_root", lambda: ws)
    paper_index.clear_paper_index_cache()
    yield ws
    paper_index.clear_paper_index_cache()
