"""The tools, with the Sheets client faked out.

`test_approval.py` proves the state machine is correct in isolation. These tests prove
the tools are actually wired to it — that an unapproved write reaches no API at all,
rather than being refused somewhere after the damage is done.
"""

from __future__ import annotations

import pytest

from coffee_mgr import approval, sheets, tools
from tests.test_sheets import FakeSheets

TASKS = [
    {"task": "Add a Support Barista 17:30-19:00", "category": "Staffing", "ceremony": "Engineering"},
    {"task": "Pre-batch cold brew before 17:00", "category": "Inventory", "ceremony": "Engineering"},
]


class Ctx:
    """Stand-in for ADK's ToolContext. The tools only ever touch `.state`."""

    def __init__(self):
        self.state: dict = {}


@pytest.fixture
def ctx() -> Ctx:
    return Ctx()


@pytest.fixture
def api(monkeypatch) -> FakeSheets:
    """One fake Sheets client behind every function in the sheets module."""
    fake = FakeSheets(tabs=("POS-2025",))
    for name in ("read_values", "list_tab_titles", "create_tab", "write_values",
                 "append_rows", "ensure_headers"):
        original = getattr(sheets, name)
        monkeypatch.setattr(
            sheets, name,
            lambda *a, _orig=original, **kw: _orig(*a, **{**kw, "service": fake}),
        )
    return fake


# --- the gate, at the tool boundary -------------------------------------------------


def test_appending_without_approval_writes_nothing(ctx, api):
    result = tools.append_approved_tasks(ctx)

    assert result["status"] == "approval_required"
    assert api.calls == [], "an unapproved write reached the Sheets API"


def test_creating_a_tab_without_approval_writes_nothing(ctx, api):
    result = tools.create_spreadsheet_tab("TODO-2026", ctx)

    assert result["status"] == "approval_required"
    assert api.calls == []


def test_updating_a_range_without_approval_writes_nothing(ctx, api):
    result = tools.update_spreadsheet_values("TODO-2026!A1", [["x"]], ctx)

    assert result["status"] == "approval_required"
    assert api.calls == []


def test_proposing_alone_does_not_unlock_the_write(ctx, api):
    tools.propose_todo_tasks(TASKS, ctx)

    assert tools.append_approved_tasks(ctx)["status"] == "approval_required"
    assert api.calls == []


def test_a_decline_leaves_the_write_locked(ctx, api):
    tools.propose_todo_tasks(TASKS, ctx)
    tools.decline_pending_tasks(ctx)

    assert tools.append_approved_tasks(ctx)["status"] == "approval_required"
    assert api.calls == []


# --- the approved path --------------------------------------------------------------


def test_the_approved_path_appends_the_tasks(ctx, api):
    tools.propose_todo_tasks(TASKS, ctx)
    tools.approve_pending_tasks(ctx)

    result = tools.append_approved_tasks(ctx)

    assert result["status"] == "ok"
    assert result["rows_written"] == 2
    assert "values.append" in api.names()


def test_the_written_rows_are_the_approved_rows(ctx, api):
    tools.propose_todo_tasks(TASKS, ctx)
    tools.approve_pending_tasks(ctx)

    result = tools.append_approved_tasks(ctx)

    assert [row[0] for row in result["rows"]] == [t["task"] for t in TASKS]
    assert [row[1] for row in result["rows"]] == [t["category"] for t in TASKS]


def test_the_todo_tab_and_headers_are_created_on_the_way_in(ctx, api):
    tools.propose_todo_tasks(TASKS, ctx)
    tools.approve_pending_tasks(ctx)

    tools.append_approved_tasks(ctx)

    assert "batchUpdate" in api.names()  # tab created
    assert "values.update" in api.names()  # headers written


def test_one_approval_permits_one_write(ctx, api):
    tools.propose_todo_tasks(TASKS, ctx)
    tools.approve_pending_tasks(ctx)
    tools.append_approved_tasks(ctx)

    second = tools.append_approved_tasks(ctx)

    assert second["status"] == "approval_required"
    assert api.names().count("values.append") == 1


def test_a_sheets_failure_is_reported_and_leaves_the_approval_intact(ctx, monkeypatch):
    """If the write blows up, the manager should not have to say yes a second time."""
    tools.propose_todo_tasks(TASKS, ctx)
    tools.approve_pending_tasks(ctx)

    def explode(*args, **kwargs):
        raise RuntimeError("403 caller does not have permission")

    monkeypatch.setattr(sheets, "create_tab", explode)

    result = tools.append_approved_tasks(ctx)

    assert result["status"] == "error"
    assert "403" in result["detail"]
    assert approval.require_approval(ctx.state) is None, "approval was consumed by a failed write"


# --- reading ------------------------------------------------------------------------


def test_reading_returns_rows_to_the_model(ctx, monkeypatch):
    monkeypatch.setattr(sheets, "read_values", lambda *a, **kw: [["Day", "Time"], ["Saturday", "07:00:00"]])

    result = tools.read_spreadsheet_values("POS-2025!A:I")

    assert result["status"] == "ok"
    assert result["row_count"] == 2


def test_a_read_failure_tells_the_model_not_to_improvise(ctx, monkeypatch):
    def explode(*args, **kwargs):
        raise RuntimeError("network down")

    monkeypatch.setattr(sheets, "read_values", explode)

    result = tools.read_spreadsheet_values("POS-2025!A:I")

    assert result["status"] == "error"
    assert "memory" in result["message"].lower()


# --- the tool surface ---------------------------------------------------------------


def test_every_write_tool_is_behind_the_gate():
    """A new write tool added without a gate is the way this guarantee gets lost."""
    import inspect

    write_tools = [tools.create_spreadsheet_tab, tools.update_spreadsheet_values,
                   tools.append_approved_tasks]

    for tool in write_tools:
        assert "require_approval" in inspect.getsource(tool), f"{tool.__name__} is ungated"


def test_the_task_schema_names_its_fields():
    """A bare list[dict] generates a schema saying only "array of objects", leaving the
    model to guess the keys. The declaration should name them."""
    from google.adk.tools import FunctionTool

    schema = FunctionTool(tools.propose_todo_tasks)._get_declaration().parameters_json_schema

    assert schema["$defs"]["TodoTask"]["required"] == ["task", "category", "ceremony"]


def test_the_write_tool_takes_no_arguments_at_all():
    """The guarantee rests on this: no parameter through which a different task list --
    or a different spreadsheet -- could be supplied."""
    from google.adk.tools import FunctionTool

    schema = FunctionTool(tools.append_approved_tasks)._get_declaration().parameters_json_schema

    # None, not an empty object: ADK emits no parameter schema at all, so there is
    # nothing for the model to fill in even incorrectly.
    assert schema is None or schema.get("properties", {}) == {}


def test_no_tool_asks_the_model_for_the_spreadsheet_id():
    """The first deployed run had the model invent `15978255938833918524` for a
    parameter it had no way to know. A tool that asks for a fact the model does not
    have will get a fabricated one, however firmly the instruction says otherwise."""
    from google.adk.tools import FunctionTool

    for tool in tools.ALL_TOOLS:
        schema = FunctionTool(tool)._get_declaration().parameters_json_schema or {}
        assert "spreadsheet_id" not in schema.get("properties", {}), (
            f"{tool.__name__} asks the model for the spreadsheet id"
        )


# --- error reporting ----------------------------------------------------------------


@pytest.mark.parametrize(
    "error,expected_cause,expected_words",
    [
        ("403 Request had insufficient authentication scopes", "missing_scope", "Google Sheets"),
        ("403 Grant roles/serviceusage.serviceUsageConsumer", "missing_serviceusage_role", "quota"),
        ("404 Requested entity was not found", "not_found", "no spreadsheet"),
        ("403 The caller does not have permission", "not_shared", "shared"),
    ],
)
def test_a_read_failure_names_the_real_reason(monkeypatch, error, expected_cause, expected_words):
    """A generic message is worse than no message: the model fills the gap with a
    plausible-sounding cause of its own and sends the manager to fix the wrong thing."""

    def explode(*args, **kwargs):
        raise RuntimeError(error)

    monkeypatch.setattr(sheets, "read_values", explode)

    result = tools.read_spreadsheet_values("POS-2025!A:I")

    assert result["cause"] == expected_cause
    assert expected_words in result["message"]


def test_a_read_failure_forbids_the_model_from_speculating(monkeypatch):
    def explode(*args, **kwargs):
        raise RuntimeError("403 Request had insufficient authentication scopes")

    monkeypatch.setattr(sheets, "read_values", explode)

    message = tools.read_spreadsheet_values("POS-2025!A:I")["message"].lower()

    assert "do not guess" in message
    assert "memory" in message


def test_a_missing_spreadsheet_id_is_reported_not_raised(ctx, monkeypatch):
    """Every tool returns a dict rather than raising. An exception escaping into the
    turn kills it with nothing the manager can act on, and a misconfigured service is
    exactly when you most want a sentence back."""
    monkeypatch.setenv("SPREADSHEET_ID", "")
    from coffee_mgr.config import get_settings

    get_settings.cache_clear()

    assert tools.read_spreadsheet_values("POS-2025!A:I")["status"] == "error"

    tools.propose_todo_tasks(TASKS, ctx)
    tools.approve_pending_tasks(ctx)
    assert tools.append_approved_tasks(ctx)["status"] == "error"


def test_no_tool_raises_on_any_plausible_failure(ctx, monkeypatch):
    """A blanket check across the surface: whatever goes wrong underneath, the model
    gets a dict."""

    def explode(*args, **kwargs):
        raise RuntimeError("everything is on fire")

    for name in ("read_values", "list_tab_titles", "create_tab", "write_values",
                 "append_rows", "ensure_headers"):
        monkeypatch.setattr(sheets, name, explode)

    tools.propose_todo_tasks(TASKS, ctx)
    tools.approve_pending_tasks(ctx)

    for call in (
        lambda: tools.read_spreadsheet_values("POS-2025!A:I"),
        lambda: tools.create_spreadsheet_tab("TODO-2026", ctx),
        lambda: tools.update_spreadsheet_values("TODO-2026!A1", [["x"]], ctx),
        lambda: tools.append_approved_tasks(ctx),
    ):
        assert isinstance(call(), dict)
