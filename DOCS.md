# Stateless Browser Control Web Service - Documentation

**Deployed URL**: https://retail-operations-ramya.onrender.com
**Generated**: 2026-12-22 22:35:00 (updated after live deploy)
**Repository**: RamyaGarg/Retail-Operations-Ramya

---

## 🎯 Overview

A stateless web service that launches Chrome/Firefox to a target URL **without Selenium/WebDriver**, using the Chrome DevTools Protocol (CDP) over WebSockets. REST endpoints manage the browser lifecycle; SSE provides live status updates; session data (cookies, profiles, temp dirs) is cleared after each stop/cleanup.

- **FastAPI** backend (single service, serves its own static UI)
- **Chrome DevTools Protocol** — no Selenium, no WebDriver binaries
- **Server-Sent Events (SSE)** for real-time session updates
- **Vanilla JS + Tailwind CDN** frontend (zero build step)
- **In-memory session store** — fully stateless across restarts
- **Cross-platform** process management (Windows `taskkill`, POSIX process groups)

---

## ✨ Features

| Feature | Description |
|---------|-------------|
| **Browser Launch** | `POST /start` launches Chrome or Firefox (headful or headless) to a target URL via CDP |
| **Active URL Retrieval** | `GET /geturl` reads the current tab URL via `Page.getNavigationHistory` (falls back to `Runtime.evaluate`) |
| **Graceful Stop** | `POST /stop` closes via CDP `Browser.close`, then cross-platform process-tree kill |
| **Data Cleanup** | `POST /cleanup` stops the browser and deletes the per-session temp profile dir |
| **Session List** | `GET /sessions` returns all in-memory sessions (Popen objects stripped) |
| **Live SSE Console** | `GET /events` streams `session_created` / `session_update` / `session_stopped` / `session_cleaned` events |
| **Crash Detection** | Background monitor flags crashed browsers and marks CDP-disconnected sessions |
| **Health Check** | `GET /health` for load-balancer / smoke checks |
| **Multi-Tab Sync** | All open UI tabs stay in sync via SSE |

---

## 🔌 API Endpoints

| Method | Path | Request | Response |
|--------|------|---------|----------|
| `GET` | `/` | — | Tailwind UI (index.html) |
| `GET` | `/health` | — | `{status, active_sessions, timestamp}` |
| `GET` | `/events` | — | SSE stream (`text/event-stream`) |
| `POST` | `/start` | `{url, browser: "chrome"\|"firefox", headless: bool}` | `{session_id, status, pid, cdp_port, message}` |
| `GET` | `/geturl?session_id=...` | — | `{session_id, url, status}` (404 unknown, 400 not running, 409 CDP disconnected) |
| `POST` | `/stop` | `{session_id}` | `{session_id, status: "stopped", message}` |
| `POST` | `/cleanup` | `{session_id}` | `{session_id, status: "cleaned", message}` |
| `GET` | `/sessions` | — | `{sessions: [SessionInfo]}` |

---

## 📡 SSE Event Types

| Event | Payload |
|-------|---------|
| `session_created` | `{"type", "session_id", "url", "browser", "headless", "pid", "cdp_port"}` |
| `session_update` | `{"type", "session_id", "status": "crashed"\|"disconnected", "message"}` |
| `session_stopped` | `{"type", "session_id"}` |
| `session_cleaned` | `{"type", "session_id"}` |

---

## 🏗 Architecture

```
┌─────────────┐  REST /start /stop /geturl /cleanup  ┌──────────────────┐
│  Browser     │ ───────────────────────────────────▶ │  FastAPI         │
│  (Client UI) │ ◀─────────────────────────────────── │  (Backend)      │
└─────┬───────┘      SSE /events (live updates)      └──────┬─────────┘
      │                                                     │
      │  fetch URL / live table                              │ asyncio.Lock-guarded
      ▼                                                     ▼
┌─────────────┐  CDP WebSocket (Target.attachToTarget,      ┌─────────────┐
│ Chrome /     │   Page.navigate, Page.getNavigationHistory) │ In-Memory  │
│ Firefox      │ ◀─────────────────────────────────────────▶ │ Sessions   │
│ (user-data-  │  Browser.close / taskkill / killpg          │ (Dict)     │
│  dir per id) │                                             └─────────────┘
└─────────────┘
```

### CDP Flow (no Selenium)

1. Launch Chrome with `--remote-debugging-port=0 --user-data-dir=<temp>/<session>` (or Firefox with `-start-debugger-server 6000`)
2. Read assigned port from `DevToolsActivePort` file (Chrome) / confirm socket (Firefox)
3. Fetch `webSocketDebuggerUrl` from `http://localhost:{port}/json/version`
4. WS: `Target.getTargets` → `Target.attachToTarget` (flatten) → `Page.enable` → `Page.navigate`, waiting for `Page.loadEventFired`
5. URL retrieval: `Page.getNavigationHistory` with `Runtime.evaluate("window.location.href")` fallback
6. Teardown: `Browser.close` over CDP, then cross-platform process-tree kill, then `shutil.rmtree` of the temp profile

---

## 🚀 Local Development

```bash
pip install -r requirements.txt

# Start server (auto-detects PORT, defaults 8000)
python -m backend.main

# Open http://localhost:8000
```

### Docker (build context = repo root, app code in `starter-repo/`)

```bash
cd <repo-root>
docker build -t browser-control-service .
docker run --rm -p 8000:8000 browser-control-service   # or -p $PORT:8000
```

The image ships Chrome and Firefox, so `/start` works out of the box.

---

## 🧪 Testing

```bash
# Manual verification (see scripts/test_commands.txt)
curl http://localhost:8000/health

# Playwright E2E suite (server must be running on :8000)
python -m pytest tests/e2e/test_browser_service.py -v
```

Covers: health endpoint, full browser lifecycle (start → geturl → stop → cleanup), and the frontend UI flow with live SSE updates.

---

## 📦 Deployment

### Render (recommended — Docker blueprint)
1. Render dashboard → **New Web Service** → GitHub source `RamyaGarg/Retail-Operations-Ramya` (branch `main`) → deploy via **Blueprint** (reads the repo-root `render.yaml`) or **Dockerfile**
2. The service (created as `Retail-Operations-Ramya`) builds the repo-root `Dockerfile` (Python 3.11 + Chrome + Firefox), health-checks `/health`, and **auto-deploys on every push to `main`**
3. **Live: https://retail-operations-ramya.onrender.com** — validated end-to-end on 2026-12-22: `/health` 200, full CDP cycle `/start` → `/geturl` → `/stop` → `/cleanup` all passed against the deployed service

> The Docker runtime is required: Render's stock Python image has no Chrome/Firefox, so a python-runtime service could not launch browsers. The included `Dockerfile` bundles both. **Headless Chrome is the reliable path inside a container** (validated end-to-end); Firefox's remote-debugger port is unreliable in headless container environments, so prefer `"browser": "chrome"`.

### Railway
1. Connect the GitHub repo to Railway — it builds the root `Dockerfile` automatically (Dockerfile detection takes priority over the `Procfile`)
2. Auto-deploys on push to `main`

> If you prefer the plain-Python path on Railway, set the root directory to `starter-repo/` so the `Procfile` is detected — but a browser only launches if the host image provides one.

### Environment Variables
| Variable | Default | Description |
|----------|---------|-------------|
| `PORT` | `8000` | Port to bind (auto-set by platform) |
| `NO_BROWSER_SANDBOX` | unset | Set to `1` (as in the `Dockerfile`) to disable browser sandboxes — required in unprivileged containers like Render's |

> Note: the Docker image bundles Chrome + Firefox (with all shared libraries), so `/start` works out of the box. A stock platform image (e.g. Render's Python runtime) has no browsers — use the provided `Dockerfile` instead.

---

## 📁 Project Structure

```
repo root/
├── Dockerfile           # Python 3.11 + Chrome + Firefox image (build context = repo root)
├── .dockerignore
├── render.yaml          # Render blueprint (Docker runtime) — must live at the repo root
└── starter-repo/
    ├── backend/
    │   ├── main.py          # FastAPI app (entry: python -m backend.main)
    │   ├── utils.py         # SSEManager, retry helpers
    │   └── models.py        # Pydantic request/response schemas
    ├── static/
    │   └── index.html       # Tailwind UI (control panel, live table, SSE console)
    ├── tests/
    │   └── e2e/
    │       └── test_browser_service.py   # Playwright E2E tests
    ├── scripts/
    │   ├── test_commands.txt # Manual curl verification
    │   ├── code_review.py
    │   └── deploy.py
    ├── CLAUDE.md            # 6-phase workflow
    ├── requirements.txt     # Python deps
    ├── Procfile             # Start command
    └── README.md            # Quick start
```

---

## 📝 License

MIT - Use freely for interviews and learning.
