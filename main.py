"""Cloud Run entry point: the page, the socket, and an HTTP fallback.

One manager, one conversation. `USER_ID` and `SESSION_ID` are constants because the
approval flag lives in session state and has to survive between "here is the schedule"
and "yes, add them" — including across the page's WebSocket reconnects. That only holds
because the service runs `--max-instances=1 --session-affinity`; with a second instance,
half the conversation would land somewhere that had never heard of the pending tasks.

It is the safe direction to fail in: a lost session forgets an approval, it never invents
one.
"""

from __future__ import annotations

import logging

import uvicorn
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, JSONResponse

from coffee_mgr.agent import ask, stream
from coffee_mgr.config import get_settings
from coffee_mgr.sandbox import sandbox_available
from coffee_mgr.ui import render_page

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

USER_ID = "manager"
SESSION_ID = "graduation-weekend"

app = FastAPI(title="Back of House — coffee shop manager assistant")


@app.on_event("startup")
def _announce_runtime() -> None:
    """Say once, in the logs, where model-generated code will actually run.

    The README claims the deployed service uses the Cloud Run sandbox. This is the line
    that lets you check rather than assume.
    """
    settings = get_settings()
    if sandbox_available():
        logger.info("Code execution: Cloud Run sandbox (%s)", "/usr/local/gcp/bin/sandbox")
    elif settings.allow_local_exec:
        logger.warning(
            "Code execution: THIS HOST, unsandboxed. COFFEE_ALLOW_LOCAL_EXEC is on."
        )
    else:
        logger.info("Code execution: disabled. No sandbox here and local execution is off.")
    logger.info("Model: %s  Sheet: %s", settings.model, settings.spreadsheet_id or "(unset)")


@app.get("/", response_class=HTMLResponse)
def index() -> HTMLResponse:
    return HTMLResponse(render_page())


@app.websocket("/ws")
async def chat_socket(websocket: WebSocket) -> None:
    """The live conversation.

    Events are forwarded as they arrive rather than batched into a final answer, so the
    manager sees a ticket the moment a sandbox command runs instead of watching a
    spinner through a multi-step analysis.
    """
    await websocket.accept()
    try:
        while True:
            payload = await websocket.receive_json()
            message = (payload or {}).get("message", "").strip()
            if not message:
                await websocket.send_json({"type": "done"})
                continue

            async for event in stream(message, USER_ID, SESSION_ID):
                await websocket.send_json(event)
            await websocket.send_json({"type": "done"})
    except WebSocketDisconnect:
        logger.info("Manager disconnected")
    except Exception:
        logger.exception("WebSocket turn failed")
        try:
            await websocket.send_json(
                {
                    "type": "error",
                    "text": "Something went wrong and I stopped. Nothing was written to your sheet.",
                }
            )
            await websocket.send_json({"type": "done"})
        except Exception:
            pass


@app.post("/chat")
async def chat(payload: dict) -> JSONResponse:
    """Plain HTTP fallback. Same agent, same session, no streaming."""
    message = (payload or {}).get("message", "").strip()
    if not message:
        return JSONResponse({"status": "error", "response": "Send a message."}, status_code=400)

    response = await ask(message, USER_ID, SESSION_ID)
    return JSONResponse({"status": "ok", "response": response})


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=get_settings().port)
