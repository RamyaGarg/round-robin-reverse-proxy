# Round-Robin Reverse Proxy - Documentation

**Repository**: RamyaGarg/round-robin-reverse-proxy
**Branch**: `master`
**Generated**: 2026-12-23 (Phase 5 - deploy & document)
**Deployed URL**: https://glistening-art-production-3b0c537b.up.railway.app  *(Railway - verified end-to-end 2026-12-23: /health, pool create, 502 failover, 503, /api/recent, SSE all live)*

---

## 🎯 Overview

A low-level reverse proxy that routes incoming traffic across multiple backend
IPs/endpoints using **round-robin load balancing**. Each "pool" is a named set
of backends bound to a URL path prefix; requests hitting that prefix are
dispatched to the next backend in rotation, with bounded failover when a
backend is unreachable.

- **FastAPI** single service (serves the static console UI itself)
- **Round-robin** per pool with `asyncio.Lock`; bounded failover (3 attempts)
- **SSE** live console (`/events`) with `Last-Event-ID` replay
- **Vanilla JS + Tailwind CDN** frontend (zero build step)
- **In-memory** persistence (`Dict`/`deque`) - stateless across restarts

---

## ✨ Features

| Feature | Description |
|---------|-------------|
| **Round-robin LB** | Each request advances the pool cursor; traffic alternates across enabled backends |
| **Path-prefix routing** | Pools bind to a `path_prefix`; the longest matching prefix wins |
| **Bounded failover** | On network errors the proxy tries up to 3 backends (pick + 2 follow-ups); 5xx responses are *not* retried |
| **Per-backend overrides** | Optional per-backend `path` rewrite and a pool-level `backend_prefix` rewrite |
| **Response decoration** | `X-Proxy-Backend`, `X-Proxy-Latency-Ms`, `X-Proxy-Failed` headers on every proxied response |
| **Live console** | Tailwind UI shows pools, backends, live traffic, and stats; stays in sync across tabs via SSE |
| **SSE replay** | `/events` supports `Last-Event-ID`; new subscribers get the last 50 events |
| **Health check** | `GET /health` for load-balancer / smoke checks |

---

## 🔌 API Endpoints

| Method | Path | Request | Response |
|--------|------|---------|----------|
| `GET` | `/` | - | Tailwind console UI |
| `GET` | `/health` | - | `{status, uptime_s, pools}` |
| `GET` | `/events` | - | SSE stream (`text/event-stream`) |
| `POST` | `/api/pools` | `PoolCreate` | `201` + `PoolOut` (409 on duplicate prefix) |
| `GET` | `/api/pools` | - | `{pools: [PoolOut]}` |
| `GET` | `/api/pools/{id}` | - | `PoolOut` (404 unknown) |
| `DELETE` | `/api/pools/{id}` | - | `204` (404 unknown) |
| `POST` | `/api/pools/{id}/backends` | `BackendIn` | `201` + `BackendOut` (409 on dup host:port) |
| `PATCH` | `/api/pools/{id}/backends/{idx}` | `BackendPatch` | `BackendOut` (404 unknown) |
| `DELETE` | `/api/pools/{id}/backends/{idx}` | - | `204` (404 unknown) |
| `POST` | `/api/pools/{id}/rotate` | - | `RotateResponse` (advance cursor once) |
| `GET` | `/api/recent?limit=100` | - | `{requests: [RequestLogEntry]}` (newest first) |
| `GET` | `/api/stats` | - | `StatsResponse` (totals, pools, backends, live) |
| `*` | `/proxy/<path>` | any method | Proxied to matched pool; 503 no pool / no enabled backends, 502 all backends failed |

`*` = GET, POST, PUT, DELETE, PATCH, HEAD, OPTIONS.

### Error semantics (data plane)

| Status | Meaning |
|--------|---------|
| `503` | No pool matches the path prefix, or the pool has no enabled backends |
| `502` | All candidate backends failed (body: `{"error","failed":[...]}`) |
| `404` | Pool / backend index not found (control plane) |
| `409` | Duplicate pool prefix or duplicate backend host:port |

---

## 📡 SSE Event Types

| Event | Payload |
|-------|---------|
| `request` | `{"type":"request", "method","path","pool","backend","status","latency_ms","ts"}` - broadcast on every proxied request |
| `pool_changed` | `{"type":"pool_changed","action","pool_id"}` - on create/update/delete so all tabs refresh |

Replay: a reconnecting client sends `Last-Event-ID`; the manager re-sends
events with `id > Last-Event-ID` from a 200-event ring buffer. A brand-new
subscriber receives the last 50 events.

---

## 🏗 Architecture

```
┌──────────────┐  POST /api/pools ...  ┌───────────────────────────┐
│  Browser      │ ───────────────────▶  │  FastAPI (backend.main)   │
│  console UI   │ ◀───────────────────  │                           │
│  (static)     │  SSE /events + REST   │  ┌────────────────────┐  │
└──────────────┘                       │  │ proxy.py            │  │
                                       │  │  PoolState (per pool)│  │
        ┌──────────────────────────────│  │  cursor + asyncio   │  │
        │  round-robin pick            │  │  Lock, failover x3  │  │
        ▼                              │  └─────────┬──────────┘  │
┌──────────────┐                       │            │ httpx       │
│  backend A    │  ◀───────────────────┼────────────┤ (shared)    │
│  backend B    │                      │            ▼             │
│  backend N    │                      └──────────────────────────┘
└──────────────┘
```

### Request flow (data plane)

1. Client hits `/proxy/<path>` (or any method under it).
2. Longest matching pool prefix selects the pool; `backend_prefix` rewrites the path.
3. Round-robin picks a candidate (bounded to 3 attempts, deduped); network
   errors fail over, 5xx responses are returned as-is.
4. Hop-by-hop headers are stripped; `Host` is rewritten; `content-encoding`
   is dropped from the response so the body is not mis-decoded downstream.
5. Success logs to the ring buffer + SSE `request` broadcast.

---

## 🚀 Local Development

```bash
pip install -r requirements.txt

# Start two demo backends (echo server) on :9101 and :9102
python -m backend.demo_backend 9101 &
python -m backend.demo_backend 9102 &

# Start the proxy (auto-detects PORT, defaults 8000)
python -m backend.main

# Open http://localhost:8000
```

> `PORT` env var is honored (default 8000). If 8000 is taken, run with
> `PORT=8100 python -m backend.main`.

---

## 🧪 Testing

```bash
# Manual verification (see scripts/test_commands.txt)
curl http://localhost:8000/health

# Playwright E2E suite (7 tests)
playwright install
python -m pytest tests/e2e/ -v
```

Covers: round-robin alternation, failover reporting of a dead backend, 503 on
unknown prefix, stats/recent, UI-driven pool creation with live traffic,
multi-tab pool sync, and SSE reconnect replay.

---

## 📦 Deployment

### Render (recommended - Python blueprint)

The repo ships a `render.yaml` blueprint at the root:

1. Render dashboard → **New** → **Blueprint** → connect `RamyaGarg/round-robin-reverse-proxy` (branch `master`) → **New Instance**
2. The blueprint reads `render.yaml`: Python runtime, `pip install -r requirements.txt`, start `python -m backend.main`, health-checks `/health`, and **auto-deploys on every push to `master`**
3. `PORT` is set automatically by the platform (see `envVars` in `render.yaml`)

> This is a pure-Web service (no browser launch), so Render's stock
> **Python runtime** works - no Docker image required.

### Railway (in use)

**Live: https://glistening-art-production-3b0c537b.up.railway.app** - deployed 2026-12-23 via
the Railway CLI (`railway init` + `railway up` from this repo, built through the `Procfile`),
public domain added with `railway domain create`. Verified live: `/health` 200, pool create,
502 all-backends-failed, 503 unknown-prefix, `/api/recent`, and SSE `request`/`pool_changed`
events all behaved as documented.

To auto-deploy on push to `master`, connect the GitHub repo
(`RamyaGarg/round-robin-reverse-proxy`) in the Railway dashboard
(project *glistening-art* - Settings > GitHub), or just re-run:

```bash
railway up   # from this repo - deploys the current tree
```

> Backends must be reachable from the Railway network: `127.0.0.1` only works
> from local dev (use `backend/demo_backend.py`). In the cloud, point pool
> backends at real hostnames/URLs (use `127.0.0.1`-style hosts only if they run
> on the same host as the proxy).

### Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `PORT` | `8000` | Port to bind (auto-set by platform) |

---

## 📁 Project Structure

```
repo root/
├── render.yaml          # Render blueprint (Python runtime, health /health)
├── Procfile            # web: python -m backend.main (Railway / PORT auto-detect)
├── pytest.ini          # pytest-asyncio loop scope config
├── requirements.txt    # fastapi, uvicorn, pydantic, httpx + test deps
├── backend/
│   ├── main.py         # FastAPI app (entry: python -m backend.main), REST + SSE + data plane
│   ├── proxy.py        # round-robin LB, pools, failover, header stripping
│   ├── models.py       # Pydantic request/response schemas
│   ├── utils.py        # SSEManager (replay ring buffer), shared client helpers
│   ├── demo_backend.py # echo server for local testing (python -m backend.demo_backend <port>)
│   └── __init__.py
├── static/
│   └── index.html      # Tailwind console UI (pools, backends, traffic, SSE)
├── tests/
│   └── e2e/
│       ├── conftest.py # fixtures: proxy + demo backends on 8200/9201/9202
│       └── test_proxy_flow.py  # 7 Playwright E2E tests
├── scripts/
│   ├── test_commands.txt # manual curl walkthrough
│   ├── code_review.py
│   ├── setup_project.py
│   └── deploy.py
├── CLAUDE.md           # 6-phase workflow
├── DOCS.md             # this file
└── README.md           # quick start
```

---

## 📝 License

MIT - Use freely for interviews and learning.
