"""The agent, and the one function the web layer needs.

`stream()` yields typed events as the turn happens — tool calls, tool results, then text
— rather than returning only the final answer. That is what lets the UI print a ticket
the moment a sandbox command runs, instead of leaving the manager watching a spinner
through a multi-step analysis.

That is a small deviation from the codelab, which wraps the synchronous `Runner.run` in
`asyncio.to_thread`. It is the same Runner either way; `run_async` simply does not need a
thread to get events out while the turn is still in progress.

Session state carries the approval flag, so it has to survive between the manager's
"here's the schedule" and their "yes". `InMemorySessionService` does that for a single
instance, which is why the service is deployed `--max-instances=1 --session-affinity`.
Restart the service and a pending approval is forgotten — the safe direction to fail in.
"""

from __future__ import annotations

import logging
from functools import lru_cache
from typing import Any, AsyncIterator

from google.adk import Runner
from google.adk.agents import LlmAgent
from google.adk.apps import App
from google.adk.sessions import InMemorySessionService
from google.adk.tools import FunctionTool
from google.genai import types

from .config import get_settings
from .prompt import build_instruction
from .tools import ALL_TOOLS

logger = logging.getLogger(__name__)

APP_NAME = "coffee_mgr_agent"

DESCRIPTION = (
    "ADK agent capable of executing shell commands and managing Google Spreadsheets."
)


def build_agent() -> LlmAgent:
    """The root agent. `root_agent` is also exported for ADK's own tooling."""
    settings = get_settings()
    return LlmAgent(
        name="secure_coding_assistant",
        model=settings.model,
        description=DESCRIPTION,
        instruction=build_instruction(),
        tools=[FunctionTool(func) for func in ALL_TOOLS],
    )


@lru_cache(maxsize=1)
def get_runner() -> Runner:
    """One Runner for the process, sharing one in-memory session store."""
    agent = build_agent()
    return Runner(
        app=App(name=APP_NAME, root_agent=agent),
        session_service=InMemorySessionService(),
        # The manager never creates a session explicitly; the first message opens one.
        auto_create_session=True,
    )


async def stream(message: str, user_id: str, session_id: str) -> AsyncIterator[dict[str, Any]]:
    """Run one turn, yielding events as they happen.

    Event shapes:
        {"type": "tool_call",   "name": str, "args": dict}
        {"type": "tool_result", "name": str, "status": str}
        {"type": "text",        "text": str}
        {"type": "error",       "text": str}
    """
    runner = get_runner()
    content = types.Content(role="user", parts=[types.Part(text=message)])

    try:
        async for event in runner.run_async(
            user_id=user_id, session_id=session_id, new_message=content
        ):
            for part in (event.content.parts if event.content else []) or []:
                if part.function_call:
                    yield {
                        "type": "tool_call",
                        "name": part.function_call.name,
                        "args": dict(part.function_call.args or {}),
                    }
                elif part.function_response:
                    response = part.function_response.response
                    status = (
                        response.get("status") if isinstance(response, dict) else "ok"
                    )
                    yield {
                        "type": "tool_result",
                        "name": part.function_response.name,
                        "status": status or "ok",
                    }
                elif part.text:
                    yield {"type": "text", "text": part.text}
    except Exception as exc:  # a dead turn must still say something to the manager
        logger.exception("Agent turn failed")
        yield {
            "type": "error",
            "text": (
                "Something went wrong on my side and I stopped. Nothing was written to "
                f"your sheet. ({exc})"
            ),
        }


async def ask(message: str, user_id: str, session_id: str) -> str:
    """Run one turn and return just the reply text. Used by the HTTP fallback."""
    chunks: list[str] = []
    async for event in stream(message, user_id, session_id):
        if event["type"] in {"text", "error"}:
            chunks.append(event["text"])
    return "".join(chunks).strip()
