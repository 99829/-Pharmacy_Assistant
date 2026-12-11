"""Channels: how messages arrive and how replies leave (simulator now, WhatsApp later).

The agent never knows which channel it is talking to.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol


@dataclass(frozen=True)
class IncomingMessage:
    phone: str
    external_id: str
    text: str


class ChannelAdapter(Protocol):
    name: str

    def parse(self, payload: dict[str, Any]) -> list[IncomingMessage]: ...

    async def send(self, phone: str, message: dict[str, Any]) -> None: ...
