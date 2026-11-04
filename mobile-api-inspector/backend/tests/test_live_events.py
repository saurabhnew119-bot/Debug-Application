from __future__ import annotations

import asyncio

from app.websocket.manager import LiveFlowManager


class FakeWebSocket:
    def __init__(self) -> None:
        self.messages: list[dict[str, object]] = []

    async def send_json(self, message: dict[str, object]) -> None:
        self.messages.append(message)


def test_live_events_are_versioned_and_session_scoped() -> None:
    manager = LiveFlowManager()
    first = FakeWebSocket()
    other_session = FakeWebSocket()
    manager._clients[first] = 10
    manager._clients[other_session] = 11

    asyncio.run(manager.publish("flow.created", {"flow_id": "flow-1"}, 10))

    assert len(first.messages) == 1
    assert first.messages[0]["version"] == 1
    assert first.messages[0]["type"] == "flow.created"
    assert first.messages[0]["data"] == {"flow_id": "flow-1"}
    assert other_session.messages == []
