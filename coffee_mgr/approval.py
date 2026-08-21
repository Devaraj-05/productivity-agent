"""The approval gate: what makes "nothing is written without permission" true.

The system instruction also says it, but an instruction is a request. A model having a
confused turn, or a manager saying something that merely *reads* as assent, is enough to
get a sheet written. So the promise lives here instead, as a small state machine the
write tools must pass through:

    propose(tasks)  ->  the manager sees exactly these rows
    approve()       ->  authorises writing exactly those rows, once
    consume()       ->  hands them over and immediately revokes the authorisation

Three properties fall out of that shape, and each is asserted in `tests/test_approval.py`:

* **A proposal is not an approval.** Showing a task list authorises nothing.
* **What is written is what was shown.** The rows come from the stored proposal, so the
  model cannot substitute a different list between asking and writing.
* **One yes buys one write.** The flag is cleared on use, and a fresh proposal revokes
  any approval still standing.

This is the same move as BrewBuddy refusing an allergen conflict inside `add_to_cart`,
and RouteScout never declaring `execute_sql` to its model at all: put the guarantee
somewhere the model cannot talk its way around.
"""

from __future__ import annotations

from typing import Any, MutableMapping

#: Session-state keys. Namespaced so they cannot collide with anything ADK stores.
PENDING_KEY = "todo_pending_tasks"
APPROVED_KEY = "todo_write_approved"

#: Every proposed task needs all three, because the TODO tab has a column for each.
REQUIRED_FIELDS = ("task", "category", "ceremony")


class ApprovalError(RuntimeError):
    """Raised when code tries to consume an approval that was never granted.

    Callers are expected to check `require_approval` first; reaching this means a bug in
    the tool layer rather than a model mistake, so it raises instead of returning a
    refusal the model would have to interpret.
    """


def pending_tasks(state: MutableMapping[str, Any]) -> list[dict[str, str]]:
    """The tasks currently awaiting a decision. Empty when there is nothing pending."""
    return list(state.get(PENDING_KEY) or [])


def propose(state: MutableMapping[str, Any], tasks: Any) -> dict[str, Any]:
    """Record the tasks the manager is about to be shown.

    Any approval still standing is revoked: approving one list must never authorise
    writing a different one.
    """
    if not isinstance(tasks, (list, tuple)) or not tasks:
        return {
            "status": "error",
            "message": "Propose at least one task before asking the manager for permission.",
        }

    cleaned: list[dict[str, str]] = []
    for index, task in enumerate(tasks, start=1):
        if not isinstance(task, dict):
            return {
                "status": "error",
                "message": f"Task {index} is not an object with task, category and ceremony.",
            }
        for field in REQUIRED_FIELDS:
            if not str(task.get(field, "")).strip():
                return {
                    "status": "error",
                    "message": f"Task {index} is missing {field}.",
                }
        cleaned.append({field: str(task[field]).strip() for field in REQUIRED_FIELDS})

    state[PENDING_KEY] = cleaned
    state[APPROVED_KEY] = False
    return {
        "status": "ok",
        "pending_count": len(cleaned),
        "tasks": cleaned,
        "message": (
            "Tasks recorded but NOT written. Show them to the manager and ask permission "
            "before calling any spreadsheet write tool."
        ),
    }


def approve(state: MutableMapping[str, Any]) -> dict[str, Any]:
    """Authorise writing the pending tasks. Valid only after `propose`."""
    tasks = pending_tasks(state)
    if not tasks:
        return {
            "status": "error",
            "message": (
                "There is nothing pending to approve. Call propose_todo_tasks first, show "
                "the manager the list, and only then ask for permission."
            ),
        }

    state[APPROVED_KEY] = True
    return {
        "status": "ok",
        "approved_count": len(tasks),
        "message": f"Approved. {len(tasks)} task(s) may now be written, once.",
    }


def decline(state: MutableMapping[str, Any]) -> dict[str, Any]:
    """The manager said no. Drop the proposal so a later yes cannot resurrect it."""
    count = len(pending_tasks(state))
    state[PENDING_KEY] = []
    state[APPROVED_KEY] = False
    return {
        "status": "ok",
        "discarded_count": count,
        "message": "Nothing was written. The proposed tasks have been discarded.",
    }


def require_approval(state: MutableMapping[str, Any]) -> dict[str, Any] | None:
    """Return a refusal payload if writing is not authorised, or None if it is.

    Write tools call this first and return whatever it gives back.
    """
    if state.get(APPROVED_KEY):
        return None
    return {
        "status": "approval_required",
        "message": (
            "Nothing was written. You do not have the manager's permission yet. Show the "
            "proposed tasks and ask for permission explicitly; call approve_pending_tasks "
            "only after they say yes."
        ),
    }


def consume(state: MutableMapping[str, Any], date_added: str) -> list[list[str]]:
    """Hand over the approved rows and immediately revoke the approval.

    Returns rows in the TODO tab's column order: Task, Category, Ceremony, Date_Added.
    """
    if require_approval(state) is not None:
        raise ApprovalError(
            "consume() called without an approval. Check require_approval() first."
        )

    tasks = pending_tasks(state)
    rows = [[t["task"], t["category"], t["ceremony"], date_added] for t in tasks]

    # Revoked on use: one yes authorises one write, not a standing permission.
    state[PENDING_KEY] = []
    state[APPROVED_KEY] = False
    return rows
