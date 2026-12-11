"""Simulator channel: WhatsApp Cloud API webhook format in, WebSocket push out."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from fastapi import WebSocket

from app.channels import IncomingMessage


class ConnectionManager:
    """Open chat windows per phone number."""

    def __init__(self) -> None:
        self.sockets: dict[str, set[WebSocket]] = defaultdict(set)

    async def connect(self, phone: str, ws: WebSocket) -> None:
        await ws.accept()
        self.sockets[phone].add(ws)

    def disconnect(self, phone: str, ws: WebSocket) -> None:
        self.sockets[phone].discard(ws)

    async def push(self, phone: str, message: dict[str, Any]) -> None:
        for ws in list(self.sockets.get(phone, ())):
            try:
                await ws.send_json(message)
            except Exception:  # closed tab
                self.disconnect(phone, ws)


manager = ConnectionManager()


class SimulatorAdapter:
    name = "simulator"

    def parse(self, payload: dict[str, Any]) -> list[IncomingMessage]:
        """entry[].changes[].value.messages[] with type 'text' (status updates are ignored)."""
        found = []
        for entry in payload.get("entry", []):
            for change in entry.get("changes", []):
                for msg in change.get("value", {}).get("messages", []):
                    body = (msg.get("text") or {}).get("body", "").strip()
                    if msg.get("type", "text") == "text" and body and msg.get("from") and msg.get("id"):
                        found.append(IncomingMessage(phone=msg["from"], external_id=msg["id"], text=body[:2000]))
        return found

    async def send(self, phone: str, message: dict[str, Any]) -> None:
        await manager.push(phone, message)


def make_payload(phone: str, text: str, message_id: str, timestamp: int) -> dict[str, Any]:
    """Build a WhatsApp-format payload (used by the CLI and tests)."""
    return {"object": "whatsapp_business_account", "entry": [{"changes": [{"value": {
        "messaging_product": "whatsapp",
        "messages": [{"from": phone, "id": message_id, "timestamp": str(timestamp),
                      "type": "text", "text": {"body": text}}]}, "field": "messages"}]}]}
