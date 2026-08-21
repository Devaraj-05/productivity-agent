"""The Sheets layer, against a fake client.

The one behaviour worth guarding hardest: task rows are **appended**, never written to a
fixed range. `values().update()` at `TODO-2026!A2` would silently overwrite whatever the
manager already had there — destroying data is a far worse failure than refusing to write
it, and it would happen without an error.
"""

from __future__ import annotations

import pytest

from coffee_mgr import sheets

HEADERS = ("Task", "Category", "Ceremony", "Date_Added")
ROWS = [["Add a Support Barista", "Staffing", "College of Business", "2026-06-01"]]


class _Call:
    def __init__(self, log, name, kwargs, response):
        self._log, self._name, self._kwargs, self._response = log, name, kwargs, response

    def execute(self):
        self._log.append((self._name, self._kwargs))
        return self._response


class FakeSheets:
    """Records every API call and returns canned responses."""

    def __init__(self, tabs=("POS-2025",), values_response=None):
        self.calls: list[tuple[str, dict]] = []
        self._tabs = list(tabs)
        self._values_response = values_response or {}

    # -- plumbing that mirrors the googleapiclient builder shape
    def spreadsheets(self):
        return self

    def values(self):
        return self

    def get(self, **kwargs):
        if "range" in kwargs:
            return _Call(self.calls, "values.get", kwargs, self._values_response)
        return _Call(
            self.calls,
            "spreadsheets.get",
            kwargs,
            {"sheets": [{"properties": {"title": t}} for t in self._tabs]},
        )

    def update(self, **kwargs):
        return _Call(self.calls, "values.update", kwargs, {"updatedRange": "X!A1"})

    def append(self, **kwargs):
        # Report back the number of rows actually handed over, the way the real API does.
        # Returning a constant here let a bug through once: production started trusting
        # the API's count instead of len(rows), and the fake happily claimed 1 row for
        # every call regardless.
        rows = kwargs.get("body", {}).get("values", [])
        return _Call(
            self.calls,
            "values.append",
            kwargs,
            {
                "updates": {
                    "updatedRows": len(rows),
                    "updatedRange": f"TODO-2026!A2:D{1 + len(rows)}",
                }
            },
        )

    def batchUpdate(self, **kwargs):  # noqa: N802 - matches the Google client's name
        return _Call(self.calls, "batchUpdate", kwargs, {})

    def names(self) -> list[str]:
        return [name for name, _ in self.calls]


@pytest.fixture
def api():
    return FakeSheets()


# --- reading ----------------------------------------------------------------------


def test_reading_returns_the_rows():
    api = FakeSheets(values_response={"values": [["Day", "Time"], ["Saturday", "07:00:00"]]})

    rows = sheets.read_values("sheet-id", "POS-2025!A:I", service=api)

    assert rows[1] == ["Saturday", "07:00:00"]


def test_an_empty_range_reads_as_an_empty_list(api):
    """The Sheets API omits `values` entirely for a blank range; returning None here
    would turn a normal empty tab into an AttributeError further up."""
    assert sheets.read_values("sheet-id", "TODO-2026!A1:D1", service=api) == []


# --- creating the tab -------------------------------------------------------------


def test_creating_an_existing_tab_changes_nothing():
    api = FakeSheets(tabs=("POS-2025", "TODO-2026"))

    result = sheets.create_tab("sheet-id", "TODO-2026", service=api)

    assert result["created"] is False
    assert "batchUpdate" not in api.names()


def test_creating_a_missing_tab_adds_it(api):
    result = sheets.create_tab("sheet-id", "TODO-2026", service=api)

    assert result["created"] is True
    _, kwargs = next(call for call in api.calls if call[0] == "batchUpdate")
    assert kwargs["body"]["requests"][0]["addSheet"]["properties"]["title"] == "TODO-2026"


# --- writing ----------------------------------------------------------------------


def test_task_rows_are_appended_never_written_to_a_fixed_range(api):
    """A fixed-range update would overwrite the manager's existing tasks."""
    sheets.append_rows("sheet-id", "TODO-2026", ROWS, service=api)

    assert "values.append" in api.names()
    assert "values.update" not in api.names()


def test_appending_inserts_rows_rather_than_overwriting(api):
    sheets.append_rows("sheet-id", "TODO-2026", ROWS, service=api)

    _, kwargs = next(call for call in api.calls if call[0] == "values.append")
    assert kwargs["insertDataOption"] == "INSERT_ROWS"
    assert kwargs["valueInputOption"] == "USER_ENTERED"
    assert kwargs["body"]["values"] == ROWS


def test_headers_are_written_when_the_tab_is_empty(api):
    result = sheets.ensure_headers("sheet-id", "TODO-2026", HEADERS, service=api)

    assert result["written"] is True
    _, kwargs = next(call for call in api.calls if call[0] == "values.update")
    assert kwargs["body"]["values"] == [list(HEADERS)]


def test_existing_headers_are_left_alone():
    api = FakeSheets(values_response={"values": [list(HEADERS)]})

    result = sheets.ensure_headers("sheet-id", "TODO-2026", HEADERS, service=api)

    assert result["written"] is False
    assert "values.update" not in api.names()
