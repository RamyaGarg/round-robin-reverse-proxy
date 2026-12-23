"""Round-Robin Reverse Proxy — FastAPI application.

Serves the static UI, the control-plane API for managing pools/backends,
the data-plane /proxy/** forwarding routes, and an SSE stream of live traffic.
"""
import json
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from .proxy import (
    create_pool, delete_backend, delete_pool, get_log, get_pool, get_stats,
    handle_proxy, init_client, close_client, list_pools, patch_backend,
    add_backend, pool_counts, rotate,
)
from .models import (
    BackendIn, BackendPatch, HealthResponse, PoolCreate, PoolOut,
    RequestLogEntry, RotateResponse, StatsResponse,
)
from .utils import sse_manager


@asynccontextmanager
async def lifespan(_: FastAPI):
    await init_client()
    print("Round-Robin Reverse Proxy starting up...")
    yield
    await close_client()


app = FastAPI(title="Round-Robin Reverse Proxy", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

ALLOWED_METHODS = {"GET", "POST", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS"}


# ------------------------------------------------------------------ health

@app.get("/health", response_model=HealthResponse)
async def health():
    pools, backends = pool_counts()
    return HealthResponse(
        status="ok",
        pools=pools,
        backends=backends,
        total_requests=get_stats()["total_requests"],
    )


# ------------------------------------------------------------------ control plane: pools

@app.post("/api/pools", response_model=PoolOut, status_code=201)
async def api_create_pool(pool: PoolCreate):
    """
    Create a pool.
    curl -X POST http://localhost:8000/api/pools \
      -H "Content-Type: application/json" \
      -d '{"name":"demo","path_prefix":"/proxy/api","backend_prefix":"/v1",
           "backends":[{"host":"127.0.0.1","port":9101},{"host":"127.0.0.1","port":9102}]}'
    """
    try:
        state = await create_pool(pool)
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e))
    return state.to_out()


@app.get("/api/pools", response_model=list[PoolOut])
async def api_list_pools():
    return await list_pools()


@app.get("/api/pools/{pool_id}", response_model=PoolOut)
async def api_get_pool(pool_id: str):
    p = await get_pool(pool_id)
    if p is None:
        raise HTTPException(status_code=404, detail=f"pool {pool_id} not found")
    return p.to_out()


@app.delete("/api/pools/{pool_id}", status_code=204)
async def api_delete_pool(pool_id: str):
    if not await delete_pool(pool_id):
        raise HTTPException(status_code=404, detail=f"pool {pool_id} not found")
    return Response(status_code=204)


# ------------------------------------------------------------------ control plane: backends

@app.post("/api/pools/{pool_id}/backends", status_code=201)
async def api_add_backend(pool_id: str, b: BackendIn):
    """
    Add a backend to a pool.
    curl -X POST http://localhost:8000/api/pools/<id>/backends \
      -H "Content-Type: application/json" -d '{"host":"127.0.0.1","port":9103}'
    """
    try:
        idx = await add_backend(pool_id, b)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"pool {pool_id} not found")
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e))
    p = await get_pool(pool_id)
    return {"index": idx, "backend": p.backends[idx]}


@app.patch("/api/pools/{pool_id}/backends/{idx}")
async def api_patch_backend(pool_id: str, idx: int, patch: BackendPatch):
    """
    Update a backend (enable/disable, move host/port, per-backend path override).
    curl -X PATCH http://localhost:8000/api/pools/<id>/backends/0 \
      -H "Content-Type: application/json" -d '{"enabled": false}'
    """
    try:
        updated = await patch_backend(pool_id, idx, patch.model_dump(exclude_unset=True))
    except KeyError:
        raise HTTPException(status_code=404, detail=f"pool {pool_id} not found")
    except IndexError:
        raise HTTPException(status_code=404, detail=f"backend index {idx} not found")
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e))
    return updated


@app.delete("/api/pools/{pool_id}/backends/{idx}", status_code=204)
async def api_delete_backend(pool_id: str, idx: int):
    """Remove a backend from a pool. curl -X DELETE http://localhost:8000/api/pools/<id>/backends/0"""
    try:
        await delete_backend(pool_id, idx)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"pool or backend not found")
    except IndexError:
        raise HTTPException(status_code=404, detail=f"backend index {idx} not found")
    return Response(status_code=204)


@app.post("/api/pools/{pool_id}/rotate", response_model=RotateResponse)
async def api_rotate(pool_id: str):
    """Manually advance the RR cursor (for demos/tests).
    curl -X POST http://localhost:8000/api/pools/<id>/rotate"""
    try:
        cursor_after = await rotate(pool_id)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"pool {pool_id} not found")
    return RotateResponse(pool_id=pool_id, cursor_after=cursor_after)


# ------------------------------------------------------------------ observability

@app.get("/api/recent", response_model=list[RequestLogEntry])
async def api_recent(limit: int = 100):
    entries = get_log()[-max(1, min(limit, 500)):][::-1]
    return [RequestLogEntry(**e) for e in entries]


@app.get("/api/stats", response_model=StatsResponse)
async def api_stats():
    return get_stats()


@app.get("/events")
async def events(request: Request):
    """SSE stream: 'request' events per proxied call, 'pool_changed' on CRUD."""
    return StreamingResponse(sse_manager.subscribe(request), media_type="text/event-stream")


# ------------------------------------------------------------------ data plane: /proxy/**

async def _proxy_handler(request: Request) -> Response:
    # Pool path_prefix values include the /proxy prefix (e.g. "/proxy/api"),
    # so pass the full request path unchanged to handle_proxy.
    path = request.url.path
    method = request.method.upper()
    if method not in ALLOWED_METHODS:
        raise HTTPException(status_code=405, detail=f"method {method} not proxied")

    content = await request.body()
    headers = {k: v for k, v in request.headers.items()}

    result = await handle_proxy(method, path, request.url.query, headers, content)

    pool = result.get("chosen")
    chosen_url = f"{pool['host']}:{pool['port']}" if pool else None
    resp = Response(
        content=result["body"],
        status_code=result["status"],
        media_type=result["headers"].get("content-type", "application/json"),
    )
    for k, v in result["headers"].items():
        if k.lower() in ("content-length", "content-type"):
            continue
        resp.headers[k] = v
    if chosen_url:
        resp.headers["X-Proxy-Backend"] = chosen_url
    resp.headers["X-Proxy-Latency-Ms"] = f"{result['latency_ms']:.1f}"
    if result["failed"]:
        resp.headers["X-Proxy-Failed"] = json.dumps(result["failed"])
    return resp


def _register_proxy_routes():
    @app.api_route("/proxy", methods=list(ALLOWED_METHODS))
    async def proxy_root(request: Request):
        return await _proxy_handler(request)

    @app.api_route("/proxy/{path:path}", methods=list(ALLOWED_METHODS))
    async def proxy_catchall(request: Request, path: str):
        return await _proxy_handler(request)


_register_proxy_routes()


# ------------------------------------------------------------------ static UI

@app.get("/", response_class=HTMLResponse)
async def index():
    with open(os.path.join(os.path.dirname(__file__), "..", "static", "index.html"),
              "r", encoding="utf-8") as f:
        return f.read()


if os.path.exists(os.path.join(os.path.dirname(__file__), "..", "static")):
    app.mount("/static",
              StaticFiles(directory=os.path.join(os.path.dirname(__file__), "..", "static")),
              name="static")


if __name__ == "__main__":
    import uvicorn
    port = int(os.environ.get("PORT", 8000))
    uvicorn.run(app, host="0.0.0.0", port=port)
