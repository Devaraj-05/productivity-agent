"""What the page's JavaScript actually does, executed under node.

`test_ui.py` checks that the script parses. That was not enough: a backslash escape in a
regex was silently turned into a literal backspace byte, which is *valid* regex, so every
syntax check passed while every Python analysis in the UI was labelled "shell". Parsing
and behaving are different questions and need different tests.

These skip where node is unavailable, so a laptop without it still gets a green suite —
but Cloud Shell and the container both have it.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess

import pytest

from coffee_mgr import ui

SANDBOX_COMMAND = "\n".join(
    [
        "cat > /tmp/analyze.py <<'EOF'",
        "import csv",
        "rows = [1, 2, 3]",
        "print(len(rows))",
        "EOF",
        "python3 /tmp/analyze.py",
    ]
)


@pytest.fixture(scope="module")
def node() -> str:
    found = shutil.which("node")
    if not found:
        pytest.skip("node is not installed")
    return found


@pytest.fixture(scope="module")
def script() -> str:
    """The page's pure functions only.

    Sliced from TOOL_LABEL to addTicket: everything outside that range touches
    `document`, which does not exist under node. Narrow enough to run headless, wide
    enough to contain the logic that was wrong.
    """
    page = ui.render_page()
    block = re.findall(r"<script>(.*?)</script>", page, re.DOTALL)[-1]
    start = block.index("const TOOL_LABEL")
    return block[start : block.index("function addTicket(")]


def run_js(node: str, script: str, expression: str, tmp_path) -> object:
    path = tmp_path / "probe.js"
    path.write_text(
        script + f"\nconsole.log(JSON.stringify({expression}));\n",
        encoding="utf-8",
    )
    # encoding is explicit: node emits UTF-8, and on Windows the default is the
    # console codepage, which turns the separator into a replacement character.
    result = subprocess.run(
        [node, str(path)], capture_output=True, text=True, encoding='utf-8'
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout.strip())


def test_a_python_analysis_is_labelled_python(node, script, tmp_path):
    """The bug this file exists for: it said 'shell'."""
    summary = run_js(
        node,
        script,
        f"summarise('execute_sandbox_command', {{command: {json.dumps(SANDBOX_COMMAND)}}})",
        tmp_path,
    )

    assert summary["short"].startswith("Python")


def test_the_line_count_is_right(node, script, tmp_path):
    summary = run_js(
        node,
        script,
        f"summarise('execute_sandbox_command', {{command: {json.dumps(SANDBOX_COMMAND)}}})",
        tmp_path,
    )

    assert summary["short"] == "Python · 6 lines"


def test_the_full_command_is_kept_for_the_toggle(node, script, tmp_path):
    summary = run_js(
        node,
        script,
        f"summarise('execute_sandbox_command', {{command: {json.dumps(SANDBOX_COMMAND)}}})",
        tmp_path,
    )

    assert summary["full"] == SANDBOX_COMMAND


def test_a_shell_only_command_is_not_called_python(node, script, tmp_path):
    summary = run_js(
        node, script, "summarise('execute_sandbox_command', {command: 'ls -la /tmp'})", tmp_path
    )

    assert summary["short"] == "shell · 1 line"


def test_a_spreadsheet_read_shows_the_range_and_offers_no_toggle(node, script, tmp_path):
    """Short enough to read at a glance; there is nothing to hide behind a toggle."""
    summary = run_js(
        node, script, "summarise('read_spreadsheet_values', {range_name: 'POS-2025!A:I'})", tmp_path
    )

    assert summary == {"short": "POS-2025!A:I", "full": ""}


def test_tool_names_are_translated_for_the_manager(node, script, tmp_path):
    label = run_js(node, script, "TOOL_LABEL['append_approved_tasks']", tmp_path)

    assert label == "Wrote the tasks"
