#!/usr/bin/env python3
"""Verify knowledge config paths and tier policy."""

from __future__ import annotations

import json
import sys
from datetime import date, datetime
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent
CONFIG_DIR = PROJECT_ROOT / "config"

sys.path.insert(0, str(PROJECT_ROOT))

from mcp_hwnative_sys.knowledge import (  # noqa: E402
    EPHEMERAL_PREFIXES,
    _parse_notes_freshness,
    load_abstractions,
    load_knowledge_config,
    resolve_doc_tier,
)
from mcp_hwnative_sys.paths import resolve_doc_path, workspace_root  # noqa: E402


def _check_path(root: Path, path: str, errors: list[str], warnings: list[str]) -> None:
    if path.replace("\\", "/").startswith("content/"):
        if not resolve_doc_path(path).exists():
            errors.append(f"Missing path: {path}")
        return
    if not (root / path).exists():
        errors.append(f"Missing path: {path}")


def main() -> int:
    root = workspace_root()
    config = load_knowledge_config()
    abstractions = load_abstractions()
    errors: list[str] = []
    warnings: list[str] = []
    freshness = _parse_notes_freshness()
    today = date.today()

    for task_type, route in config.get("routes", {}).items():
        for path in route.get("read_first_canonical", []):
            tier = resolve_doc_tier(path)
            if tier == "ephemeral":
                errors.append(f"Ephemeral doc in read_first_canonical for {task_type}: {path}")
            _check_path(root, path, errors, warnings)

        for path in route.get("read_first_enriched", []):
            _check_path(root, path, errors, warnings)
            verified = freshness.get(path)
            if verified:
                age = (today - datetime.strptime(verified, "%Y-%m-%d").date()).days
                if age > 30:
                    warnings.append(f"Stale enriched doc ({age}d): {path}")

    for uri, resource in config.get("resources", {}).items():
        paths = resource.get("paths", [])
        single = resource.get("path")
        if single:
            paths = [*paths, single]
        for path in paths:
            if path:
                _check_path(root, path, errors, warnings)

    for path in config.get("notes_topics", {}).values():
        _check_path(root, path, errors, warnings)

    for name, card in abstractions.items():
        for path in card.get("paths", []):
            if path:
                _check_path(root, path, errors, warnings)
        for path in card.get("docs_canonical", []):
            _check_path(root, path, errors, warnings)
        for path in card.get("docs_enriched", []):
            _check_path(root, path, errors, warnings)

    for name in ("which_platform.md", "alignment_rules.md", "hccl_container_checklist.md"):
        content_path = f"content/ascend/{name}"
        if not resolve_doc_path(content_path).exists():
            errors.append(f"Missing MCP content: {content_path}")

    ascend_routes = [k for k in config.get("routes", {}) if k.startswith(("ascend_", "npu_"))]
    if len(ascend_routes) < 4:
        warnings.append(f"Expected >=4 ascend/npu routes, found {len(ascend_routes)}")

    for prefix in EPHEMERAL_PREFIXES:
        for route in config.get("routes", {}).values():
            for path in route.get("read_first_canonical", []) + route.get("read_first_enriched", []):
                if path.startswith(prefix):
                    errors.append(f"Ephemeral path referenced in route: {path}")

    # Skills inventory: every configured dir/file must exist on disk.
    skills_cfg_path = CONFIG_DIR / "skills.json"
    if skills_cfg_path.exists():
        skills_cfg = json.loads(skills_cfg_path.read_text(encoding="utf-8"))
        for repo_key, entry in (skills_cfg.get("repos", {}) or {}).items():
            for rel in entry.get("files", []):
                if not (root / rel).exists():
                    errors.append(f"Missing skill file [{repo_key}]: {rel}")
            directory = entry.get("dir")
            if directory and not (root / directory).is_dir():
                errors.append(f"Missing skill dir [{repo_key}]: {directory}")
    else:
        errors.append("Missing skills config: config/skills.json")

    # Papers registry: every configured paper artifact must exist on disk.
    papers_cfg_path = CONFIG_DIR / "papers.json"
    if papers_cfg_path.exists():
        papers_cfg = json.loads(papers_cfg_path.read_text(encoding="utf-8"))
        default_paper = papers_cfg.get("default_paper", "")
        papers = papers_cfg.get("papers", {}) or {}
        if default_paper and default_paper not in papers:
            errors.append(f"papers.json default_paper is not registered: {default_paper}")
        for paper_id, entry in papers.items():
            for key in ("manuscript", "bib", "author_notes", "rules_skill", "generated_tex", "generator", "claim_ledger"):
                rel = entry.get(key)
                if rel and not (root / rel).exists():
                    errors.append(f"Missing paper {key} [{paper_id}]: {rel}")
            for rel in entry.get("generator_inputs", []):
                if rel and not (root / rel).exists():
                    errors.append(f"Missing paper generator input [{paper_id}]: {rel}")
            for item in entry.get("corpus_roots", []):
                rel = item.get("path", "")
                if rel and not (root / rel).is_dir():
                    warnings.append(f"Paper corpus root not a directory [{paper_id}]: {rel}")
    else:
        errors.append("Missing papers config: config/papers.json")

    print(f"Workspace: {root}")
    print(f"Papers: {len(json.loads(papers_cfg_path.read_text(encoding='utf-8')).get('papers', {})) if papers_cfg_path.exists() else 0}")
    print(f"Routes: {len(config.get('routes', {}))}")
    print(f"Abstractions: {len(abstractions)}")
    print(f"Errors: {len(errors)}")
    print(f"Warnings: {len(warnings)}")

    for item in errors[:30]:
        print(f"  ERROR: {item}")
    for item in warnings[:20]:
        print(f"  WARN: {item}")

    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
