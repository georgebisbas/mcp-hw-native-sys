"""Locate generated-code artifacts across the workspace.

Each repo keeps its compiled/codegen output under a small set of roots
(``build_output/``, ``outputs/``, and for pypto also ``build/``). This module
walks those roots and classifies what it finds — pass dumps, ``.pto`` MLIR,
kernel/orchestration C++, dfx outputs — so an agent debugging a lowering or
codegen bug can jump straight to the artifact for the stage it suspects.

Read-only with respect to the sibling repos: never writes, never shells out.
"""

from __future__ import annotations

import heapq
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from mcp_hwnative_sys.paths import load_repos_config, workspace_root

# Classified artifact kinds (values accepted by the ``kind`` filter).
KINDS = (
    "passes_dump",      # dir: IR snapshot after each pass (NN_after_<Pass>.py)
    "ptoas_passes",     # dir: full-module IR after each ptoas pass
    "pto_mlir",         # file: raw .pto MLIR text
    "kernel_aic_cpp",   # file: cube kernel C++ wrapper (ptoas output)
    "kernel_aiv_cpp",   # file: vector kernel C++ wrapper (ptoas output)
    "orchestration_cpp",  # file: generated AICPU orchestration C++
    "runtime_so",       # file: compiled orchestration/runtime .so
    "kernel_bin",       # file: device kernel binary
    "kernel_config",    # file: kernel_config.py registry
    "dfx_outputs",      # dir: runtime DFX artifacts (swimlanes, args dumps)
    "report",           # dir: compile/memory/scheduling reports
    "args_dump",        # file: --dump-args runtime capture
)

_DIR_KINDS = {
    "passes_dump": "passes_dump",
    "ptoas_passes": "ptoas_passes",
    "dfx_outputs": "dfx_outputs",
    "report": "report",
}

# Subtree names never worth descending into when hunting codegen artifacts.
_SKIP_DIRS = {
    ".git", ".venv", "__pycache__", ".pytest_cache", "_skbuild", ".mypy_cache",
    "node_modules", "CMakeFiles", "_deps", "cmake-build-debug", "dist", "build",
}

# Candidate artifact roots per repo, relative to the repo root. Repos not
# listed get the generic pair; only roots that actually exist are scanned.
_ROOT_CANDIDATES: dict[str, tuple[str, ...]] = {
    "pypto": ("build_output", "build"),
    "pypto-lib": ("build_output",),
    "simpler": ("outputs",),
    "pypto-profiling": ("results",),
    "PTOAS": ("build_output", "build"),
    "pto-isa": ("build_output",),
}
_GENERIC_ROOTS = ("build_output", "outputs")


def _repo_roots() -> list[tuple[str, Path]]:
    """Return (repo_name, existing artifact root) pairs across the workspace."""
    config = load_repos_config()
    repos = config.get("repositories", {})
    ws = workspace_root()
    scanned: list[tuple[str, Path]] = []
    for name, rel in sorted(repos.items()):
        base = ws / rel
        if not base.is_dir():
            continue
        candidates = _ROOT_CANDIDATES.get(name, _GENERIC_ROOTS) or _GENERIC_ROOTS
        for root_name in candidates:
            candidate = base / root_name
            if candidate.is_dir():
                scanned.append((name, candidate))
    return scanned


def _classify_file(rel_parts: list[str]) -> str | None:
    basename = rel_parts[-1]
    parent = "/".join(rel_parts[:-1])
    if basename.endswith(".pto"):
        return "pto_mlir"
    if basename.endswith(".cpp"):
        if "kernels/aic" in parent:
            return "kernel_aic_cpp"
        if "kernels/aiv" in parent:
            return "kernel_aiv_cpp"
        if "orchestration" in parent:
            return "orchestration_cpp"
        return None
    if basename == "kernel_config.py":
        return "kernel_config"
    if basename.endswith(".so"):
        return "runtime_so"
    if basename.endswith(".bin"):
        return "kernel_bin"
    if basename.startswith("args_") and "dfx_outputs" in parent:
        return "args_dump"
    return None


def _artifact_mtime(path: str) -> float:
    try:
        return os.path.getmtime(path)
    except OSError:
        return 0.0


def _modified_iso(mtime: float) -> str:
    """ISO-8601 UTC mtime of an artifact path (for picking the newest run)."""
    if not mtime:
        return ""
    return datetime.fromtimestamp(mtime, tz=timezone.utc).isoformat()


def _record(
    newest: list[tuple[float, int, dict[str, Any]]],
    latest_by_kind: dict[str, tuple[float, dict[str, Any]]],
    seen: set[tuple[str, str, str]],
    name: str,
    kind_name: str,
    rel: str,
    abs_path: str,
    kind_filter: str,
    hint: str,
    max_results: int,
    counter: list[int],
) -> bool:
    """Record one matching artifact; keeps only the newest ``max_results``."""
    key = (name, kind_name, rel)
    if key in seen:
        return False
    seen.add(key)
    if kind_filter and kind_name != kind_filter:
        return False
    if hint and hint not in rel.lower():
        return False

    mtime = _artifact_mtime(abs_path)
    record = {
        "repo": name,
        "kind": kind_name,
        "path": rel,
        "modified": _modified_iso(mtime),
    }
    counter[0] += 1
    heapq.heappush(newest, (mtime, counter[0], record))
    if len(newest) > max_results:
        heapq.heappop(newest)

    previous = latest_by_kind.get(kind_name)
    if previous is None or mtime >= previous[0]:
        latest_by_kind[kind_name] = (mtime, record)
    return True


def find_generated_artifacts_impl(
    repo: str = "",
    kind: str = "",
    program_hint: str = "",
    max_results: int = 300,
) -> dict[str, Any]:
    if kind and kind not in KINDS:
        raise ValueError(f"Unknown kind '{kind}'. Valid kinds: {', '.join(KINDS)}")

    all_roots = _repo_roots()
    roots = all_roots
    if repo:
        roots = [(name, root) for name, root in all_roots if name == repo]
        if not roots:
            known = sorted({name for name, _ in all_roots})
            raise ValueError(f"No artifact roots found for repo '{repo}'. Repos with roots: {', '.join(known) or 'none'}")

    hint = program_hint.strip().lower()
    # A heap of the newest max_results records (newest first); scanning does
    # not stop at the cap so a late/new run deeper in the tree is not missed.
    newest: list[tuple[float, int, dict[str, Any]]] = []
    latest_by_kind: dict[str, tuple[float, dict[str, Any]]] = {}
    seen: set[tuple[str, str, str]] = set()
    counter = [0]
    roots_scanned: list[str] = []
    total_matched = 0
    truncated = False
    max_nodes = 150_000

    for name, root in roots:
        roots_scanned.append(str(root))
        visited = 0
        for dirpath, dirnames, filenames in os.walk(root, topdown=True):
            visited += 1
            if visited > max_nodes:
                truncated = True
                break
            dirnames[:] = [
                d for d in dirnames if d not in _SKIP_DIRS and not d.startswith(".")
            ]
            # Directory artifacts first (dirs named after a known kind).
            for dirname in list(dirnames):
                kind_name = _DIR_KINDS.get(dirname)
                if not kind_name:
                    continue
                abs_path = os.path.join(dirpath, dirname)
                rel = os.path.relpath(abs_path, workspace_root())
                if _record(
                    newest, latest_by_kind, seen, name, kind_name, rel, abs_path,
                    kind, hint, max_results, counter,
                ):
                    total_matched += 1
            for filename in filenames:
                abs_path = os.path.join(dirpath, filename)
                rel_parts = os.path.relpath(abs_path, workspace_root()).split(os.sep)
                kind_name = _classify_file(rel_parts)
                if not kind_name:
                    continue
                rel = "/".join(rel_parts)
                if _record(
                    newest, latest_by_kind, seen, name, kind_name, rel, abs_path,
                    kind, hint, max_results, counter,
                ):
                    total_matched += 1

    results = [
        record
        for _, _, record in sorted(newest, key=lambda item: (item[0], item[1]), reverse=True)
    ]
    latest = {
        kind_name: record
        for kind_name, (_, record) in sorted(latest_by_kind.items())
    }
    return {
        "count": len(results),
        "total_matched": total_matched,
        "results": results,
        "latest_by_kind": latest,
        "sorted_by": "modified_desc",
        "roots_scanned": roots_scanned,
        "truncated": truncated or total_matched > len(results),
        "note": (
            "Artifacts are read live from build_output/outputs/build roots and "
            "returned newest-first; latest_by_kind points at the newest artifact "
            "of each kind. For branch diffs or pass-dump-to-HTML conversion see "
            "skills compare-codegen / generate-ir-trace."
        ),
    }
