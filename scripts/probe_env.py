"""Prove the environment before demoing on it.

    python scripts/probe_env.py

Three checks. Each one fails in a way that looks like something else if you find out
during the demo instead of before it.

1. **The sheet is reachable.** Access comes from sharing the spreadsheet with your
   identity, not from an IAM role, so this fails silently in a way no `gcloud` command
   will warn you about.
2. **The model can complete a whole tool-using turn.** Not "can it reply" — the round
   trip, through a real ADK Runner, with a tool that returns a value the model then has
   to read back. On the previous lab a probe that only checked the outbound half passed
   while the agent was thoroughly broken, because the failure was in the return path.
3. **Code execution is possible at all.** Reports which mode you are in rather than
   assuming, since off Cloud Run the honest answer is usually "none".
"""

from __future__ import annotations

import asyncio
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from google.adk.agents import LlmAgent
from google.adk.runners import InMemoryRunner
from google.adk.tools import FunctionTool
from google.genai import types

from coffee_mgr import sandbox, sheets
from coffee_mgr.config import get_settings

#: A value the model cannot plausibly invent. If it comes back in the answer, the tool
#: call went out, the result came back, and the model read it.
SENTINEL = 6491


def pastries_sold(hour: str) -> dict:
    """Return how many pastries were sold in a given hour.

    Args:
        hour: An hour like "10:00".
    """
    return {"hour": hour, "pastries": SENTINEL}


def _verdict(name: str, ok: bool, detail: str) -> bool:
    print(f"\n[{'PASS' if ok else 'FAIL'}] {name}\n       {detail}")
    return ok


# --- 1. the sheet -----------------------------------------------------------------


def _diagnose_sheet_error(exc: Exception, settings) -> str:
    """Say which 403 this actually is.

    Three unrelated failures all surface as a 403 from the Sheets API, and the fix for
    each has nothing to do with the other two. An earlier version of this probe printed
    one generic "share the sheet" hint for all of them, which sent the reader off to
    re-check something that was never broken while the real cause — a missing
    serviceusage role — went unmentioned.
    """
    detail = str(exc)
    head = f"{type(exc).__name__}: {detail[:260]}"

    if "serviceusage" in detail.lower():
        return (
            f"{head}\n"
            "       This is NOT a sharing problem. The identity cannot use this project's\n"
            "       API quota. Grant it:\n"
            f"         gcloud projects add-iam-policy-binding {settings.project} \\\n"
            '           --member="serviceAccount:<your-agent-sa>" \\\n'
            '           --role="roles/serviceusage.serviceUsageConsumer" --condition=None'
        )

    if "scope" in detail.lower():
        return (
            f"{head}\n"
            "       ADC is missing the spreadsheets scope. gcloud's own OAuth client is\n"
            "       blocked from requesting it, so impersonate the service account:\n"
            "         gcloud auth application-default login \\\n"
            "           --impersonate-service-account=<your-agent-sa> \\\n"
            "           --scopes=https://www.googleapis.com/auth/spreadsheets,"
            "https://www.googleapis.com/auth/cloud-platform"
        )

    if "404" in detail or "not found" in detail.lower():
        return f"{head}\n       Check SPREADSHEET_ID is the id from the URL, not the whole URL."

    return (
        f"{head}\n"
        "       Most likely the sheet is not shared with the identity you are running as.\n"
        "       Open the sheet, click Share, and add that account as an Editor."
    )


def check_sheet(settings) -> bool:
    try:
        spreadsheet_id = settings.require_spreadsheet_id()
    except Exception as exc:
        return _verdict("Google Sheet", False, str(exc))

    try:
        tabs = sheets.list_tab_titles(spreadsheet_id)
    except Exception as exc:
        return _verdict("Google Sheet", False, _diagnose_sheet_error(exc, settings))

    print(f"       tabs: {', '.join(tabs)}")
    if settings.pos_tab not in tabs:
        return _verdict(
            "Google Sheet",
            False,
            f"No '{settings.pos_tab}' tab. Paste data/pos_2025.csv into a tab with that name.",
        )

    rows = sheets.read_values(spreadsheet_id, f"{settings.pos_tab}!A:I")
    if len(rows) < 27:
        return _verdict(
            "Google Sheet",
            False,
            f"'{settings.pos_tab}' has {len(rows)} rows; expected 27 (header + 26).",
        )

    return _verdict("Google Sheet", True, f"'{settings.pos_tab}' readable, {len(rows)} rows")


# --- 2. the model ------------------------------------------------------------------


async def _one_turn() -> tuple[str, list[str]]:
    settings = get_settings()
    agent = LlmAgent(
        name="probe",
        model=settings.model,
        instruction=(
            "Answer using the pastries_sold tool. Always call it first, then state the "
            "number it returned."
        ),
        tools=[FunctionTool(pastries_sold)],
    )
    runner = InMemoryRunner(agent=agent, app_name="probe")
    session = await runner.session_service.create_session(app_name="probe", user_id="probe")

    called: list[str] = []
    reply = ""
    async for event in runner.run_async(
        user_id="probe",
        session_id=session.id,
        new_message=types.Content(
            role="user",
            parts=[types.Part(text="How many pastries did we sell at 10:00?")],
        ),
    ):
        for part in (event.content.parts if event.content else []) or []:
            if part.function_call:
                called.append(part.function_call.name)
            if part.text:
                reply += part.text
    return reply, called


def check_model(settings) -> bool:
    print(f"\n-- probing {settings.model} through a full ADK turn")
    try:
        reply, called = asyncio.run(_one_turn())
    except Exception as exc:
        detail = str(exc)
        hint = ""
        if "only available via global endpoint" in detail:
            hint = "\n       Set GOOGLE_CLOUD_LOCATION=global."
        elif "PERMISSION_DENIED" in detail or "403" in detail:
            hint = "\n       The identity needs roles/aiplatform.user."
        return _verdict("Model tool calling", False, f"{type(exc).__name__}: {detail[:300]}{hint}")

    if not called:
        return _verdict(
            "Model tool calling",
            False,
            f"Replied in prose without calling the tool: {reply[:160]}",
        )

    # Compare with separators stripped: a model that writes "6,491" got it right.
    if str(SENTINEL) not in re.sub(r"[,\s_]", "", reply):
        return _verdict(
            "Model tool calling",
            False,
            f"Called {called}, but the result never reached the answer.\n"
            f"       Expected {SENTINEL} in: {reply[:160]}",
        )

    return _verdict(
        "Model tool calling", True, f"full round trip: called {called[0]}, read {SENTINEL} back"
    )


# --- 3. code execution --------------------------------------------------------------


def check_execution(settings) -> bool:
    if sandbox.sandbox_available():
        result = sandbox.execute("python3 -c \"import csv, statistics; print('sandbox ok')\"")
        if result["status"] != "ok":
            return _verdict(
                "Code execution",
                False,
                f"The sandbox binary is present but a stdlib command failed: {result['stderr'][:200]}",
            )
        return _verdict("Code execution", True, "Cloud Run sandbox, stdlib available")

    if not settings.allow_local_exec:
        return _verdict(
            "Code execution",
            False,
            "No Cloud Run sandbox here and local execution is off, so the agent cannot\n"
            "       run its analysis. This is expected off Cloud Run. For local development\n"
            "       set COFFEE_ALLOW_LOCAL_EXEC=1, understanding that it runs\n"
            "       agent-supplied commands with your own privileges.",
        )

    result = sandbox.execute(f'"{sys.executable}" -c "print(1)"')
    return _verdict(
        "Code execution",
        result["status"] == "ok",
        "Running UNSANDBOXED on this host (COFFEE_ALLOW_LOCAL_EXEC=1). Fine for local\n"
        "       development, never for anything you would not run yourself.",
    )


def main() -> None:
    settings = get_settings()
    print(f"project: {settings.project or '(unset)'}   model: {settings.model}")
    print(f"location: {settings.location}   sheet: {settings.spreadsheet_id or '(unset)'}")

    results = [check_sheet(settings), check_model(settings), check_execution(settings)]

    print("\n" + "=" * 70)
    if all(results):
        print("All three checks passed. Demo on this.")
    else:
        print("Not ready. Fix the FAILs above before demoing.")
        sys.exit(1)


if __name__ == "__main__":
    main()
