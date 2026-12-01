"""Tests for markdown section extraction (mcp_hwnative_sys.doc_sections)."""

from __future__ import annotations

import pytest

from mcp_hwnative_sys.doc_sections import extract_section, list_sections

_DOC = """# Title

Intro text.

## Setup

Setup body line 1.
Setup body line 2.

### Sub step

Nested body.

## Usage

Usage body.
"""


def test_list_sections_levels_and_titles():
    sections = list_sections(_DOC)
    titles = [(s["level"], s["title"]) for s in sections]
    assert (1, "Title") in titles
    assert (2, "Setup") in titles
    assert (3, "Sub step") in titles
    assert (2, "Usage") in titles


def test_extract_section_stops_at_next_sibling():
    body = extract_section(_DOC, "Setup")
    assert body is not None
    assert "Setup body line 1." in body
    assert "Nested body." in body  # deeper heading is included
    assert "Usage body." not in body  # next sibling-level heading ends it


def test_extract_section_case_insensitive_fuzzy():
    assert extract_section(_DOC, "usage") is not None
    assert extract_section(_DOC, "sub") is not None  # word-overlap fuzzy match


def test_extract_section_missing_returns_none():
    assert extract_section(_DOC, "nonexistent heading") is None


def test_extract_section_empty_hint_returns_none():
    assert extract_section(_DOC, "   ") is None


_DOC_WITH_FENCE = """# Title

## Setup

```bash
# this is a shell comment, not a heading
echo hi
```

After the code block.

## Usage

Usage body.
"""


def test_fenced_code_comment_is_not_a_heading():
    titles = [section["title"] for section in list_sections(_DOC_WITH_FENCE)]
    assert "this is a shell comment, not a heading" not in titles
    assert titles == ["Title", "Setup", "Usage"]


def test_section_extraction_ignores_fenced_code_headings():
    body = extract_section(_DOC_WITH_FENCE, "Setup")
    assert body is not None
    assert "After the code block." in body
    assert "Usage body." not in body


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
