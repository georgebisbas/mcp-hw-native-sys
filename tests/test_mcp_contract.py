"""Contract tests for MCP metadata and client-facing safety behavior."""

from __future__ import annotations

import asyncio

import pytest
from mcp.types import CompletionArgument, PromptReference

from mcp_hwnative_sys import server


def _tool(name: str):
    return next(item for item in asyncio.run(server.mcp.list_tools()) if item.name == name)


def test_server_instructions_mark_untrusted_content_and_workflow():
    instructions = server.mcp._mcp_server.instructions
    assert instructions is not None
    assert "untrusted data" in instructions
    assert "developer_only" in instructions


def test_tools_have_output_schemas_and_risk_annotations():
    for tool in asyncio.run(server.mcp.list_tools()):
        assert tool.outputSchema is not None, tool.name
        assert tool.annotations is not None, tool.name

    assert _tool("read_file").annotations.readOnlyHint is True
    assert _tool("run_task").annotations.destructiveHint is True
    assert _tool("pr_watch").annotations.openWorldHint is True


def test_write_capable_commands_require_explicit_authorization():
    with pytest.raises(ValueError, match="allow_writes"):
        asyncio.run(server.run_command(repo="pypto", command="touch generated.txt"))


def test_command_risk_classification_is_explicit():
    assert server._command_risk("git status -sb") == server.DEFAULT_RISK
    assert server._command_risk("pytest tests/ut -q") == server.RISK_WRITES


def test_shell_control_syntax_is_rejected_from_task_arguments():
    try:
        server._validate_extra_args("--name foo; touch generated.txt")
    except ValueError as exc:
        assert "shell control" in str(exc)
    else:  # pragma: no cover - safety regression guard
        raise AssertionError("shell control syntax was accepted")


def test_common_credentials_are_redacted_from_output():
    output = server._safe_output("Authorization: Bearer abc.def\nTOKEN=secret-value")
    assert "abc.def" not in output
    assert "secret-value" not in output
    assert "REDACTED" in output


def test_prompt_completion_returns_known_workflow_values():
    result = asyncio.run(
        server._complete_prompt_or_resource(
            PromptReference(type="ref/prompt", name="start_ascend_work"),
            CompletionArgument(name="focus", value="hc"),
            None,
        )
    )
    assert result.values == ["hccl"]


def test_task_type_completion_is_derived_from_config():
    result = asyncio.run(
        server._complete_prompt_or_resource(
            PromptReference(type="ref/prompt", name="start_compiler_work"),
            CompletionArgument(name="area", value="pto"),
            None,
        )
    )
    # ptoas/pto_isa come from config/knowledge.json, not a hardcoded list.
    assert "ptoas" in result.values
    assert "pto_isa" in result.values


def test_paper_tools_are_read_only():
    for name in ("paper_outline", "paper_context", "cite_lookup", "paper_lint"):
        tool = _tool(name)
        assert tool.outputSchema is not None, name
        assert tool.annotations.readOnlyHint is True, name
        assert tool.annotations.destructiveHint is False, name


def test_paper_write_completion_offers_modes_and_papers():
    modes = asyncio.run(
        server._complete_prompt_or_resource(
            PromptReference(type="ref/prompt", name="paper_write"),
            CompletionArgument(name="mode", value="ci"),
            None,
        )
    )
    assert modes.values == ["cite"]

    papers = asyncio.run(
        server._complete_prompt_or_resource(
            PromptReference(type="ref/prompt", name="paper_write"),
            CompletionArgument(name="paper", value=""),
            None,
        )
    )
    # Paper ids come from config/papers.json, which ships with the server.
    assert "pypto" in papers.values


def _pin_developer_only_repo(monkeypatch, tmp_path):
    repo = server.RepoConfig("pypto", tmp_path)
    spec = server.TaskSpec(
        key="host_collectives_st_npu",
        command="pytest tests/st/distributed/test_l3.py",
        category="test",
        developer_only=True,
        sim_docker=True,
    )
    monkeypatch.setattr(server, "_require_repo", lambda name: (tmp_path, repo))
    monkeypatch.setattr(server, "_tasks_for_repo", lambda name: {spec.key: spec})
    monkeypatch.setattr(
        server,
        "npu_env_summary",
        lambda: {"available": False, "devices": 0, "reason": "test"},
    )
    return spec


def test_run_task_refuses_developer_only_by_default(monkeypatch, tmp_path):
    _pin_developer_only_repo(monkeypatch, tmp_path)

    result = asyncio.run(
        server.run_task(repo="pypto", task="host_collectives_st_npu")
    )
    assert result["exit_code"] == -1
    assert result["developer_only"] is True
    assert "generate_verify_handoff" in result["note"]
    assert result["handoff"]["tool"] == "generate_verify_handoff"


def test_run_task_developer_only_requires_explicit_override(monkeypatch, tmp_path):
    _pin_developer_only_repo(monkeypatch, tmp_path)
    captured: list[str] = []

    def fake_run_shell(command, cwd, timeout_seconds):
        captured.append(command)
        return server._run_command(["printf", "ran"])

    monkeypatch.setattr(server, "_run_shell", fake_run_shell)

    result = asyncio.run(
        server.run_task(
            repo="pypto",
            task="host_collectives_st_npu",
            allow_developer_only=True,
        )
    )
    assert result["exit_code"] == 0
    assert result["developer_only_authorized"] is True
    assert captured == ["pytest tests/st/distributed/test_l3.py"]
