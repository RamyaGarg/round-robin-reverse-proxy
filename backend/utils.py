import asyncio
import os
import time
import json
from typing import List, Callable, Any

# --- Pattern (iii): Real-time Broadcast Manager ---
class SSEManager:
    def __init__(self):
        self.queues: List[asyncio.Queue] = []

    async def subscribe(self):
        q = asyncio.Queue()
        self.queues.append(q)
        try:
            while True:
                data = await q.get()
                yield f"data: {json.dumps(data)}\n\n"
        finally:
            self.queues.remove(q)

    async def broadcast(self, message: dict):
        for q in self.queues:
            await q.put(message)

sse_manager = SSEManager()

# --- Pattern (ii): Exponential Backoff Retry ---
async def retry_with_backoff(
    func: Callable,
    max_retries: int = 3,
    initial_delay: float = 1.0,
    *args, **kwargs
) -> Any:
    delay = initial_delay
    for i in range(max_retries):
        try:
            return await func(*args, **kwargs)
        except Exception as e:
            if i == max_retries - 1:
                raise e
            print(f"RETRY LOG: Attempt {i+1} failed. Retrying in {delay}s...")
            await asyncio.sleep(delay)
            delay *= 2

# --- Pattern (iv): Efficient File Tailer ---
async def tail_file(file_path: str, last_n: int = 10):
    if not os.path.exists(file_path):
        with open(file_path, "w") as f:
            f.write(f"Log initialized at {time.ctime()}\n")

    with open(file_path, "r") as f:
        lines = f.readlines()
        for line in lines[-last_n:]:
            yield line.strip()

        f.seek(0, os.SEEK_END)
        while True:
            line = f.readline()
            if not line:
                await asyncio.sleep(0.5)
                continue
            yield line.strip()
