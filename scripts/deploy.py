#!/usr/bin/env python3
"""
Deploy Script: Push to GitHub, create PR, merge, deploy to Render/Railway, generate docs
Run: python scripts/deploy.py

Requires: gh CLI authenticated (gh auth login)
"""
import os
import subprocess
import sys
import json
from pathlib import Path
from datetime import datetime

REPO_ROOT = Path(__file__).parent.parent

def run_cmd(cmd: str, cwd=None, check=True) -> subprocess.CompletedProcess:
    """Run command and return result"""
    print(f"  $ {cmd}")
    result = subprocess.run(cmd, shell=True, cwd=cwd or REPO_ROOT, capture_output=True, text=True)
    if result.stdout:
        print(f"  {result.stdout.strip()}")
    if result.stderr and check:
        print(f"  [WARN] {result.stderr.strip()}")
    if check and result.returncode != 0:
        raise RuntimeError(f"Command failed: {cmd}")
    return result


def check_gh_auth() -> bool:
    """Check if gh CLI is authenticated"""
    result = run_cmd("gh auth status", check=False)
    return result.returncode == 0


def get_repo_info() -> tuple[str, str]:
    """Get GitHub owner/repo from git remote"""
    result = run_cmd("git remote get-url origin", check=False)
    if result.returncode != 0:
        return None, None

    url = result.stdout.strip()
    # Handle both https and ssh URLs
    if "github.com" in url:
        if url.startswith("git@"):
            # git@github.com:owner/repo.git
            parts = url.split(":")[1].replace(".git", "").split("/")
        else:
            # https://github.com/owner/repo.git
            parts = url.replace(".git", "").split("/")[-2:]
        return parts[0], parts[1]
    return None, None


def ensure_git_clean():
    """Check for uncommitted changes"""
    result = run_cmd("git status --porcelain", check=False)
    if result.stdout.strip():
        print("  [WARN] Uncommitted changes detected")
        run_cmd("git add -A")
        run_cmd('git commit -m "chore: auto-commit before deploy"')
        print("  [OK] Committed changes")


def push_to_github(branch: str = "main") -> bool:
    """Push current branch to GitHub"""
    try:
        run_cmd(f"git push origin {branch}")
        return True
    except RuntimeError:
        return False


def create_pr(base: str = "main") -> str | None:
    """Create PR and return PR number"""
    # Check if we're on a feature branch
    result = run_cmd("git branch --show-current")
    current_branch = result.stdout.strip()

    if current_branch == base:
        print(f"  Already on {base}, skipping PR creation")
        return None

    result = run_cmd(f"gh pr create --base {base} --head {current_branch} --title 'Deploy: {current_branch}' --body 'Auto-generated PR for deployment' --json number", check=False)
    if result.returncode == 0:
        pr_data = json.loads(result.stdout.strip())
        pr_number = pr_data.get("number")
        print(f"  [OK] Created PR #{pr_number}")
        return str(pr_number)
    return None


def merge_pr(pr_number: str) -> bool:
    """Merge PR via GitHub CLI"""
    result = run_cmd(f"gh pr merge {pr_number} --merge --delete-branch", check=False)
    return result.returncode == 0


def verify_deployment(url: str) -> bool:
    """Verify deployed URL responds"""
    import urllib.request
    import urllib.error
    try:
        req = urllib.request.Request(f"{url}/health", headers={'User-Agent': 'deploy-script'})
        with urllib.request.urlopen(req, timeout=10) as response:
            return response.status == 200
    except urllib.error.HTTPError as e:
        print(f"  [WARN] Health check failed: HTTP {e.code}")
        return False
    except Exception as e:
        print(f"  [WARN] Health check failed: {e}")
        return False


def generate_docs(deployed_url: str | None) -> Path:
    """Generate DOCS.md with features and deployed link"""
    docs_path = REPO_ROOT / "DOCS.md"

    # Get API endpoints from main.py
    main_py = (REPO_ROOT / "backend" / "main.py").read_text()
    endpoints = []
    for line in main_py.splitlines():
        if line.strip().startswith("@app."):
            endpoints.append(line.strip())

    owner, repo = get_repo_info()

    content = f"""# {repo.replace('-', ' ').title()} - Documentation

**Deployed URL**: {deployed_url or "Not yet deployed"}
**Generated**: {datetime.now().strftime("%Y-%m-%d %H:%M:%S")}
**Repository**: {owner}/{repo}

---

## 🎯 Overview

Built for 75-minute machine coding interviews. Demonstrates:

- **FastAPI** backend with async background tasks
- **Server-Sent Events (SSE)** for real-time UI updates
- **Exponential backoff retry** for resilient operations
- **Vanilla JS + Tailwind CDN** frontend (zero build step)
- **Single-service deployment** (backend serves static assets)

---

## ✨ Features

| Feature | Description |
|---------|-------------|
| **Real-time Updates** | SSE stream shows status changes instantly |
| **Live Data Display** | Track all operations with status badges |
| **Event Log Console** | Raw SSE event stream for debugging |
| **Multi-tab Sync** | Open multiple tabs - all stay in sync via SSE |
| **Health Endpoint** | `/health` for load balancer checks |

---

## 🔌 API Endpoints

"""

    for ep in endpoints:
        content += f"- `{ep}`\n"

    content += f"""

---

## 🏗 Architecture

```
┌─────────────┐     REST POST      ┌─────────────┐     SSE      ┌─────────────┐
│   Browser   │ ──────────────────▶ │  FastAPI    │ ────────────▶ │   Browser   │
│  (Client)   │  /api/command      │  (Backend)  │  /events      │  (Client)   │
└─────────────┘                    └──────┬──────┘               └─────────────┘
                                          │
                              ┌───────────┴───────────┐
                              ▼                       ▼
                        ┌─────────────┐         ┌─────────────┐
                        │ In-Memory   │         │ Background  │
                        │ Data Store  │         │ Workers     │
                        │ (Dict)      │         │ (Retry)     │
                        └─────────────┘         └─────────────┘
```

---

## 🚀 Local Development

```bash
# Install dependencies
pip install -r requirements.txt

# Start server
python backend/main.py

# Open http://localhost:8000
```

---

## 🧪 Testing

```bash
# Manual verification (see scripts/test_commands.txt)
curl http://localhost:8000/health

# E2E Tests (Playwright)
playwright install
playwright test tests/e2e/
```

---

## 📦 Deployment

### Render
1. Connect GitHub repo to Render
2. Build Command: `pip install -r requirements.txt`
3. Start Command: `python backend/main.py`
4. Auto-deploys on push to `main`

### Railway
1. Connect GitHub repo to Railway
2. Auto-detects Python, uses `Procfile`
3. Auto-deploys on push to `main`

### Environment Variables
| Variable | Default | Description |
|----------|---------|-------------|
| `PORT` | `8000` | Port to bind (auto-set by platform) |

---

## 📁 Project Structure

```
{repo}/
├── backend/
│   ├── main.py          # FastAPI app
│   ├── utils.py         # SSEManager, retry_with_backoff, tail_file
│   └── models.py        # Pydantic models (if needed)
├── static/
│   └── index.html       # Tailwind + vanilla JS UI
├── tests/
│   └── e2e/             # Playwright E2E tests
├── scripts/
│   ├── test_commands.txt    # Manual curl tests
│   ├── code_review.py       # Code cleanup
│   ├── setup_project.py     # Project initialization
│   └── deploy.py            # This script
├── CLAUDE.md            # 6-phase workflow
├── requirements.txt     # Python deps
├── Procfile             # Start command
└── README.md            # Quick start
```

---

## 🔧 Extending the Starter

### Add SQLite Persistence
```python
# backend/main.py
import sqlite3
conn = sqlite3.connect("jobs.db", check_same_thread=False)
```

### Add Authentication
```python
# middleware
@app.middleware("http")
async def auth_middleware(request: Request, call_next):
    token = request.headers.get("Authorization")
    # validate...
```

### Add More Endpoints
Follow the pattern in `main.py`:
```python
@app.get("/api/new-endpoint")
async def new_endpoint():
    return {{"data": "value"}}
```

---

## 📝 License

MIT - Use freely for interviews and learning.
"""

    docs_path.write_text(content, encoding='utf-8')
    print(f"  [OK] Generated {docs_path}")
    return docs_path


def main():
    print("[DEPLOY] Deploy & Document Pipeline")
    print("=" * 50)

    # Check gh auth
    if not check_gh_auth():
        print("  [WARN] GitHub CLI not authenticated. Run: gh auth login")
        print("  Continuing with local steps only...")

    # Ensure clean git state
    ensure_git_clean()

    # Get current branch
    result = run_cmd("git branch --show-current")
    current_branch = result.stdout.strip()
    print(f"  Current branch: {current_branch}")

    # Push to GitHub
    print("\n[PUSH] Pushing to GitHub...")
    if not push_to_github(current_branch):
        print("  [WARN] Push failed (maybe no upstream)")
        run_cmd(f"git push -u origin {current_branch}")

    # Create PR if on feature branch
    pr_number = None
    if current_branch != "main":
        print("\n[PR] Creating PR...")
        pr_number = create_pr()
        if pr_number:
            print("\n[MERGE] Merging PR...")
            merge_pr(pr_number)

    # Deploy info
    print("\n[DEPLOY] Deployment")
    print("  Render: Auto-deploys on push to main (connect repo at render.com)")
    print("  Railway: Auto-deploys on push to main (connect repo at railway.app)")

    # Try to get deployed URL (placeholder for now)
    deployed_url = None
    owner, repo = get_repo_info()
    if owner and repo:
        deployed_url = f"https://{repo}.onrender.com"  # Render default pattern

    # Verify if URL provided
    if deployed_url:
        print(f"\n[VERIFY] Verifying deployment at {deployed_url}...")
        if verify_deployment(deployed_url):
            print("  [OK] Deployment verified!")
        else:
            print("  [WARN] Deployment not ready yet (may take a few minutes)")
            deployed_url = None

    # Generate docs
    print("\n[DOCS] Generating documentation...")
    docs_path = generate_docs(deployed_url)

    print("\n" + "=" * 50)
    print("[OK] Deploy pipeline complete!")
    print(f"[DOCS] Documentation: {docs_path}")
    if deployed_url:
        print(f"[LIVE] Live URL: {deployed_url}")
    else:
        print("[LIVE] Deploy manually: Connect repo to Render/Railway, push to main")


if __name__ == "__main__":
    main()