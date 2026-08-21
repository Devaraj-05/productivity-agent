"""The FastAPI layer, with the agent stubbed out.

Until this file existed the WebSocket was the only part of the system with no test at
all — and it is the path every real message takes. The agent itself is replaced with a
scripted event stream, so these tests are about the plumbing: does a message get in, do
events come back in the shape the page expects, and does a failing turn still close the
turn instead of leaving the page waiting forever.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import main


@pytest.fixture
def client() -> TestClient:
    return TestClient(main.app)


def _scripted(events):
    """Replace the agent with a fixed sequence of events."""

    async def stream(message, user_id, session_id):
        for event in events:
            yield event

    return stream


# --- the page ---------------------------------------------------------------------


def test_the_page_is_served(client):
    response = client.get("/")

    assert response.status_code == 200
    assert "Back of" in response.text


# --- the socket -------------------------------------------------------------------


def test_a_message_comes_back_as_events(client, monkeypatch):
    monkeypatch.setattr(
        main, "stream", _scripted([{"type": "text", "text": "Three windows exceeded 10 minutes."}])
    )

    with client.websocket_connect("/ws") as socket:
        socket.send_json({"message": "how did last year look?"})
        first = socket.receive_json()
        done = socket.receive_json()

    assert first == {"type": "text", "text": "Three windows exceeded 10 minutes."}
    assert done == {"type": "done"}


def test_tool_activity_reaches_the_page(client, monkeypatch):
    """The ticket and the docket are both rendered from these events, so their shape is
    part of the contract between the server and the page."""
    monkeypatch.setattr(
        main,
        "stream",
        _scripted(
            [
                {"type": "tool_call", "name": "execute_sandbox_command", "args": {"command": "ls"}},
                {"type": "tool_result", "name": "execute_sandbox_command", "status": "ok"},
                {"type": "text", "text": "done"},
            ]
        ),
    )

    with client.websocket_connect("/ws") as socket:
        socket.send_json({"message": "go"})
        events = [socket.receive_json() for _ in range(4)]

    assert [e["type"] for e in events] == ["tool_call", "tool_result", "text", "done"]
    assert events[0]["args"]["command"] == "ls"


def test_every_turn_is_closed_even_when_it_produces_nothing(client, monkeypatch):
    """The page disables its send button until `done` arrives. A turn that never closes
    leaves the manager unable to type again."""
    monkeypatch.setattr(main, "stream", _scripted([]))

    with client.websocket_connect("/ws") as socket:
        socket.send_json({"message": "go"})

        assert socket.receive_json() == {"type": "done"}


def test_an_empty_message_is_ignored_but_still_closes_the_turn(client):
    with client.websocket_connect("/ws") as socket:
        socket.send_json({"message": "   "})

        assert socket.receive_json() == {"type": "done"}


def test_a_failing_turn_says_nothing_was_written(client, monkeypatch):
    """A crash must not leave the manager wondering whether their sheet was touched."""

    async def explode(message, user_id, session_id):
        raise RuntimeError("model unavailable")
        yield  # pragma: no cover - makes this an async generator

    monkeypatch.setattr(main, "stream", explode)

    with client.websocket_connect("/ws") as socket:
        socket.send_json({"message": "go"})
        error = socket.receive_json()
        done = socket.receive_json()

    assert error["type"] == "error"
    assert "nothing was written" in error["text"].lower()
    assert done == {"type": "done"}


def test_the_socket_stays_open_for_a_second_message(client, monkeypatch):
    """The approval flow needs it: the manager's "yes" is a second turn on the same
    connection, and the pending approval only exists in that session's state."""
    monkeypatch.setattr(main, "stream", _scripted([{"type": "text", "text": "ok"}]))

    with client.websocket_connect("/ws") as socket:
        socket.send_json({"message": "first"})
        socket.receive_json()
        socket.receive_json()

        socket.send_json({"message": "second"})

        assert socket.receive_json()["text"] == "ok"


# --- the HTTP fallback ------------------------------------------------------------


def test_the_http_fallback_returns_the_reply(client, monkeypatch):
    async def ask(message, user_id, session_id):
        return "Three windows exceeded 10 minutes."

    monkeypatch.setattr(main, "ask", ask)

    response = client.post("/chat", json={"message": "how did last year look?"})

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "response": "Three windows exceeded 10 minutes."}


def test_the_http_fallback_rejects_an_empty_message(client):
    response = client.post("/chat", json={"message": ""})

    assert response.status_code == 400
    assert response.json()["status"] == "error"
