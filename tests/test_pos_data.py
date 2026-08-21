"""The POS fixture the whole demo rests on.

The agent writes its own analysis in the sandbox — that is the point of the lab, and this
file does not second-guess it. What it does guard is that the *data* still contains the
cases the diagnostics playbook is written for. Edit a number in the CSV and the demo can
quietly stop demonstrating anything; these tests fail instead.

The finding worth knowing before you read the playbook: on this dataset the "add a
cashier" branch never fires. Every slot that breaches the 10-minute wait already has two
cashiers on, and each one coincides with a spike in drinks that take a barista time to
make. The bottleneck is always at the espresso machine, never at the till — which is
exactly the conclusion the manager is supposed to arrive at.
"""

from __future__ import annotations

import csv

import pytest

from coffee_mgr.config import DATA_DIR

COMPLEX_DRINKS = ("Cold_Brew", "Extra_Espresso", "Alt_Milk_Oz")
WAIT_THRESHOLD = 10

#: Ceremonies start at 8:30, 12:30 and 16:30; the rush lands about ninety minutes later.
POST_CEREMONY_HOURS = ("10:00:00", "14:00:00", "18:00:00")


@pytest.fixture(scope="module")
def rows() -> list[dict[str, str]]:
    with open(DATA_DIR / "pos_2025.csv", newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def _num(row: dict[str, str], column: str) -> int:
    return int(row[column])


def test_the_csv_has_the_columns_the_agent_is_told_to_expect(rows):
    assert set(rows[0]) == {
        "Day",
        "Time",
        "Drip_Coffee",
        "Cold_Brew",
        "Extra_Espresso",
        "Alt_Milk_Oz",
        "Pastries",
        "Cashiers_Working",
        "Wait_Time_Minutes",
    }


def test_both_graduation_days_are_covered(rows):
    assert {row["Day"] for row in rows} == {"Saturday", "Sunday"}
    assert len(rows) == 26


def test_there_are_bottlenecks_to_find(rows):
    """With no slot over the threshold the agent has nothing to diagnose and the demo
    ends in a shrug."""
    breaches = [row for row in rows if _num(row, "Wait_Time_Minutes") > WAIT_THRESHOLD]

    assert len(breaches) >= 3


def test_every_bottleneck_is_a_barista_bottleneck_not_a_cashier_one(rows):
    """The playbook's cashier branch requires Cashiers_Working < 2. On this data no slot
    over the wait threshold is understaffed at the till, so the correct diagnosis is
    always barista output. If this ever fails, the teaching point of the lab has changed.
    """
    breaches = [row for row in rows if _num(row, "Wait_Time_Minutes") > WAIT_THRESHOLD]

    assert all(_num(row, "Cashiers_Working") == 2 for row in breaches)


def test_the_worst_wait_coincides_with_a_complex_drink_spike(rows):
    """Sunday 18:00 is the sharpest case: a 16-minute wait, two cashiers already on, and
    the day's peak for both Cold Brew and Extra Espresso."""
    worst = max(rows, key=lambda row: _num(row, "Wait_Time_Minutes"))

    assert (worst["Day"], worst["Time"]) == ("Sunday", "18:00:00")
    assert _num(worst, "Wait_Time_Minutes") == 16
    assert _num(worst, "Cashiers_Working") == 2

    sunday = [row for row in rows if row["Day"] == "Sunday"]
    assert _num(worst, "Cold_Brew") == max(_num(row, "Cold_Brew") for row in sunday)
    assert _num(worst, "Extra_Espresso") == max(_num(row, "Extra_Espresso") for row in sunday)


@pytest.mark.parametrize("day", ["Saturday", "Sunday"])
@pytest.mark.parametrize("drink", COMPLEX_DRINKS)
def test_each_days_peaks_land_after_a_ceremony(rows, day, drink):
    """Every complex-drink peak falls in an hour that follows a ceremony by about ninety
    minutes. That correlation is the thing the agent is asked to discover, so it has to
    actually be in the data."""
    day_rows = [row for row in rows if row["Day"] == day]
    peak = max(day_rows, key=lambda row: _num(row, drink))

    assert peak["Time"] in POST_CEREMONY_HOURS
