from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from mcp_hwnative_sys.paths import project_root, workspace_root

_PR_NUM_RE = re.compile(r"#(\d+)")
_STATUS_SOURCE = "pypto-3.0-notes/pr_plans/status_prs.md"


def program_status_path() -> Path:
    return project_root() / "config" / "program_status.json"


def _status_source_path() -> Path:
    return workspace_root() / _STATUS_SOURCE


def _source_meta(text: str) -> dict[str, str]:
    """Content fingerprint so a checked-out/git-restored cache is not trusted
    just because its filesystem mtime happens to be newer than the source."""
    return {
        "path": _STATUS_SOURCE,
        "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
    }


def _parse_pr_row(cells: list[str]) -> dict[str, Any] | None:
    cleaned = [c.strip() for c in cells if c.strip()]
    if len(cleaned) < 4:
        return None
    pr_cell = cleaned[0]
    # Extract the digits of the PR number robustly; skip rows whose first cell
    # starts like a PR link but carries no number (e.g. a stray "#" header).
    match = _PR_NUM_RE.search(pr_cell)
    if match is None:
        return None
    pr_num = match.group(1)
    return {
        "pr": f"#{pr_num}",
        "title": cleaned[1] if len(cleaned) > 1 else "",
        "branch": cleaned[2].strip("`") if len(cleaned) > 2 else "",
        "ci": cleaned[4] if len(cleaned) > 4 else "",
        "notes": cleaned[-1] if len(cleaned) > 5 else "",
    }


def parse_status_prs_markdown(text: str) -> dict[str, Any]:
    """Parse status_prs.md SYNC sections into structured JSON."""
    dashboard = {"open": 0, "merged_all": 0, "merged_90d": 0, "closed": 0}
    dash_match = re_search_dashboard(text)
    if dash_match:
        dashboard = dash_match

    open_prs: list[dict[str, Any]] = []
    wip: list[dict[str, Any]] = []
    blockers: list[dict[str, str]] = []

    current_repo = ""
    section = ""
    for line in text.splitlines():
        if "<!-- SYNC:ACTIVE_START -->" in line:
            section = "active"
            current_repo = ""
            continue
        if "<!-- SYNC:ACTIVE_END -->" in line:
            section = ""
            current_repo = ""
            continue
        if "<!-- SYNC:MERGED_START -->" in line:
            section = "merged"
            current_repo = ""
            continue
        if "<!-- SYNC:MERGED_END -->" in line:
            section = ""
            continue
        if line.startswith("### ") and section == "active":
            current_repo = line.removeprefix("### ").strip()
            continue
        if section == "active" and (line.startswith("| [#") or line.startswith("| #")):
            if line.startswith("|----") or "Title" in line:
                continue
            cells = [c.strip() for c in line.strip("|").split("|")]
            row = _parse_pr_row(cells)
            if row:
                row["repo"] = current_repo
                open_prs.append(row)

        if "## 4. Pre-PR / fork-only WIP" in line:
            section = "wip"
            continue
        if section == "wip" and (
            line.startswith("| pypto |") or line.startswith("| simpler |") or line.startswith("| pypto-lib |")
        ):
            cells = [c.strip() for c in line.strip("|").split("|")]
            if len(cells) >= 6:
                wip.append(
                    {
                        "repo": cells[0],
                        "branch": cells[1].strip("`"),
                        "sha": cells[2].strip("`"),
                        "plan": cells[3],
                        "npu": cells[4],
                        "blocker": cells[5],
                    }
                )
                if cells[5] and "blocked" in cells[5].lower():
                    blockers.append({"branch": cells[1].strip("`"), "blocker": cells[5]})

    cross_index: list[dict[str, str]] = []
    in_cross = False
    for line in text.splitlines():
        if "<!-- SYNC:CROSSINDEX_START -->" in line:
            in_cross = True
            continue
        if "<!-- SYNC:CROSSINDEX_END -->" in line:
            in_cross = False
            continue
        if in_cross and line.startswith("| ") and not line.startswith("| Plan"):
            cells = [c.strip() for c in line.strip("|").split("|")]
            if len(cells) >= 4 and cells[0].isdigit():
                cross_index.append(
                    {
                        "plan": cells[0],
                        "repo": cells[1],
                        "prs": cells[2],
                        "title": cells[3],
                    }
                )

    last_verified = None
    for line in text.splitlines():
        if line.startswith("*last_verified:"):
            last_verified = line.split(":", 1)[1].strip().rstrip("*")
            break

    return {
        "last_verified": last_verified,
        "dashboard": dashboard,
        "open_prs": open_prs,
        "fork_wip": wip,
        "blockers": blockers,
        "plan_cross_index": cross_index,
    }


def re_search_dashboard(text: str) -> dict[str, int] | None:
    # Restrict the 4-integer row search to the marked dashboard region so an
    # unrelated 4-column integer table elsewhere in the doc is not mis-parsed.
    region = text
    start = text.find("<!-- SYNC:DASHBOARD_START -->")
    if start != -1:
        end = text.find("<!-- SYNC:DASHBOARD_END -->", start)
        region = text[start : end if end != -1 else len(text)]

    match = re.search(
        r"\|\s*(\d+)\s*\|\s*(\d+)\s*\|\s*(\d+)\s*\|\s*(\d+)\s*\|",
        region,
    )
    if not match:
        return None
    return {
        "open": int(match.group(1)),
        "merged_all": int(match.group(2)),
        "merged_90d": int(match.group(3)),
        "closed": int(match.group(4)),
    }


def sync_program_status_from_workspace() -> dict[str, Any]:
    status_md = _status_source_path()
    if not status_md.exists():
        return {"error": f"Missing {status_md}"}
    text = status_md.read_text(encoding="utf-8")
    parsed = parse_status_prs_markdown(text)
    parsed["source_meta"] = _source_meta(text)
    # Best-effort cache write: a read-only config/ must not make the
    # program_status read-path tool fail — the parsed data is returned regardless.
    try:
        program_status_path().write_text(json.dumps(parsed, indent=2) + "\n", encoding="utf-8")
    except OSError:
        pass
    return parsed


def load_program_status() -> dict[str, Any]:
    path = program_status_path()
    cached: dict[str, Any] | None = None
    if path.exists():
        try:
            cached = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            cached = None
        if cached is not None and not _cache_is_stale(path, cached):
            return cached

    # Missing, corrupt, or stale cache: reparse the markdown. If the source is
    # unavailable, still serve the last good cache rather than failing.
    synced = sync_program_status_from_workspace()
    if "error" not in synced:
        return synced
    if cached is not None:
        return {**cached, "cache_note": "source unavailable; serving cached copy"}
    return synced


def _cache_is_stale(cache_path: Path, cached: dict[str, Any] | None = None) -> bool:
    """The JSON under config/ is a *derived* copy of status_prs.md. Serving it after the
    markdown changed keeps reporting PRs as open long after they merged (seen: a cache
    frozen at 2026-10-12 while the notes were synced daily).

    Prefer the stored content hash: git checkout/restore gives the cache a new
    mtime, so an mtime-only check trusts stale checked-in data.
    """
    source = _status_source_path()
    try:
        text = source.read_text(encoding="utf-8")
    except OSError:
        return False  # source unavailable: keep the last good cache

    if cached is None:
        try:
            cached = json.loads(cache_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return False
    meta = cached.get("source_meta") if isinstance(cached, dict) else None
    if isinstance(meta, dict) and isinstance(meta.get("sha256"), str):
        return hashlib.sha256(text.encode("utf-8")).hexdigest() != meta["sha256"]

    try:
        return source.stat().st_mtime > cache_path.stat().st_mtime
    except OSError:
        return False


def program_status_impl() -> dict[str, Any]:
    data = load_program_status()
    highlights: list[str] = []

    # Collect PR numbers referenced as blockers so we can flag them in open_prs
    blocker_pr_nums: set[str] = set()
    for item in data.get("fork_wip", []):
        blocker = item.get("blocker", "").strip()
        if not blocker or "blocked" not in blocker.lower():
            continue
        branch = item.get("branch", "?")
        plan = item.get("plan", "")
        plan_label = f"Plan {plan} " if plan else ""
        highlights.append(f"{plan_label}({branch}) blocked: {blocker}")
        # Extract any #NNNN references from the blocker text
        import re
        for match in re.findall(r"#(\d+)", blocker):
            blocker_pr_nums.add(f"#{match}")

    for pr in data.get("open_prs", []):
        pr_num = pr.get("pr", "")
        if pr_num in blocker_pr_nums:
            highlights.append(
                f"Blocking PR open: {pr.get('repo')} {pr_num} ({pr.get('branch')})"
            )

    data["highlights"] = highlights
    data["source"] = "pypto-3.0-notes/pr_plans/status_prs.md (structured)"
    return data
