"""The page.

Mostly a guard against two ways this breaks quietly: the sanitizer going missing, and the
runtime badge lying about where code runs.
"""

from __future__ import annotations

import pytest

from coffee_mgr import ui
from coffee_mgr.config import get_settings


@pytest.fixture(autouse=True)
def _isolated_settings(monkeypatch):
    monkeypatch.setenv("SPREADSHEET_ID", "1AbCdEfGhIjKlMnOpQrStUvWxYz0123456789")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def page(monkeypatch) -> str:
    monkeypatch.setattr(ui, "sandbox_available", lambda: True)
    return ui.render_page()


def test_the_page_is_one_complete_document(page):
    assert page.strip().lower().startswith("<!doctype html")
    assert page.lower().rstrip().endswith("</html>")


def test_every_placeholder_was_substituted(page):
    """A leftover __TOKEN__ is a rename that missed a call site."""
    assert "__" not in page.replace("__proto__", ""), "an unreplaced token reached the page"


def test_markdown_is_sanitized_before_it_reaches_the_dom(page):
    """Agent text carries spreadsheet contents. Rendering it straight into innerHTML
    would make a cell in someone's sheet an injection point."""
    assert "DOMPurify.sanitize(" in page
    assert "innerHTML = marked.parse" not in page


def test_the_configured_tabs_are_shown(page):
    assert "POS-2025" in page
    assert "TODO-2026" in page


def test_the_spreadsheet_id_is_truncated_not_printed_whole(page):
    """It is shown for orientation, not for copying off a shared screen."""
    assert "1AbCdEfGhIjKlMnOpQrStUvWxYz0123456789" not in page
    assert "1AbCdEfGhI" in page


def test_the_approval_controls_are_present(page):
    assert "Approve" in page
    assert "Not yet" in page


def test_the_docket_is_built_from_the_tool_arguments(page):
    """The approval list is rendered from the propose_todo_tasks call, not scraped from
    the agent's prose, so what the manager approves is what the tool recorded."""
    assert "propose_todo_tasks" in page
    assert "addDocket(msg.args.tasks" in page


def test_tool_names_are_translated_for_a_non_developer(page):
    assert "Ran code in the sandbox" in page
    assert "TOOL_LABEL" in page


def test_reduced_motion_is_respected(page):
    assert "prefers-reduced-motion" in page


def test_focus_is_visible_for_keyboard_users(page):
    assert ":focus-visible" in page


# --- the runtime badge -------------------------------------------------------------


def test_the_badge_says_sandbox_when_there_is_one(monkeypatch):
    monkeypatch.setattr(ui, "sandbox_available", lambda: True)

    assert "Cloud Run sandbox" in ui.render_page()


def test_the_badge_admits_when_there_is_no_sandbox(monkeypatch):
    """Running unsandboxed should be visible on the page, not only in a log line."""
    monkeypatch.setattr(ui, "sandbox_available", lambda: False)

    page = ui.render_page()

    assert "This host (no sandbox)" in page
    assert 'class="dot local"' in page


# --- the page's JavaScript has to actually parse -------------------------------------


def _inline_script(page: str) -> str:
    """The page's own <script> block, excluding the CDN <script src=...> tags."""
    import re

    blocks = re.findall(r"<script>(.*?)</script>", page, re.DOTALL)
    assert blocks, "no inline script found"
    return blocks[-1]


def test_no_string_literal_runs_off_the_end_of_its_line(page):
    """A newline inside a quoted string is a syntax error that kills the *entire*
    script, so the page loads and silently does nothing at all -- no socket, no send,
    no rendering. Every other test here passes while that is true, because they only
    check that substrings are present in the HTML.

    JavaScript has no multi-line ordinary strings, so an odd number of unescaped quotes
    on a line means one was left open.
    """
    import re

    for number, line in enumerate(_inline_script(page).splitlines(), start=1):
        stripped = line.strip()
        if stripped.startswith("//"):
            continue
        without_escapes = re.sub(r"\\.", "", line)  # drop \' and \" before counting
        for quote in ("'", '"'):
            assert without_escapes.count(quote) % 2 == 0, (
                f"line {number} leaves a {quote} string open: {stripped[:70]}"
            )


def test_brackets_balance(page):
    """A crude but effective check that nothing was truncated mid-block."""
    script = _inline_script(page)
    for opener, closer in (("{", "}"), ("(", ")"), ("[", "]")):
        assert script.count(opener) == script.count(closer), f"unbalanced {opener}{closer}"


def test_node_accepts_the_script_when_it_is_available(page, tmp_path):
    """The real check, when a JS engine is on the box. Cloud Shell has node; a laptop
    may not, so this skips rather than fails."""
    import shutil
    import subprocess

    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")

    script = tmp_path / "page.js"
    script.write_text(_inline_script(page), encoding="utf-8")
    result = subprocess.run([node, "--check", str(script)], capture_output=True, text=True)

    assert result.returncode == 0, result.stderr
