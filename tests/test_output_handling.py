"""Tests for output truncation metadata and failure digests (server.py)."""

from __future__ import annotations

from mcp_hwnative_sys import server


def test_truncation_keeps_head_and_tail_and_marks_omission():
    text = "\n".join(f"line{i}" for i in range(1000))
    output, meta = server._truncate_text_with_meta(text, max_lines=100, max_chars=20000)

    assert meta["truncated"] is True
    assert meta["total_lines"] == 1000
    assert "lines omitted" in output
    assert "line0" in output  # head kept
    assert "line999" in output  # tail kept
    assert meta["returned_lines"] <= 101


def test_line_only_truncation_still_emits_a_marker():
    text = "\n".join("x" for _ in range(300))
    output, meta = server._truncate_text_with_meta(text, max_lines=200, max_chars=20000)

    assert meta["truncated"] is True
    assert meta["chars_omitted"] == 0
    assert "lines omitted" in output


def test_redaction_happens_before_truncation():
    text = "TOKEN=secret-value\n" + ("x\n" * 1000)
    output, meta = server._safe_output_with_meta(text, max_lines=50)

    assert "secret-value" not in output
    assert "REDACTED" in output
    assert meta["truncated"] is True


def test_failure_summary_extracts_errors_and_tail():
    stdout = (
        "setup noise\n"
        "FAILED tests/test_x.py::test_y - AssertionError: nope\n"
        "= 1 failed, 2 passed =\n"
    )
    stderr = "src/foo.cc:12:3: error: use of undeclared identifier 'x'\n"

    digest = server._failure_summary(stdout, stderr)
    assert digest is not None
    joined = "\n".join(digest["error_lines"])
    assert "FAILED tests/test_x.py" in joined
    assert "use of undeclared identifier" in joined
    assert digest["tail"]


def test_failure_summary_is_none_without_output():
    assert server._failure_summary("", "") is None


def test_failure_summary_redacts_credentials():
    digest = server._failure_summary("", "error: token=abc123 rejected\n")
    assert digest is not None
    assert all("abc123" not in line for line in digest["error_lines"])
