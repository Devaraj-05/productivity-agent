"""The system instruction.

Two kinds of clause are asserted here. The policy clauses matter because they are what
the lab is graded on. The *sandbox constraint* clauses matter because without them the
model writes code that cannot possibly run: it reaches for pandas in a box with no
network, or redirects into a read-only filesystem, and the run fails for reasons that
look like a broken tool.
"""

from __future__ import annotations

import pytest

from coffee_mgr.prompt import PERMISSION_QUESTION, build_instruction


@pytest.fixture(scope="module")
def instruction() -> str:
    return build_instruction()


@pytest.fixture(scope="module")
def lowered(instruction) -> str:
    return instruction.lower()


# --- the sandbox's real constraints ------------------------------------------------


def test_the_model_is_told_the_sandbox_has_no_network(lowered):
    assert "no network" in lowered or "network-denied" in lowered


def test_the_model_is_told_to_stay_in_the_standard_library(instruction):
    """A sandbox with no egress cannot pip install anything. Naming the modules it may
    use is more reliable than only naming what it may not."""
    assert "standard library" in instruction.lower()
    assert "csv" in instruction
    assert "pandas" in instruction  # named explicitly as unavailable


def test_the_model_is_told_pip_install_will_fail(lowered):
    assert "pip install" in lowered


def test_the_model_is_told_where_it_may_write(instruction):
    """The sandbox root is read-only; only /tmp is writable via the --write overlay."""
    assert "/tmp" in instruction


def test_the_model_is_told_to_carry_the_data_in(lowered):
    """The sandbox cannot reach the Sheets API, so the POS rows have to travel inside
    the command itself."""
    assert "heredoc" in lowered or "embed" in lowered


# --- the data the agent works from -------------------------------------------------


def test_the_pos_tab_is_named(instruction):
    assert "POS-2025" in instruction


def test_the_todo_tab_is_named(instruction):
    assert "TODO-2026" in instruction


def test_the_todo_columns_are_specified(instruction):
    for header in ("Task", "Category", "Ceremony", "Date_Added"):
        assert header in instruction


# --- the diagnostics playbook ------------------------------------------------------


def test_the_wait_time_threshold_is_stated(instruction):
    assert "Wait_Time_Minutes" in instruction
    assert "10" in instruction


def test_both_branches_of_the_playbook_are_present(lowered):
    assert "cashier" in lowered
    assert "support barista" in lowered


def test_the_complex_drinks_are_named(instruction):
    for drink in ("Cold Brew", "Extra Espresso", "Alt Milk"):
        assert drink in instruction


# --- human in the loop -------------------------------------------------------------


def test_the_permission_question_is_asked_verbatim(instruction):
    assert PERMISSION_QUESTION in instruction


def test_the_permission_question_names_the_todo_tab():
    assert "TODO-2026" in PERMISSION_QUESTION


def test_the_approval_tools_are_named(instruction):
    assert "propose_todo_tasks" in instruction
    assert "approve_pending_tasks" in instruction


def test_the_model_is_told_proposing_is_not_writing(lowered):
    assert "never" in lowered
    assert "permission" in lowered


def test_the_model_is_warned_that_writes_are_refused_without_approval(instruction):
    """The gate returns `approval_required`. Telling the model that up front turns a
    confusing refusal into an expected one."""
    assert "approval_required" in instruction


def test_a_decline_is_handled_as_explicitly_as_an_approval(lowered):
    assert "decline" in lowered or "says no" in lowered


# --- quality of the recommendations -------------------------------------------------


def test_the_model_must_ask_for_a_missing_schedule(lowered):
    """"It's the same as last year" is not a schedule. Without the times the agent
    cannot tie a rush to a ceremony, and it produced clock-time recommendations instead
    of ceremony-linked ones."""
    assert "ask for them" in lowered
    assert "same as last year" in lowered


def test_recommendations_must_differ_from_each_other(lowered):
    """Three tasks that all say "add a Support Barista" with different times are one
    recommendation written out three times."""
    assert "different action" in lowered


def test_inventory_actions_are_invited_not_just_staffing(instruction):
    assert "Inventory" in instruction
    assert "batched" in instruction or "prep-ahead" in instruction


# --- the analysis has to be computed, not asserted -----------------------------------


def test_the_script_must_parse_the_data_rather_than_restate_it(lowered):
    """A deployed run produced a script that hardcoded its findings as literals and
    printed them -- `data` was defined and never touched, `csv` imported and never used.
    Technically the numbers were printed. Nothing was computed."""
    assert "csv module" in lowered or "parse them with" in lowered
    assert "literals" in lowered


def test_the_rationalisation_is_named_explicitly(lowered):
    """Naming the specific dodge is what makes this instruction hold. "Do the arithmetic
    in the script" was already there, and the model satisfied it by printing arithmetic
    it had done itself."""
    assert "count as analysis" in lowered
    assert "print statement" in lowered


def test_the_script_must_report_what_it_examined(lowered):
    """A row count derived from the parsed data is the cheapest evidence that the script
    saw the whole table."""
    assert "number of rows it examined" in lowered


def test_the_model_is_told_to_retry_rather_than_proceed(lowered):
    assert "write a second one" in lowered


def test_no_placeholder_token_survives_into_the_instruction(instruction):
    """A renamed token that misses a call site would otherwise ship as literal
    __POS_TAB__ text in the model's system prompt."""
    assert "__" not in instruction
