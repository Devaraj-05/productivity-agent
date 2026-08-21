"""Google Sheets access.

Every function takes an optional `service`, which is what makes this layer testable
without credentials: the tests pass a fake that records calls, and production passes
nothing and gets the real client.

Two details worth knowing:

* **Access is granted by sharing, not by IAM.** The service account reads the sheet
  because you shared the sheet with its email address, exactly as you would with a
  colleague. No Sheets role exists to grant in the project's IAM policy.
* **Appending is not updating.** `values().update()` writes at a fixed range and will
  overwrite whatever is there. TODO rows go in with `values().append()`, which finds the
  end of the table itself. Getting this wrong silently destroys the manager's earlier
  tasks, which is exactly the outcome the approval gate exists to prevent.
"""

from __future__ import annotations

from typing import Any, Sequence

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/cloud-platform",
]


def get_sheets_service() -> Any:
    """The Sheets v4 client, from Application Default Credentials.

    Locally, ADC needs the spreadsheets scope explicitly:
        gcloud auth application-default login --scopes=\\
          https://www.googleapis.com/auth/spreadsheets,\\
          https://www.googleapis.com/auth/cloud-platform
    """
    from google.auth import default
    from googleapiclient.discovery import build

    credentials, _ = default(scopes=SCOPES)
    return build("sheets", "v4", credentials=credentials, cache_discovery=False)


def _values(service: Any) -> Any:
    return service.spreadsheets().values()


def read_values(
    spreadsheet_id: str, range_name: str, service: Any | None = None
) -> list[list[str]]:
    """Read a range. Returns rows; an empty range gives an empty list, not None."""
    service = service or get_sheets_service()
    response = _values(service).get(spreadsheetId=spreadsheet_id, range=range_name).execute()
    return response.get("values", []) or []


def list_tab_titles(spreadsheet_id: str, service: Any | None = None) -> list[str]:
    """Every tab title in the spreadsheet."""
    service = service or get_sheets_service()
    meta = service.spreadsheets().get(spreadsheetId=spreadsheet_id).execute()
    return [sheet["properties"]["title"] for sheet in meta.get("sheets", [])]


def create_tab(spreadsheet_id: str, tab_name: str, service: Any | None = None) -> dict[str, Any]:
    """Create a tab if it is not already there. Idempotent by design.

    The agent is told to verify the tab before writing, and a manager may run the flow
    twice. Creating a duplicate tab, or failing on the second run, would both be worse
    than doing nothing.
    """
    service = service or get_sheets_service()
    if tab_name in list_tab_titles(spreadsheet_id, service=service):
        return {"status": "ok", "created": False, "message": f"Tab '{tab_name}' already exists."}

    service.spreadsheets().batchUpdate(
        spreadsheetId=spreadsheet_id,
        body={"requests": [{"addSheet": {"properties": {"title": tab_name}}}]},
    ).execute()
    return {"status": "ok", "created": True, "message": f"Created tab '{tab_name}'."}


def write_values(
    spreadsheet_id: str,
    range_name: str,
    values: Sequence[Sequence[str]],
    service: Any | None = None,
) -> dict[str, Any]:
    """Overwrite a specific range. Used for headers, never for task rows."""
    service = service or get_sheets_service()
    response = (
        _values(service)
        .update(
            spreadsheetId=spreadsheet_id,
            range=range_name,
            valueInputOption="USER_ENTERED",
            body={"values": [list(row) for row in values]},
        )
        .execute()
    )
    return {"status": "ok", "updated_range": response.get("updatedRange", range_name)}


def append_rows(
    spreadsheet_id: str,
    tab_name: str,
    rows: Sequence[Sequence[str]],
    service: Any | None = None,
) -> dict[str, Any]:
    """Add rows after the last row of the tab's existing data."""
    service = service or get_sheets_service()
    response = (
        _values(service)
        .append(
            spreadsheetId=spreadsheet_id,
            range=f"{tab_name}!A:D",
            valueInputOption="USER_ENTERED",
            insertDataOption="INSERT_ROWS",
            body={"values": [list(row) for row in rows]},
        )
        .execute()
    )
    updates = response.get("updates", {})
    return {
        "status": "ok",
        "appended_rows": updates.get("updatedRows", len(rows)),
        "updated_range": updates.get("updatedRange", f"{tab_name}!A:D"),
    }


def ensure_headers(
    spreadsheet_id: str,
    tab_name: str,
    headers: Sequence[str],
    service: Any | None = None,
) -> dict[str, Any]:
    """Put the header row in place if the tab is empty. Leaves existing data alone."""
    service = service or get_sheets_service()
    existing = read_values(spreadsheet_id, f"{tab_name}!A1:D1", service=service)
    if existing and any(cell.strip() for cell in existing[0]):
        return {"status": "ok", "written": False}

    write_values(spreadsheet_id, f"{tab_name}!A1", [list(headers)], service=service)
    return {"status": "ok", "written": True}


#: Sheets returns 403 for several unrelated reasons and the remedy differs for each.
#: Both the tool layer and scripts/probe_env.py classify errors through here, so the
#: agent and the pre-flight check can never disagree about what a failure means.
def diagnose(exc: Exception) -> tuple[str, str]:
    """Classify a Sheets API failure.

    Returns (cause, explanation). The explanation is written to be repeated to a
    non-technical person verbatim, because that is what the agent does with it.
    """
    detail = str(exc)
    lowered = detail.lower()

    if "insufficient authentication scopes" in lowered or "accesstokenscope" in lowered.replace("_", ""):
        return (
            "missing_scope",
            "the credentials this service is running with do not include permission to "
            "use Google Sheets",
        )
    if "serviceusage" in lowered:
        return (
            "missing_serviceusage_role",
            "this service's identity is not allowed to use the project's API quota",
        )
    if "404" in detail or "not found" in lowered:
        return (
            "not_found",
            "no spreadsheet exists with that id",
        )
    if "403" in detail or "permission" in lowered:
        return (
            "not_shared",
            "the spreadsheet has not been shared with this service's account",
        )
    return ("unknown", "the spreadsheet could not be read")
