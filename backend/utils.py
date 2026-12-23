"""SSE manager with Last-Event-ID replay support."""
import asyncio
import json
from typing import List, Optional
from collections import deque

from starlette.requests import Request


class SSEManager:
    """Broadcasts events to live SSE subscribers.

    Keeps a small ring buffer of recent events so a reconnecting client
    can resume from its Last-Event-ID instead of losing the gap.
    """

    def __init__(self, replay_size: int = 200):
        self.queues: List[asyncio.Queue] = []
        self.replay: deque = deque(maxlen=replay_size)
        self.lock = asyncio.Lock()

    async def subscribe(self, request: Request):
        last_id: Optional[str] = request.headers.get("last-event-id")
        q = asyncio.Queue()
        async with self.lock:
            self.queues.append(q)
            replayed = []
            if last_id is not None:
                try:
                    cutoff = int(last_id)
                    replayed = [e for e in self.replay if e.get("id", 0) > cutoff]
                except ValueError:
                    replayed = []
            else:
                replayed = list(self.replay)[-50:]
        try:
            for event in replayed:
                yield self._format(event)
            while True:
                data = await q.get()
                yield self._format(data)
        finally:
            async with self.lock:
                if q in self.queues:
                    self.queues.remove(q)

    @staticmethod
    def _format(event: dict) -> str:
        eid = event.get("id")
        payload = json.dumps(event, default=str)
        line = f"id: {eid}\n" if eid is not None else ""
        return f"{line}data: {payload}\n\n"

    async def broadcast(self, message: dict):
        self.replay.append(message)
        queues = list(self.queues)
        for q in queues:
            q.put_nowait(message)


sse_manager = SSEManager()
