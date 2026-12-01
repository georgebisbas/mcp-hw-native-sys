from __future__ import annotations

import re
from typing import Any


_HEADING_LINE_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
_FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})")


def _normalize_heading(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip().lower())


def _headings(content: str) -> list[dict[str, Any]]:
    """Return real markdown headings, skipping fenced code blocks.

    Shell/C++ comments inside ``` fences (``# build the project``) otherwise
    look like headings and truncate section extraction at the wrong line.
    """
    headings: list[dict[str, Any]] = []
    position = 0
    fence_char = ""
    fence_len = 0
    for line in content.splitlines(keepends=True):
        stripped = line.rstrip("\r\n")
        fence = _FENCE_RE.match(stripped)
        if fence:
            marker = fence.group(1)
            if not fence_char:
                fence_char = marker[0]
                fence_len = len(marker)
            elif marker[0] == fence_char and len(marker) >= fence_len:
                fence_char = ""
                fence_len = 0
            position += len(line)
            continue
        if not fence_char:
            match = _HEADING_LINE_RE.match(stripped)
            if match:
                headings.append(
                    {
                        "level": len(match.group(1)),
                        "title": match.group(2).strip(),
                        "start": position,
                    }
                )
        position += len(line)
    return headings


def list_sections(content: str) -> list[dict[str, Any]]:
    """Return markdown headings with level and character offset."""
    return _headings(content)


def _heading_matches(title: str, section_hint: str) -> bool:
    normalized_title = _normalize_heading(title)
    normalized_hint = _normalize_heading(section_hint)
    if normalized_title == normalized_hint:
        return True
    if normalized_hint in normalized_title or normalized_title in normalized_hint:
        return True
    # Word overlap for fuzzy match
    hint_words = set(normalized_hint.split())
    title_words = set(normalized_title.split())
    if hint_words and hint_words <= title_words:
        return True
    return False


def extract_section(content: str, section_hint: str) -> str | None:
    """Extract markdown body from a heading through the next sibling-or-higher heading."""
    if not section_hint.strip():
        return None

    headings = _headings(content)
    if not headings:
        return None

    start_index: int | None = None
    start_level = 0
    for index, heading in enumerate(headings):
        if _heading_matches(heading["title"], section_hint):
            start_index = index
            start_level = heading["level"]
            break

    if start_index is None:
        return None

    start_pos = headings[start_index]["start"]
    end_pos = len(content)
    for heading in headings[start_index + 1 :]:
        if heading["level"] <= start_level:
            end_pos = heading["start"]
            break

    return content[start_pos:end_pos].rstrip()


def build_section_toc(content: str, max_entries: int = 40) -> str:
    """Compact table of contents for large docs."""
    lines = ["## Section index", ""]
    for item in list_sections(content)[:max_entries]:
        indent = "  " * (item["level"] - 1)
        lines.append(f"{indent}- {item['title']}")
    return "\n".join(lines)
