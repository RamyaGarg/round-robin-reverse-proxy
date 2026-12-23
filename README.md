# Round-Robin Reverse Proxy

A low-level proxy server that routes incoming traffic across multiple backend
IPs/endpoints using **round-robin load balancing**, with a live console UI.

Built with **FastAPI** + **Tailwind CDN** (vanilla JS, zero build step).
Single-service deploy: the backend serves its own static UI.

## 🚀 Quick Start

```bash
pip install -r requirements.txt

# Two demo echo backends
python -m backend.demo_backend 9101 &
python -m backend.demo_backend 9102 &

# Start the proxy (honors PORT, default 8000)
python -m backend.main
```

Open `http://localhost:8000` - create a pool, watch traffic round-robin
across backends in real time.

## ✨ Features

- **Round-robin load balancing** per pool (`asyncio.Lock`-guarded cursor)
- **Path-prefix routing**: pools bind to a URL prefix; longest match wins
- **Bounded failover** (3 attempts) on network errors; 5xx is not retried
- **Response decoration**: `X-Proxy-Backend`, `X-Proxy-Latency-Ms`, `X-Proxy-Failed`
- **Live console**: Tailwind UI with pools, backends, traffic feed, and stats
- **SSE sync** across tabs; reconnects replay from `Last-Event-ID`
- **In-memory state** - fully stateless across restarts

## 📂 Structure

```
.
├── backend/
│   ├── main.py          # FastAPI app: REST control plane + /proxy data plane + SSE
│   ├── proxy.py         # Round-robin LB, pools, failover, header stripping
│   ├── models.py        # Pydantic schemas
│   ├── utils.py         # SSEManager (replay ring buffer)
│   └── demo_backend.py  # Echo server for local testing
├── static/
│   └── index.html       # Tailwind console UI
├── tests/
│   └── e2e/             # 7 Playwright E2E tests
├── scripts/
│   ├── test_commands.txt # Manual curl walkthrough
│   └── deploy.py        # GitHub PR + deploy + docs
├── render.yaml          # Render blueprint (Python runtime)
├── Procfile             # web: python -m backend.main
└── requirements.txt
```

## 🔌 API (control plane)

| Method | Path | Description |
|--------|------|-------------|
| GET | `/health` | Health check |
| GET | `/events` | SSE stream (live requests + pool changes) |
| POST | `/api/pools` | Create pool (with backends) |
| GET | `/api/pools` | List pools |
| GET/DELETE | `/api/pools/{id}` | Read / delete pool |
| POST | `/api/pools/{id}/backends` | Add backend |
| PATCH/DELETE | `/api/pools/{id}/backends/{idx}` | Update / remove backend |
| POST | `/api/pools/{id}/rotate` | Advance the cursor once |
| GET | `/api/recent?limit=100` | Recent request log |
| GET | `/api/stats` | Aggregate stats |
| * | `/proxy/<path>` | **Data plane** - proxied to the matched pool (503/502 on failure) |

Full request/response schemas in [DOCS.md](DOCS.md).

## 🧪 Testing

```bash
playwright install
python -m pytest tests/e2e/ -v
```

Covers: round-robin alternation, failover, 503 on unknown prefix, stats/recent,
UI-driven pool creation, multi-tab sync, and SSE reconnect replay.

## 🚀 Deployment

**Live: https://glistening-art-production-3b0c537b.up.railway.app** (Railway - deployed 2026-12-23)

- **Railway** (in use): `railway up` from this repo deploys the current tree
  (built via the `Procfile`, `PORT` auto-detected); the repo can also be
  connected in the Railway dashboard for auto-deploy on push to `master`
- **Render**: [New Instance from Blueprint](https://render.com) - the repo-root
  `render.yaml` handles build/start/health-check

## 📝 License

MIT - Use freely for interviews and learning.
