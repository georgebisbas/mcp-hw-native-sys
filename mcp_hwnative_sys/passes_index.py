from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from mcp_hwnative_sys.paths import project_root, workspace_root

_PASSES_SOURCE = "pypto/python/pypto/ir/pass_manager.py"


def passes_index_path() -> Path:
    return project_root() / "config" / "passes_index.json"


def _phase_for_order(order: int) -> str:
    if order <= 7:
        return "1_normalization_ssa"
    if order <= 14:
        return "2_scope_tensor_lowering"
    if order <= 21:
        return "3_tile_layout"
    if order <= 26:
        return "4_cross_core_scheduling"
    if order <= 32:
        return "5_memory"
    return "6_codegen_finalization"


def _default_verify_for_pass(name: str) -> list[str]:
    distributed = {
        "materialize_comm_domain_scopes",
        "lower_host_tensor_collectives",
        "lower_composite_ops",
    }
    codegen = {
        "derive_call_directions",
        "auto_derive_task_dependencies",
        "materialize_runtime_scopes",
        "normalize_return_order",
    }
    if name in distributed:
        return ["pypto:system_tests_sim"]
    if name in codegen:
        return ["pypto:codegen_tests"]
    return ["pypto:unit_tests_fast"]


def build_passes_index() -> dict[str, Any]:
    root = workspace_root()
    path = root / _PASSES_SOURCE
    if not path.exists():
        return {
            "version": "1.0.0",
            "strategy": "Default",
            "passes": [],
            "warning": f"pass_manager.py not found at {path}",
        }

    text = path.read_text(encoding="utf-8")
    # The Default strategy builds its recipe from `passes.<name>` factory
    # references inside _get_pass_factories (pass_manager.py refactored away
    # the old ("PassName", lambda: passes.foo()) PassSpec tuples).
    method = re.search(r"def _get_pass_factories\(.*?(?=\n    def )", text, re.DOTALL)
    recipe = method.group(0) if method else text
    names = re.findall(r"passes\.([a-z_][a-z0-9_]*)", recipe)
    # Deduplicate preserving first occurrence (Simplify appears twice in Default pipeline)
    seen: set[str] = set()
    ordered_names: list[str] = []
    for name in names:
        if name in seen:
            continue
        seen.add(name)
        ordered_names.append(name)

    passes: list[dict[str, Any]] = []
    for order, name in enumerate(ordered_names, start=1):
        passes.append(
            {
                "name": name,
                "order": order,
                "phase": _phase_for_order(order),
                "strategy": "Default",
                "verify_tasks": _default_verify_for_pass(name),
            }
        )

    result: dict[str, Any] = {
        "version": "1.0.0",
        "generated_from": _PASSES_SOURCE,
        "strategy": "Default",
        "pypto_pass_count": len(passes),
        "passes": passes,
        "source_meta": {
            "path": _PASSES_SOURCE,
            "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        },
    }
    if not passes:
        # The scrape regex is tied to the ("Name", lambda: passes.…) shape of
        # pass_manager.py; a refactor there yields zero matches. Flag it so
        # knowledge_health surfaces the failure instead of reporting 0 passes.
        result["warning"] = (
            "Extracted 0 passes from pass_manager.py — the extraction regex "
            "may be stale (pass_manager.py refactored)."
        )
    return result


def passes_source_path() -> Path:
    return workspace_root() / _PASSES_SOURCE


def passes_index_is_stale(cached: dict[str, Any] | None = None) -> bool:
    """True when the index is missing or does not match pass_manager.py.

    Prefer the stored content hash over mtimes: git checkout/restore gives the
    index a fresh mtime even when its content is stale.
    """
    path = passes_index_path()
    if not path.exists():
        return True
    if cached is None:
        try:
            cached = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return True

    meta = cached.get("source_meta") if isinstance(cached, dict) else None
    source = passes_source_path()
    if isinstance(meta, dict) and isinstance(meta.get("sha256"), str):
        try:
            text = source.read_text(encoding="utf-8")
        except OSError:
            return False  # source unavailable: keep the cached index
        return hashlib.sha256(text.encode("utf-8")).hexdigest() != meta["sha256"]

    try:
        return source.stat().st_mtime > path.stat().st_mtime
    except OSError:
        return False


def _write_index(path: Path, data: dict[str, Any]) -> None:
    # Best-effort cache write: a read-only config/ (e.g. installed package or
    # container) must not make this read-path tool fail.
    try:
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    except OSError:
        pass


def load_passes_index() -> dict[str, Any]:
    path = passes_index_path()
    cached: dict[str, Any] | None = None
    if path.exists():
        try:
            cached = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            cached = None  # corrupt cache: rebuild below
        if cached is not None and not passes_index_is_stale(cached):
            return cached

    data = build_passes_index()
    _write_index(path, data)
    return data


def explain_pass_impl(name: str) -> dict[str, Any]:
    index = load_passes_index()
    passes = index.get("passes", [])
    key = name.strip()
    match = next((p for p in passes if p["name"] == key), None)
    if match is None:
        # case-insensitive fallback
        lowered = key.lower()
        match = next((p for p in passes if p["name"].lower() == lowered), None)
    if match is None:
        from mcp_hwnative_sys.knowledge import suggest_similar

        suggestions = suggest_similar(key, [p["name"] for p in passes], limit=5)
        hint = f" Did you mean: {', '.join(suggestions)}." if suggestions else ""
        available = ", ".join(p["name"] for p in passes[:15])
        raise ValueError(f"Unknown pass '{name}'.{hint} Examples: {available}")

    order = match["order"]
    neighbors = {
        "previous": passes[order - 2]["name"] if order > 1 else None,
        "next": passes[order]["name"] if order < len(passes) else None,
    }

    from mcp_hwnative_sys.knowledge import load_abstractions

    abstractions = load_abstractions()
    related = [k for k, card in abstractions.items() if key in card.get("related", []) or key == k]

    return {
        "name": match["name"],
        "order": order,
        "phase": match["phase"],
        "strategy": match.get("strategy", "Default"),
        "neighbors": neighbors,
        "verify_tasks": match.get("verify_tasks", []),
        "related_abstractions": related[:10],
        "entrypoint_hint": f"pypto/src/ir/transforms/ (search for {match['name']})",
    }
