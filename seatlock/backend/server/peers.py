"""Server-to-server messaging over async httpx.

Every message is stamped with the sender's Lamport time (tick before send) and the
receiver's reply carries its clock so the sender can update() on receipt. A timeout or
connection error raises `PeerUnavailable`; heartbeats use this to detect crashes.
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

import httpx

from common import config

if TYPE_CHECKING:
    from .node import Node


class PeerUnavailable(Exception):
    """The peer did not answer in time (crashed, partitioned or overloaded)."""


class PeerClient:
    def __init__(self, node: "Node") -> None:
        self.node = node
        self.client = httpx.AsyncClient(
            timeout=config.PEER_TIMEOUT,
            limits=httpx.Limits(max_connections=200, max_keepalive_connections=50),
        )
        self.sent = 0

    def _url(self, sid: int, path: str) -> str:
        return config.SERVERS[sid] + path

    def _absorb(self, data: Any, sid: int, path: str) -> Any:
        if isinstance(data, dict) and isinstance(data.get("ts"), int):
            kind = path.strip("/").upper()
            self.node.clock.update(data["ts"], f"received reply to {kind} from S{sid}", peer=sid, kind=kind)
        return data

    async def post(self, sid: int, path: str, payload: dict | None = None, *,
                   timeout: float | None = None, stamp: bool = True) -> dict:
        body = dict(payload or {})
        body.setdefault("sender", self.node.id)
        if stamp:
            if "ts" not in body:
                kind = path.strip("/").upper()
                seat = str(body["resource"]).split(":", 1)[-1] if body.get("resource") else None
                body["ts"] = self.node.clock.tick(f"sent {kind}{' ' + seat if seat else ''} to S{sid}",
                                                  op="send", peer=sid, kind=kind, seat=seat)
        try:
            r = await self.client.post(self._url(sid, path), json=body,
                                       timeout=timeout or config.PEER_TIMEOUT)
        except httpx.HTTPError as e:
            raise PeerUnavailable(f"S{sid} {path}: {type(e).__name__}") from e
        self.sent += 1
        if r.status_code >= 500:
            raise PeerUnavailable(f"S{sid} {path}: HTTP {r.status_code}")
        self.node.note_contact(sid)
        return self._absorb(r.json(), sid, path)

    async def get(self, sid: int, path: str, params: dict | None = None, *,
                  timeout: float | None = None) -> Any:
        try:
            r = await self.client.get(self._url(sid, path), params=params,
                                      timeout=timeout or config.PEER_TIMEOUT)
        except httpx.HTTPError as e:
            raise PeerUnavailable(f"S{sid} {path}: {type(e).__name__}") from e
        self.sent += 1
        if r.status_code >= 500:
            raise PeerUnavailable(f"S{sid} {path}: HTTP {r.status_code}")
        self.node.note_contact(sid)
        return self._absorb(r.json(), sid, path)

    async def close(self) -> None:
        await self.client.aclose()
