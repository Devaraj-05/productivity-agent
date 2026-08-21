"""The approval gate.

The lab's headline promise is "nothing is written to your sheet without permission". A
system instruction saying so is a request. This module is what makes it a guarantee, so
every clause of that promise is asserted here rather than trusted to the model.
"""

from __future__ import annotations

import pytest

from coffee_mgr import approval

TASKS = [
    {
        "task": "Schedule a Support Barista 09:30-11:30",
        "category": "Staffing",
        "ceremony": "College of Business (8:30 a.m.)",
    },
    {
        "task": "Pre-batch 3 gallons of cold brew before 17:00",
        "category": "Inventory",
        "ceremony": "College of Engineering (4:30 p.m.)",
    },
]


@pytest.fixture
def state() -> dict:
    """Stands in for ADK's `tool_context.state`, which the tools only ever use as a dict."""
    return {}


# --- the refusal ------------------------------------------------------------------


def test_a_write_is_refused_when_nothing_has_been_approved(state):
    refusal = approval.require_approval(state)

    assert refusal is not None
    assert refusal["status"] == "approval_required"


def test_proposing_tasks_does_not_authorise_writing_them(state):
    """Showing the manager a task list is not the same as being told to write it."""
    approval.propose(state, TASKS)

    assert approval.require_approval(state) is not None


def test_approval_clears_the_refusal(state):
    approval.propose(state, TASKS)
    approval.approve(state)

    assert approval.require_approval(state) is None


def test_the_refusal_tells_the_model_what_to_do_instead(state):
    refusal = approval.require_approval(state)

    assert "permission" in refusal["message"].lower() or "ask" in refusal["message"].lower()


# --- ordering ---------------------------------------------------------------------


def test_approval_without_a_proposal_is_rejected(state):
    """Otherwise a model could authorise a write for tasks the manager never saw."""
    result = approval.approve(state)

    assert result["status"] == "error"
    assert approval.require_approval(state) is not None


def test_proposing_an_empty_list_is_rejected(state):
    result = approval.propose(state, [])

    assert result["status"] == "error"
    assert approval.require_approval(state) is not None


@pytest.mark.parametrize("missing", ["task", "category", "ceremony"])
def test_a_task_missing_a_required_field_is_rejected(state, missing):
    incomplete = {**TASKS[0]}
    del incomplete[missing]

    result = approval.propose(state, [incomplete])

    assert result["status"] == "error"
    assert missing in result["message"]


# --- one yes authorises one write --------------------------------------------------


def test_consuming_the_approval_returns_the_rows_that_were_proposed(state):
    approval.propose(state, TASKS)
    approval.approve(state)

    rows = approval.consume(state, date_added="2026-06-01")

    assert [row[0] for row in rows] == [task["task"] for task in TASKS]


def test_rows_match_the_todo_tab_column_order(state):
    approval.propose(state, TASKS)
    approval.approve(state)

    rows = approval.consume(state, date_added="2026-06-01")

    assert rows[0] == [
        "Schedule a Support Barista 09:30-11:30",
        "Staffing",
        "College of Business (8:30 a.m.)",
        "2026-06-01",
    ]


def test_one_approval_authorises_exactly_one_write(state):
    approval.propose(state, TASKS)
    approval.approve(state)
    approval.consume(state, date_added="2026-06-01")

    assert approval.require_approval(state) is not None


def test_a_new_proposal_revokes_a_standing_approval(state):
    """Approving list A must not silently authorise writing list B."""
    approval.propose(state, TASKS)
    approval.approve(state)

    approval.propose(state, [{**TASKS[0], "task": "Something else entirely"}])

    assert approval.require_approval(state) is not None


def test_the_written_rows_are_the_shown_rows(state):
    """The model cannot substitute a different task list between proposal and write."""
    approval.propose(state, TASKS)
    shown = approval.pending_tasks(state)
    approval.approve(state)

    rows = approval.consume(state, date_added="2026-06-01")

    assert [row[0] for row in rows] == [task["task"] for task in shown]


def test_consuming_without_approval_raises_rather_than_writing(state):
    approval.propose(state, TASKS)

    with pytest.raises(approval.ApprovalError):
        approval.consume(state, date_added="2026-06-01")


# --- housekeeping -----------------------------------------------------------------


def test_task_text_is_stripped(state):
    approval.propose(state, [{**TASKS[0], "task": "  Add a cashier  "}])
    approval.approve(state)

    rows = approval.consume(state, date_added="2026-06-01")

    assert rows[0][0] == "Add a cashier"


def test_declining_clears_the_proposal(state):
    approval.propose(state, TASKS)
    approval.decline(state)

    assert approval.pending_tasks(state) == []
    assert approval.require_approval(state) is not None
