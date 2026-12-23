"""Core proxy engine: pool store, round-robin cursor, failover, forwarding."""
import asyncio
import json
import time
import uuid
from collections import deque
from typing import Dict, List, Optional

import httpx

from .models import BackendIn, BackendOut, PoolCreate, PoolOut
from .utils import sse_manager

HOP_BY_HOP_HEADERS = {
    "connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
    "te", "trailers", "transfer-encoding", "upgrade",
}

UPSTREAM_TIMEOUT = httpx.Timeout(connect=3.0, read=10.0, write=10.0, pool=5.0)
FAILOVER_ATTEMPTS = 3  # pick + up to 2 follow-ups in the ring

_pools: Dict[str, "PoolState"] = {}
_pools_lock = asyncio.Lock()
_log: deque = deque(maxlen=500)
_seq = 0
client: Optional[httpx.AsyncClient] = None


class PoolState:
    """One pool: metadata + backends + RR cursor (cursor mutated only under pool.lock)."""

    def __init__(self, pool: PoolCreate):
        self.id = uuid.uuid4().hex[:8]
        self.name = pool.name
        self.path_prefix = pool.path_prefix
        self.backend_prefix = pool.backend_prefix
        self.failover = pool.failover
        self.created_at = time.time()
        self.total = 0
        self.lock = asyncio.Lock()
        self.cursor = 0
        self.backends: List[dict] = [self._backend_dict(b, i) for i, b in enumerate(pool.backends)]

    @staticmethod
    def _backend_dict(b: BackendIn, index: int) -> dict:
        return {
            "index": index,
            "host": b.host,
            "port": b.port,
            "path": b.path or "",
            "enabled": b.enabled,
            "hits": 0,
            "errors": 0,
            "last_status": None,
            "last_latency_ms": None,
            "last_error_at": None,
        }

    def backend_url(self, b: dict) -> str:
        return f"http://{b['host']}:{b['port']}{b['path']}"

    def enabled_indices(self) -> List[int]:
        """Indices into self.backends of enabled backends. Call with pool.lock held."""
        return [i for i, b in enumerate(self.backends) if b["enabled"]]

    def next_index(self, enabled: List[int]) -> int:
        """Round-robin pick from the enabled set; cursor walks the full list.

        Cursor advances once per call; failover follow-ups are additional calls,
        so a failed round shifts the rotation by the number of attempts made.
        """
        if not enabled:
            return -1
        n = len(self.backends)
        idx = self.cursor % n
        self.cursor += 1
        return idx if idx in enabled else enabled[idx % len(enabled)]

    def select_candidates(self, failover: bool) -> List[int]:
        """RR pick, then up to FAILOVER_ATTEMPTS-1 read-only follow-ups. Call with lock held."""
        enabled = self.enabled_indices()
        picks: List[int] = []
        for _ in range(1 if not failover else FAILOVER_ATTEMPTS):
            idx = self.next_index(enabled)
            if idx == -1:
                break
            picks.append(idx)
        seen, out = set(), []
        for i in picks:
            if i not in seen:
                seen.add(i)
                out.append(i)
        return out

    def to_out(self) -> PoolOut:
        return PoolOut(
            id=self.id, name=self.name, path_prefix=self.path_prefix,
            backend_prefix=self.backend_prefix, failover=self.failover,
            cursor=self.cursor, created_at=self.created_at,
            total=self.total,
            backends=[
                BackendOut(
                    index=b["index"], host=b["host"], port=b["port"], path=b["path"],
                    enabled=b["enabled"], hits=b["hits"], errors=b["errors"],
                    last_status=b["last_status"], last_latency_ms=b["last_latency_ms"],
                    last_error_at=b["last_error_at"], url=self.backend_url(b),
                )
                for b in self.backends
            ],
        )


def get_client() -> httpx.AsyncClient:
    global client
    if client is None:
        client = httpx.AsyncClient(
            timeout=UPSTREAM_TIMEOUT, follow_redirects=False, http1=True,
            limits=httpx.Limits(max_connections=200, max_keepalive_connections=50),
        )
    return client


async def init_client() -> None:
    global client
    if client is None:
        get_client()


async def close_client() -> None:
    global client
    if client is not None:
        await client.aclose()
        client = None


def match_pool(path: str) -> Optional[PoolState]:
    """Longest-prefix match: path must equal a pool prefix or sit under it."""
    best: Optional[PoolState] = None
    for p in _pools.values():
        pp = p.path_prefix.rstrip("/") or "/"
        if path == pp or (pp != "/" and path.startswith(pp + "/")) or (pp == "/" and path.startswith("/")):
            if best is None or len(pp) > len(best.path_prefix.rstrip("/") or "/"):
                best = p
    return best


def _next_event_id() -> int:
    global _seq
    _seq += 1
    return _seq


async def _broadcast_pool_changed(pool_id: str) -> None:
    await sse_manager.broadcast({
        "type": "pool_changed", "id": _next_event_id(), "ts": time.time(),
        "pool_id": pool_id,
    })


# ------------------------------------------------------------------ control plane

async def create_pool(pool: PoolCreate) -> PoolState:
    async with _pools_lock:
        pp = pool.path_prefix.rstrip("/") or "/"
        for p in _pools.values():
            if (p.path_prefix.rstrip("/") or "/") == pp:
                raise ValueError(f"path_prefix {pool.path_prefix!r} already in use by pool {p.id}")
        state = PoolState(pool)
        _pools[state.id] = state
    await _broadcast_pool_changed(state.id)
    return state


async def get_pool(pool_id: str) -> Optional[PoolState]:
    async with _pools_lock:
        return _pools.get(pool_id)


async def list_pools() -> List[PoolOut]:
    async with _pools_lock:
        return [p.to_out() for p in _pools.values()]


async def delete_pool(pool_id: str) -> bool:
    async with _pools_lock:
        existed = pool_id in _pools
        _pools.pop(pool_id, None)
    if existed:
        await _broadcast_pool_changed(pool_id)
    return existed


async def add_backend(pool_id: str, b: BackendIn) -> int:
    p = await get_pool(pool_id)
    if p is None:
        raise KeyError(pool_id)
    async with p.lock:
        key = (b.host, b.port)
        if any((x["host"], x["port"]) == key for x in p.backends):
            raise ValueError(f"backend {b.host}:{b.port} already in pool")
        p.backends.append(p._backend_dict(b, len(p.backends)))
        idx = len(p.backends) - 1
    await _broadcast_pool_changed(pool_id)
    return idx


async def patch_backend(pool_id: str, idx: int, fields: dict) -> dict:
    p = await get_pool(pool_id)
    if p is None:
        raise KeyError(pool_id)
    async with p.lock:
        if idx < 0 or idx >= len(p.backends):
            raise IndexError(idx)
        b = p.backends[idx]
        for key in ("host", "port", "path", "enabled"):
            if fields.get(key) is not None:
                b[key] = fields[key]
        key = (b["host"], b["port"])
        for j, other in enumerate(p.backends):
            if j != idx and (other["host"], other["port"]) == key:
                raise ValueError(f"backend {b['host']}:{b['port']} already in pool")
        return dict(b)


async def delete_backend(pool_id: str, idx: int) -> bool:
    p = await get_pool(pool_id)
    if p is None:
        raise KeyError(pool_id)
    async with p.lock:
        if idx < 0 or idx >= len(p.backends):
            raise IndexError(idx)
        p.backends.pop(idx)
        for j, x in enumerate(p.backends):
            x["index"] = j
    await _broadcast_pool_changed(pool_id)
    return True


async def rotate(pool_id: str) -> int:
    p = await get_pool(pool_id)
    if p is None:
        raise KeyError(pool_id)
    async with p.lock:
        p.cursor += 1
        return p.cursor


def get_log() -> List[dict]:
    return list(_log)


async def log_request(pool: PoolState, backend: Optional[dict], method: str, path: str,
                      status: int, latency_ms: float, ok: bool, failed: List[str]) -> int:
    """Append to the ring buffer and broadcast a 'request' event over SSE."""
    entry = {
        "type": "request",
        "id": _next_event_id(),
        "ts": time.time(),
        "pool_id": pool.id,
        "pool_name": pool.name,
        "backend": None if backend is None else pool.backend_url(backend),
        "method": method, "path": path,
        "status": status, "latency_ms": round(latency_ms, 2),
        "ok": ok, "failed_backends": failed,
    }
    _log.append(entry)
    await sse_manager.broadcast(entry)
    return entry["id"]


# ------------------------------------------------------------------ data plane

def _strip_hop_by_hop(headers: dict) -> dict:
    out = {}
    for k, v in headers.items():
        lk = k.lower()
        if lk in HOP_BY_HOP_HEADERS or lk == "host":
            continue
        out[k] = v
    return out


async def _record_outcome(pool: PoolState, backend: dict, status: int,
                          latency_ms: float, error: Optional[str] = None) -> None:
    async with pool.lock:
        backend["hits" if error is None else "errors"] += 1
        if error is None:
            backend["last_status"] = status
            backend["last_latency_ms"] = latency_ms
        else:
            backend["last_error_at"] = time.time()
        pool.total += 1


async def handle_proxy(method: str, path: str, query: str,
                       headers: dict, content: bytes) -> dict:
    """Full data-plane request. Returns {status, body, headers, chosen, failed, latency_ms}."""
    pool = match_pool(path)
    if pool is None:
        return {
            "status": 503,
            "body": json.dumps({"error": f"no pool matches path {path!r}"}).encode(),
            "headers": {"content-type": "application/json"},
            "chosen": None, "failed": [], "latency_ms": 0.0,
        }

    prefix = pool.path_prefix.rstrip("/") or "/"
    rest = path[len(prefix):]  # "" or "/..."
    outgoing_path = (pool.backend_prefix + rest) if rest else (pool.backend_prefix or "/")

    async with pool.lock:
        candidates = pool.select_candidates(pool.failover)

    if not candidates:
        reason = "no enabled backends" if pool.backends else "pool has no backends"
        return {
            "status": 503,
            "body": json.dumps({"error": "no backends", "reason": reason,
                                "pool_id": pool.id}).encode(),
            "headers": {"content-type": "application/json"},
            "chosen": None, "failed": [], "latency_ms": 0.0,
        }

    start = time.time()
    chosen: Optional[dict] = None
    failed: List[str] = []
    body = b""
    status = 502
    resp_headers: Dict[str, str] = {}
    q = f"?{query}" if query else ""

    for i in candidates:
        try:
            b = pool.backends[i]
        except IndexError:
            failed.append(f"backend #{i} (removed mid-request)")
            continue
        url = f"http://{b['host']}:{b['port']}{b['path']}{outgoing_path}{q}"
        fwd = _strip_hop_by_hop(headers)
        fwd["host"] = f"{b['host']}:{b['port']}"

        try:
            resp = await get_client().request(method, url, headers=fwd, content=content)
            body = resp.content
            status = resp.status_code
            chosen = b
            for hk, hv in resp.headers.items():
                if hk.lower() not in HOP_BY_HOP_HEADERS and hk.lower() != "content-encoding":
                    resp_headers[hk] = hv
            resp_headers["content-length"] = str(len(body))
            latency = (time.time() - start) * 1000
            await _record_outcome(pool, b, status, latency)
            await log_request(pool, b, method, path, status, latency, 200 <= status < 400, failed)
            return {"status": status, "body": body, "headers": resp_headers,
                    "chosen": b, "failed": failed, "latency_ms": latency}
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.ReadTimeout,
                httpx.PoolTimeout, httpx.RemoteProtocolError, OSError) as e:
            failed.append(f"{b['host']}:{b['port']} ({type(e).__name__})")
            await _record_outcome(pool, b, 0, 0, error=str(e))
            continue

    latency = (time.time() - start) * 1000
    await log_request(pool, None, method, path, 502, latency, False, failed)
    return {
        "status": 502,
        "body": json.dumps({"error": "all backends failed",
                            "pool_id": pool.id, "failed": failed}).encode(),
        "headers": {"content-type": "application/json"},
        "chosen": None, "failed": failed, "latency_ms": latency,
    }


# ------------------------------------------------------------------ stats

def get_stats() -> dict:
    by_pool: Dict[str, dict] = {}
    by_backend: Dict[str, dict] = {}
    total = 0
    backends_total = 0
    for p in _pools.values():
        by_pool[p.id] = {"name": p.name, "total": p.total, "backends": len(p.backends)}
        for b in p.backends:
            slot = by_backend.setdefault(f"{b['host']}:{b['port']}", {"hits": 0, "errors": 0})
            slot["hits"] += b["hits"]
            slot["errors"] += b["errors"]
            backends_total += 1
        total += p.total
    return {"total_requests": total, "backends_total": backends_total,
            "by_pool": by_pool, "by_backend": by_backend}


def pool_counts() -> tuple:
    return len(_pools), sum(len(p.backends) for p in _pools.values())
