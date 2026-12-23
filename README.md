# Machine Coding Starter: Rapid Prototyping

This is a high-performance starter repository for 75-minute full-stack machine coding interviews.

## 🚀 Quick Start

```bash
# Install dependencies
pip install -r requirements.txt

# Start the server (Local)
python backend/main.py
```
Server runs at `http://localhost:8000`.

## 🛠 Features Included

- **Single-Service Architecture**: FastAPI backend serves static frontend assets (no CORS).
- **Real-time Sync**: Built-in Server-Sent Events (SSE) manager for live logs/state.
- **Tailwind Ready**: Frontend uses Tailwind CDN for zero-build-time UI.
- **Cloud Ready**: Auto-binds to `PORT` environment variable.
- **E2E Testing**: Playwright tests for critical user flows.
- **Code Review**: Automated cleanup script removes dead code, risky comments.
- **Deploy Pipeline**: Push → PR → Merge → Deploy → Generate docs.

## 📂 Structure

```
starter-repo/
├── backend/
│   ├── main.py          # FastAPI application & logic
│   ├── utils.py         # SSEManager, retry_with_backoff, tail_file
│   └── models.py        # Pydantic models (optional)
├── static/
│   └── index.html       # Main dashboard UI
├── tests/
│   └── e2e/             # Playwright E2E tests
├── scripts/
│   ├── test_commands.txt    # Manual curl verification
│   ├── code_review.py       # Code cleanup & security scan
│   └── deploy.py            # GitHub PR + deploy + docs
├── CLAUDE.md            # 6-phase workflow with STOP gates
├── requirements.txt     # Python deps
├── Procfile             # Render/Railway start command
└── README.md            # This file
```

## 🎯 6-Phase Workflow (75 Minutes)

| Phase | Time | Command | Output |
|-------|------|---------|--------|
| 0. Architecture | 5-8 min | `/architect "problem"` | Flow diagram, API contract, data schema |
| 1. Backend | 20-25 min | `/backend` | Working FastAPI + SSE |
| 2. Frontend | 15-20 min | `/frontend` | Live Tailwind UI |
| 3. E2E Tests | 5-8 min | `/e2e-tests` | Playwright test suite |
| 4. Code Review | 5 min | `/code-review` | Cleaned, secure code |
| 5. Deploy | 5-10 min | `/deploy` | Live URL + `DOCS.md` |

Run full workflow: `/full-run "problem statement"`

## 🧪 Testing

```bash
# Manual verification
curl http://localhost:8000/health

# E2E Tests (requires Playwright + a running server on :8000)
pip install playwright
python -m pytest tests/e2e/test_browser_service.py -v
```

## 🔍 Code Review

```bash
# Clean code, remove dead code, scan for security issues
python scripts/code_review.py
```

## 🚀 Deploy

```bash
# Requires: gh auth login
python scripts/deploy.py
```

This will:
1. Commit & push to GitHub
2. Create PR (if on feature branch) and merge
3. Trigger auto-deploy on Render/Railway
4. Generate `DOCS.md` with features and live URL

## 📡 API Endpoints

| Method | Path | Description |
|--------|------|-------------|
| GET | `/` | Tailwind UI |
| GET | `/health` | Health check |
| GET | `/events` | SSE stream for live session updates |
| POST | `/start` | Launch Chrome/Firefox to a URL via CDP |
| GET | `/geturl?session_id=...` | Read the active tab URL |
| POST | `/stop` | Close browser (CDP `Browser.close` + process kill) |
| POST | `/cleanup` | Stop + delete the per-session temp profile |
| GET | `/sessions` | List in-memory sessions |

## 🏗 Architecture Diagram

```
┌─────────────┐  REST /start /stop /geturl /cleanup  ┌──────────────────┐
│  Browser     │ ───────────────────────────────────▶ │  FastAPI         │
│  (Client UI) │ ◀─────────────────────────────────── │  (Backend)      │
└─────┬───────┘      SSE /events (live updates)      └──────┬─────────┘
      │                                                     │
      ▼  live table / URL modal                             ▼
┌─────────────┐  CDP WebSocket  ┌──────────────┐    ┌─────────────┐
│ Chrome /     │ (Page.navigate, │ In-Memory    │    │ Per-session│
│ Firefox      │  getHistory)    │ Sessions     │    │ temp prof. │
└─────────────┘  Browser.close  │ (Dict+Lock)  │    └─────────────┘
                                 └──────────────┘
```

## 📦 Deployment

### Render (recommended — Docker blueprint)
**Live: https://retail-operations-ramya.onrender.com**
1. New Web Service → GitHub `RamyaGarg/Retail-Operations-Ramya` @ `main` → deploy via **Blueprint** (reads repo-root `render.yaml`) or **Dockerfile**
2. Render builds the repo-root `Dockerfile` (Python 3.11 + Chrome + Firefox) — `PORT` auto-set, health check `/health`

> Docker runtime is required: Render's stock Python image has no browsers, so `/start` could not launch Chrome/Firefox. The `Dockerfile` bundles both.

### Railway
1. Connect the GitHub repo at [railway.app](https://railway.app) — the root `Dockerfile` is detected and built automatically
2. (Plain-Python alternative: set the root directory to `starter-repo/` so the `Procfile` is used — but a browser only launches if the host image provides one)

Both auto-deploy on push to `main`.

## 🎨 Customization

- **Add SQLite**: Import `sqlite3` in `main.py`, replace `db` dict
- **Add Auth**: Add middleware in `main.py` checking `Authorization` header
- **Add Endpoints**: Follow `@app.get/post` pattern in `main.py`
- **Extend UI**: Edit `static/index.html` with Tailwind classes

## 📝 License

MIT - Use freely for interviews and learning.