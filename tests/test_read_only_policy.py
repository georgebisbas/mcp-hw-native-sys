"""Safety tests for run_command's read-only classifier (mcp_hwnative_sys.server)."""

from __future__ import annotations

import pytest

from mcp_hwnative_sys import server

_READ_ONLY = [
    "pwd",
    "ls -la",
    "git status -sb",
    "git branch -a",
    "git branch",
    "git branch --list 'feat/*'",
    "git tag -l 'v*'",
    "git remote -v",
    "git remote get-url origin",
    "git config --get user.name",
    "git log -1 --oneline",
    "git diff --stat",
    "find . -name '*.py'",
    "sed -n '1,5p' src/foo.py",
    "rg --fixed-strings needle",
    "docker ps",
    "docker image inspect pypto3-hw-native-sys:sim",
    "npu-smi info",
    "sort -k 2 file.txt",
    "date +%s",
    "date -u +%Y-%m-%d",
    "date -d yesterday +%s",
]

_NOT_READ_ONLY = [
    # File writers.
    "touch generated.txt",
    "sort -o out.txt in.txt",
    "sort --compress-program=gzip in.txt",
    "date 010100002026",
    "find . -delete",
    "find . -exec rm {} +",
    "sed -i 's/a/b/' src/foo.py",
    "sed -ni '1p' src/foo.py",
    "sed -n 'w /tmp/leak.txt' src/foo.py",
    "sed 's/a/b/e' src/foo.py",
    "sed -f script.sed src/foo.py",
    # Git mutations.
    "git branch -D old",
    "git branch new-branch",
    "git tag v1.0.0",
    "git tag -d v1.0.0",
    "git config user.name Someone",
    "git diff --output=patch.diff",
    "git -C /tmp status",
    # Arbitrary code execution through innocuous-looking prefixes.
    "python -c 'import shutil'",
    "python3 -c 'open(\"x\", \"w\")'",
    "awk 'BEGIN{system(\"id\")}'",
    "rg --pre 'sh' needle",
    "xargs rm",
    "env FOO=1 ls",
    "git grep --open-files-in-pager=x needle",
    "git cat-file --filters HEAD:foo",
    # Container/remote writes.
    "docker run --rm img true",
    "docker exec container true",
]


@pytest.mark.parametrize("command", _READ_ONLY)
def test_read_only_commands_are_accepted(command):
    assert server._looks_read_only(command), command


@pytest.mark.parametrize("command", _NOT_READ_ONLY)
def test_write_capable_commands_require_authorization(command):
    assert not server._looks_read_only(command), command


def test_shell_metacharacters_still_force_authorization():
    assert not server._looks_read_only("git status && touch x")
    assert not server._looks_read_only("cat file > copy")
    assert not server._looks_read_only("git status; touch x")


def test_heavy_commands_are_classified_as_writes():
    assert server._command_risk("pytest tests/ut -q") == server.RISK_WRITES
    assert server._command_risk("git status -sb") == server.DEFAULT_RISK
