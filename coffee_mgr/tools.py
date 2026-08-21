"""The agent's tool surface.

Docstrings here are not documentation for you — ADK turns them into the descriptions the
model reads when deciding what to call. They are written for that reader.

One principle runs through the whole surface: **a tool never asks the model for a fact
the model has no way of knowing.**

*No spreadsheet id.* It lives in `SPREADSHEET_ID` and the model has never seen it. The
first deployed run proved what happens when you ask anyway — the model produced
`15978255938833918524`, a confident, well-formed, entirely invented id, and the read
404'd. The fix was not a firmer instruction; it was deleting the parameter. Every tool
here reads the id from configuration.

*No task list on the write.* `append_approved_tasks` takes no arguments at all. It writes
the rows the manager approved, from session state, so there is no channel through which a
different list could arrive.

Together with the approval gate, that closes the distance between what the manager saw
and what reached their spreadsheet.

Docstrings are not documentation for you — ADK turns them into the descriptions the model
reads when choosing what to call. They are written for that reader.
"""

from __future__ import annotations

import logging
from datetime import date
from typing import Any

# typing_extensions, not typing. Pydantic — which ADK uses to build the tool schema —
# refuses `typing.TypedDict` on Python < 3.12, and the container runs 3.11. This import
# is correct on every version, so it is not a workaround for the pin.
from typing_extensions import TypedDict

from google.adk.tools import ToolContext

from . import approval, sandbox, sheets
from .config import ConfigError, get_settings

logger = logging.getLogger(__name__)


class TodoTask(TypedDict):
    """One proposed task, declared so the generated tool schema names its fields.

    Typing this as a bare `list[dict]` produces a schema that says only "array of
    objects", leaving the model to infer the keys from the docstring. Naming them here
    puts task/category/ceremony in the declaration itself, marked required.
    """

    task: str
    category: str
    ceremony: str


# --- running code -----------------------------------------------------------------


def execute_sandbox_command(command: str) -> dict[str, Any]:
    """Run a POSIX shell command inside the isolated sandbox and return its output.

    Use this to run the Python analysis you write. The sandbox has NO network access and
    NO access to Google Sheets: install nothing, and pass any data you need in with the
    command itself (a quoted heredoc into /tmp works well). Only /tmp is writable. Use
    the Python standard library only.

    Args:
        command: The shell command to run, e.g.
            "cat > /tmp/pos.csv <<'CSV'\\n...rows...\\nCSV\\npython3 /tmp/analyze.py"

    Returns:
        status, stdout, stderr and exit_code. On failure, read stderr and fix the script.
    """
    result = sandbox.execute(command)
    logger.info("sandbox command finished: status=%s mode=%s", result["status"], result.get("mode"))
    return result


# --- reading the sheet ------------------------------------------------------------


def read_spreadsheet_values(range_name: str) -> dict[str, Any]:
    """Read a range of cells from the manager's spreadsheet.

    The spreadsheet is already configured; you do not choose which one.

    Args:
        range_name: An A1 range, e.g. "POS-2025!A:I" for all of last year's POS data.

    Returns:
        status and rows, where rows is a list of rows and each row is a list of cells.
    """
    try:
        spreadsheet_id = get_settings().require_spreadsheet_id()
        rows = sheets.read_values(spreadsheet_id, range_name)
    except ConfigError as exc:
        # Inside the try on purpose. Every tool here returns a dict rather than raising,
        # because an exception escaping into the turn kills it with no message the
        # manager can act on. A missing SPREADSHEET_ID is an operator mistake, but it
        # should still come back as a sentence, not a stack trace.
        logger.error("Spreadsheet not configured: %s", exc)
        return {
            "status": "error",
            "cause": "not_configured",
            "message": (
                "This assistant has no spreadsheet configured, so there is nothing to "
                "read. Tell the manager the service is misconfigured and that you cannot "
                "do anything until an administrator sets it up."
            ),
            "detail": str(exc),
        }
    except Exception as exc:  # reported to the model, never raised into the turn
        cause, explanation = sheets.diagnose(exc)
        logger.exception("Sheets read failed (%s)", cause)
        return {
            "status": "error",
            "cause": cause,
            # The reason goes in `message`, not only in `detail`. An earlier version put
            # a generic sentence here and the real error in `detail`; the model relayed
            # the generic sentence and invented a plausible cause of its own -- telling
            # the manager to check a spreadsheet id that was perfectly correct.
            "message": (
                f"Could not read the spreadsheet because {explanation}. Tell the manager "
                "exactly that reason. Do not guess at a different cause, do not suggest "
                "they check the id or tab name unless that is the reason given, and do "
                "not answer from memory."
            ),
            "detail": str(exc)[:500],
        }
    return {"status": "ok", "row_count": len(rows), "rows": rows}


# --- the approval handshake -------------------------------------------------------


def propose_todo_tasks(tasks: list[TodoTask], tool_context: ToolContext) -> dict[str, Any]:
    """Record the tasks you are about to show the manager. This writes NOTHING.

    Call this before asking for permission. The tasks recorded here are the exact rows
    that will be written later, so propose what you intend to show.

    Args:
        tasks: Each with "task" (what to do), "category" (e.g. Staffing, Inventory) and
            "ceremony" (which ceremony it relates to).

    Returns:
        status and the recorded tasks. A status of "error" means nothing was recorded.
    """
    return approval.propose(tool_context.state, tasks)


def approve_pending_tasks(tool_context: ToolContext) -> dict[str, Any]:
    """Record that the manager gave permission to write the pending tasks.

    Call this ONLY after the manager has explicitly said yes. It authorises exactly one
    write of exactly the tasks that were proposed.
    """
    return approval.approve(tool_context.state)


def decline_pending_tasks(tool_context: ToolContext) -> dict[str, Any]:
    """Record that the manager declined. Discards the pending tasks; writes nothing."""
    return approval.decline(tool_context.state)


# --- writing, behind the gate ------------------------------------------------------


def create_spreadsheet_tab(tab_name: str, tool_context: ToolContext) -> dict[str, Any]:
    """Create a tab in the manager's spreadsheet if it does not already exist.

    Requires the manager's approval, because adding a tab changes their spreadsheet.
    Safe to call when the tab already exists.

    Args:
        tab_name: The tab to create, e.g. "TODO-2026".
    """
    refusal = approval.require_approval(tool_context.state)
    if refusal is not None:
        return refusal
    try:
        return sheets.create_tab(get_settings().require_spreadsheet_id(), tab_name)
    except Exception as exc:
        logger.exception("Tab creation failed")
        return {"status": "error", "message": "Could not create the tab.", "detail": str(exc)}


def update_spreadsheet_values(
    range_name: str, values: list[list[str]], tool_context: ToolContext
) -> dict[str, Any]:
    """Overwrite a specific range of cells. Requires the manager's approval.

    Do NOT use this to add tasks to the TODO list — it overwrites whatever is already in
    the range. Use append_approved_tasks for that.

    Args:
        range_name: An A1 range to overwrite.
        values: Rows of cell values.
    """
    refusal = approval.require_approval(tool_context.state)
    if refusal is not None:
        return refusal
    try:
        return sheets.write_values(get_settings().require_spreadsheet_id(), range_name, values)
    except Exception as exc:
        logger.exception("Sheets update failed")
        return {"status": "error", "message": "Could not write the range.", "detail": str(exc)}


def append_approved_tasks(tool_context: ToolContext) -> dict[str, Any]:
    """Append the approved tasks to the TODO tab. Requires the manager's approval.

    Takes no arguments on purpose: it writes exactly the tasks the manager approved, to
    the configured spreadsheet. Creates the tab and its header row if needed. One
    approval permits one call.

    Returns:
        status and the rows written, so you can confirm them back to the manager.
    """
    refusal = approval.require_approval(tool_context.state)
    if refusal is not None:
        return refusal

    settings = get_settings()
    tab = settings.todo_tab
    try:
        spreadsheet_id = settings.require_spreadsheet_id()
        sheets.create_tab(spreadsheet_id, tab)
        sheets.ensure_headers(spreadsheet_id, tab, settings.todo_headers)
        # Consumed only once the tab is ready, so a failure before this point leaves the
        # approval intact and the manager does not have to say yes twice.
        rows = approval.consume(tool_context.state, date_added=date.today().isoformat())
        result = sheets.append_rows(spreadsheet_id, tab, rows)
    except ConfigError as exc:
        logger.error("Spreadsheet not configured: %s", exc)
        return {
            "status": "error",
            "message": (
                "Nothing was written: this assistant has no spreadsheet configured. Tell "
                "the manager the service is misconfigured."
            ),
            "detail": str(exc),
        }
    except approval.ApprovalError as exc:
        return {"status": "approval_required", "message": str(exc)}
    except Exception as exc:
        logger.exception("Appending tasks failed")
        return {
            "status": "error",
            "message": f"Could not write to {tab}. Nothing was added.",
            "detail": str(exc),
        }

    # The count comes from the API's own report of what it appended, not from how many
    # rows we handed it — they should agree, and if they ever do not, the manager should
    # be told the truthful number.
    written = result.get("appended_rows", len(rows))
    return {
        "status": "ok",
        "tab": tab,
        "rows_written": written,
        "updated_range": result.get("updated_range"),
        "rows": rows,
        "message": f"Wrote {written} task(s) to {tab}.",
    }


#: The order the agent sees them in. Read, then reason, then ask, then write.
ALL_TOOLS = [
    execute_sandbox_command,
    read_spreadsheet_values,
    propose_todo_tasks,
    approve_pending_tasks,
    decline_pending_tasks,
    create_spreadsheet_tab,
    update_spreadsheet_values,
    append_approved_tasks,
]
