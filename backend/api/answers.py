"""Keeps answers until something in the database changes.

Every page asks for several figures and live pages ask again every few seconds, although most of the time nothing is new. As long as the
database is the same, the same question gets the same answer without calculating it again. Access is checked before, in backend/main.py."""
from __future__ import annotations

import re

from backend.database.session import data_version

# Only answers that follow from the database alone. Not from the present time, a running training or the state of the simulator.
LASTING = re.compile(r"/api/(settings|dashboard/summary|batches(/.+)?|predictions/(course|history)|anomalies(/summary|/control-chart)?|explain/[a-z-]+|analysis/[a-z-]+|models(/readiness)?|datasets(/versions)?)")
LIMIT = 24 * 1024 * 1024  # bytes in memory


class Answers:
    def __init__(self, app):
        self.app, self.version, self.kept, self.size = app, None, {}, 0

    def _clear(self, version: int | None) -> None:
        self.version, self.kept, self.size = version, {}, 0

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] != "GET" or not LASTING.fullmatch(scope["path"]) or (version := data_version()) is None:
            await self.app(scope, receive, send)
            return
        if version != self.version:
            self._clear(version)
        key = scope["path"], scope["query_string"]
        if known := self.kept.get(key):
            await send({"type": "http.response.start", "status": 200, "headers": list(known[0])})  # the outer layers add their own headers to this list
            await send({"type": "http.response.body", "body": known[1]})
            return
        status, headers, parts = 0, [], []

        async def listen(message):
            nonlocal status, headers
            if message["type"] == "http.response.start":
                status, headers = message["status"], list(message["headers"])
            else:
                parts.append(message.get("body", b""))
            await send(message)
        await self.app(scope, receive, listen)
        if status == 200 and version == self.version:  # otherwise the data changed while this was calculated
            body = b"".join(parts)
            if self.size + len(body) > LIMIT:
                self._clear(version)
            self.kept[key] = headers, body
            self.size += len(body)
