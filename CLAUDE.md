# 75-Minute Machine Coding Workflow

When I paste a problem statement, strictly follow these 6 phases. **STOP and wait for my confirmation after each phase.**

---

## Phase -1: Project Setup (Automated, ~1 min)
*Runs automatically before Phase 0 when using `/full-run`*

1. **Derive project name** from problem statement (kebab-case, e.g., "real-time-log-viewer")
2. **Create GitHub repo** via `gh repo create <name> --public --clone` into `C:\claudepro\<name>`
3. **Copy starter-repo template** to the new project folder
4. **Update configs** (package name, repo URL in README/DOCS)
5. **STOP**: Confirm project created and ready for architecture phase

## Phase 0: Architecture & Flow Diagram (5-8 mins)
1. **Analyze Requirements**: Summarize functional needs from problem statement.
2. **Identify Edge Cases**: Concurrency, race conditions, partial failures, retries, empty states.
3. **Flow Diagram (ASCII/Mermaid)**: Visualize data flow between Client ↔ Backend ↔ Store/External.
4. **API Contract**: List all endpoints (Method, Path, Request Body, Response Schema).
5. **Data Schema**: Define structure for in-memory/SQLite persistence.
6. **Tech Stack Decision**: Confirm stack choices (FastAPI, SSE, Tailwind, SQLite).
7. **STOP**: Present architecture for review. Do not write implementation code yet.

## Phase 1: Core Backend Implementation (20-25 mins)
1. **Scaffold Backend**: Use existing `backend/main.py` structure.
2. **Implement Services**: Business logic, background workers, stream managers.
3. **Concurrency Handling**: Use locks or thread-safe queues where necessary.
4. **Validation**: Add `curl` commands in comments to verify every route manually.
5. **STOP**: Present backend code and verification results.

## Phase 2: Frontend Implementation (15-20 mins)
1. **Update `index.html`**: Use Tailwind classes for clean, professional UI.
2. **State Sync**: Connect UI to backend via `fetch` + pre-built SSE stream.
3. **User Experience**: Loading indicators, success toasts, error messages.
4. **Multi-Tab Check**: Ensure tabs stay in sync or handle locks correctly.
5. **STOP**: Present UI updates.

## Phase 3: End-to-End Tests (5-8 mins)
1. **Write E2E Tests**: Playwright tests covering critical user flows (not just unit tests).
2. **Test Scenarios**: Happy path, retries, failures, SSE reconnection, multi-tab.
3. **Run & Verify**: Execute tests, fix any failures.
4. **STOP**: Present test results.

## Phase 4: Code Review & Cleanup (5 mins)
1. **Run Code Review**: Remove dead code, unnecessary comments, risky patterns.
2. **Security Check**: No secrets, proper error handling, input validation.
3. **STOP**: Present cleaned code.

## Phase 5: Deploy & Document (5-10 mins)
1. **GitHub Push**: Commit, push to GitHub, create PR, merge.
2. **Deploy**: Deploy to Render/Railway (auto-detects PORT).
3. **Verify Live**: Confirm public URL works end-to-end.
4. **Generate Docs**: Create `DOCS.md` with features, API, deployed link.
5. **STOP**: Present final deployed app + documentation.

---

## Technical Constraints & Preferences
- **Stack**: Python/FastAPI, Vanilla JS/Tailwind CDN (No React/Next.js unless asked).
- **Hosting**: Single-service deployment (Backend serves Static Assets).
- **Persistence**: `Dict`/`List` (In-memory) or `SQLite` (File-based).
- **Communication**: REST for commands, SSE for live updates.
- **Style**: Senior, clean, modular, error-resilient.

---

## Available Commands (Run via `/command` or ask me)

| Command | Purpose |
|---------|---------|
| `/setup "problem statement"` | Phase -1: Create GitHub repo, copy template, init project |
| `/architect "problem statement"` | Phase 0: Generate flow diagram, API contract, data schema |
| `/backend` | Phase 1: Implement backend per architecture |
| `/frontend` | Phase 2: Implement frontend per architecture |
| `/e2e-tests` | Phase 3: Write and run Playwright E2E tests |
| `/code-review` | Phase 4: Review + cleanup code |
| `/deploy` | Phase 5: Push to GitHub, create PR, merge, deploy, generate docs |
| `/full-run "problem statement"` | Run all phases sequentially with STOP gates |

---

## Project Structure
```
round-robin-reverse-proxy/
├── backend/
│   ├── main.py          # FastAPI app (entry point)
│   ├── utils.py         # SSEManager, retry_with_backoff, tail_file
│   └── models.py        # Pydantic models (optional)
├── static/
│   └── index.html       # Main UI (Tailwind CDN)
├── tests/
│   └── e2e/             # Playwright E2E tests
├── scripts/
│   ├── test_commands.txt    # Manual curl verification
│   └── deploy.sh        # Deploy helper
├── CLAUDE.md            # This workflow
├── requirements.txt     # Python deps
├── Procfile             # Render/Railway start command
└── README.md            # Project overview
```