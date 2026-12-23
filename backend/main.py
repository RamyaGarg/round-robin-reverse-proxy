import os
import asyncio
import time
import datetime
import uuid
import tempfile
import shutil
import json
import signal
import subprocess
from typing import List, Dict, Optional, Any
from pathlib import Path

import httpx
import websockets

from fastapi import FastAPI, Request, Response, BackgroundTasks, HTTPException, Query
from fastapi.staticfiles import StaticFiles
from fastapi.responses import HTMLResponse, StreamingResponse, JSONResponse
from pydantic import BaseModel

# Robust import for both direct run and module run
try:
    from backend.utils import sse_manager, retry_with_backoff, tail_file
    from backend.models import (
        BrowserStartRequest, BrowserStartResponse,
        BrowserGetUrlResponse, BrowserActionRequest, BrowserActionResponse,
        SessionInfo, SessionsListResponse, HealthResponse
    )
except ImportError:
    from utils import sse_manager, retry_with_backoff, tail_file
    from models import (
        BrowserStartRequest, BrowserStartResponse,
        BrowserGetUrlResponse, BrowserActionRequest, BrowserActionResponse,
        SessionInfo, SessionsListResponse, HealthResponse
    )

app = FastAPI(title="Stateless Browser Control Service")

# --- Middleware: Logging & Error Handling ---
@app.middleware("http")
async def log_requests(request: Request, call_next):
    start_time = time.time()
    try:
        response = await call_next(request)
        process_time = (time.time() - start_time) * 1000
        print(f"INFO: {request.method} {request.url.path} - {response.status_code} ({process_time:.2f}ms)")
        return response
    except Exception as e:
        print(f"ERROR: Unhandled exception on {request.url.path}: {e}")
        return JSONResponse(
            status_code=500,
            content={"error": "Internal Server Error", "detail": str(e)},
        )

# --- In-Memory Session Store ---
# Sessions are stateless - stored in memory only
sessions: Dict[str, Dict[str, Any]] = {}
sessions_lock = asyncio.Lock()


class CDPUnavailableError(Exception):
    """Raised when the CDP endpoint is unreachable."""

# --- Browser Detection & Management ---

def find_browser_executable(browser: str) -> Optional[str]:
    """Find the browser executable path."""
    if browser == "chrome":
        candidates = [
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
            os.path.expanduser(r"~\AppData\Local\Google\Chrome\Application\chrome.exe"),
            "/usr/bin/google-chrome",
            "/usr/bin/google-chrome-stable",
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        ]
    else:  # firefox
        candidates = [
            r"C:\Program Files\Mozilla Firefox\firefox.exe",
            r"C:\Program Files (x86)\Mozilla Firefox\firefox.exe",
            os.path.expanduser(r"~\AppData\Local\Mozilla Firefox\firefox.exe"),
            "/usr/bin/firefox",
            "/Applications/Firefox.app/Contents/MacOS/firefox",
        ]

    for path in candidates:
        if os.path.exists(path):
            return path
    return None


async def get_chrome_cdp_port(process: subprocess.Popen, user_data_dir: str, timeout: float = 10.0) -> Optional[int]:
    """Extract CDP port from Chrome's DevTools endpoint file."""
    start_time = time.time()
    while time.time() - start_time < timeout:
        # Chrome writes the DevTools endpoint to a file in user_data_dir
        devtools_file = Path(user_data_dir) / "DevToolsActivePort"
        if devtools_file.exists():
            try:
                content = devtools_file.read_text().strip().split('\n')
                if len(content) >= 2:
                    port = int(content[0])
                    return port
            except Exception:
                pass
        await asyncio.sleep(0.2)
    return None


# Fixed port used for Firefox's remote debugger server.
FIREFOX_DEBUGGER_PORT = 6000


async def get_firefox_cdp_port(process: subprocess.Popen, user_data_dir: str, timeout: float = 10.0) -> Optional[int]:
    """Return the Firefox remote-debugging port.

    We launch Firefox with a fixed ``-start-debugger-server`` port, so the
    port is known ahead of time. This helper just confirms the process is
    still alive and the debugger socket is listening before we report the
    port as available.
    """
    start_time = time.time()
    while time.time() - start_time < timeout:
        # If the browser died during startup, there is no debugger to use.
        if process.poll() is not None:
            return None
        # Confirm the debugger socket is accepting connections.
        try:
            async with asyncio.wait_for(
                asyncio.open_connection("127.0.0.1", FIREFOX_DEBUGGER_PORT),
                timeout=0.5,
            ) as (reader, writer):
                writer.close()
                await writer.wait_closed()
            return FIREFOX_DEBUGGER_PORT
        except Exception:
            pass
        await asyncio.sleep(0.5)
    return None


async def launch_browser(session_id: str, request: BrowserStartRequest) -> Dict[str, Any]:
    """Launch browser with CDP enabled and return session info."""
    browser_exe = find_browser_executable(request.browser)
    if not browser_exe:
        raise HTTPException(status_code=500, detail=f"{request.browser} executable not found")

    # Create unique user data directory
    user_data_dir = Path(tempfile.gettempdir()) / "browser_sessions" / session_id
    user_data_dir.mkdir(parents=True, exist_ok=True)

    # Build browser command WITHOUT URL argument - we'll navigate via CDP
    if request.browser == "chrome":
        cmd = [
            browser_exe,
            f"--remote-debugging-port=0",  # Auto-assign port
            f"--user-data-dir={user_data_dir}",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-extensions",
            "--disable-plugins",
            "--disable-sync",
            "--disable-background-networking",
            "--disable-default-apps",
            "--disable-popup-blocking",
            "--disable-translate",
            "--metrics-recording-only",
            "--no-report-upload",
            "--disable-background-timer-throttling",
            "--disable-renderer-backgrounding",
            "--disable-device-discovery-notifications",
        ]
        if request.headless:
            cmd.insert(3, "--headless=new")
    else:  # firefox
        # Firefox uses different flags for remote debugging
        profile_dir = user_data_dir / "profile"
        profile_dir.mkdir(exist_ok=True)
        cmd = [
            browser_exe,
            "-profile", str(profile_dir),
            "-start-debugger-server", str(FIREFOX_DEBUGGER_PORT),
            "-no-remote",
            "-new-instance",
        ]
        if request.headless:
            cmd.insert(1, "-headless")

    # Containers without namespace support (Render/Railway) need the
    # browser sandboxes disabled; unset on local dev.
    browser_env = os.environ.copy()
    no_sandbox = os.environ.get("NO_BROWSER_SANDBOX") == "1"
    if no_sandbox and request.browser == "chrome":
        cmd.extend(["--no-sandbox", "--disable-dev-shm-usage"])
    if no_sandbox and request.browser == "firefox":
        browser_env.update({
            "MOZ_DISABLE_CONTENT_SANDBOX": "1",
            "MOZ_DISABLE_GMP_SANDBOX": "1",
            "MOZ_DISABLE_NPAPI_SANDBOX": "1",
        })

    # Launch browser process
    print(f"Launching {request.browser}: {' '.join(cmd[:3])}...")
    process = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,  # Create new process group for cleanup
        env=browser_env,
    )

    # Wait for CDP port to be available
    cdp_port = None
    if request.browser == "chrome":
        cdp_port = await get_chrome_cdp_port(process, str(user_data_dir))
    else:
        cdp_port = await get_firefox_cdp_port(process, str(user_data_dir))

    if cdp_port is None:
        # Cleanup on failure
        try:
            process.terminate()
            await asyncio.sleep(0.5)
            if process.poll() is None:
                process.kill()
        except Exception:
            pass
        shutil.rmtree(user_data_dir, ignore_errors=True)
        raise HTTPException(status_code=500, detail="Failed to establish CDP connection")

    # Navigate to target URL via CDP immediately after connection
    try:
        # First get the WebSocket debugger URL from the HTTP endpoint
        async with httpx.AsyncClient() as client:
            resp = await client.get(f"http://localhost:{cdp_port}/json/version", timeout=5.0)
            version_data = resp.json()
            ws_debugger_url = version_data.get("webSocketDebuggerUrl")

        if not ws_debugger_url:
            raise Exception("No WebSocket debugger URL found")

        async with websockets.connect(ws_debugger_url) as ws:
            # Get targets and find the initial blank page
            await ws.send(json.dumps({
                "id": 1,
                "method": "Target.getTargets",
                "params": {}
            }))
            response = await ws.recv()
            data = json.loads(response)
            targets = data.get("result", {}).get("targetInfos", [])

            # Find the page target to attach to
            page_target = None
            for target in targets:
                if target.get("type") == "page":
                    page_target = target
                    break

            if not page_target:
                raise Exception("No page target found")

            target_id = page_target.get("targetId")

            # Attach to the target
            await ws.send(json.dumps({
                "id": 2,
                "method": "Target.attachToTarget",
                "params": {"targetId": target_id, "flatten": True}
            }))
            response = await ws.recv()
            data = json.loads(response)
            # Session ID is in params.sessionId from Target.attachedToTarget event
            session_id_cdp = data.get("params", {}).get("sessionId") or data.get("result", {}).get("sessionId")

            print(f"CDP: Attached to target {target_id}, session {session_id_cdp}")

            # Enable page domain
            await ws.send(json.dumps({
                "id": 3,
                "method": "Page.enable",
                "params": {},
                "sessionId": session_id_cdp
            }))
            response = await ws.recv()
            print(f"CDP: Page.enable response: {response}")

            # Navigate to the target URL and wait for the load event
            await ws.send(json.dumps({
                "id": 4,
                "method": "Page.navigate",
                "params": {"url": str(request.url)},
                "sessionId": session_id_cdp
            }))
            # Consume CDP messages until Page.loadEventFired (with a timeout),
            # instead of a fixed sleep that may race the actual load.
            loaded = False
            load_deadline = time.time() + 15.0
            while time.time() < load_deadline:
                raw = await asyncio.wait_for(ws.recv(), timeout=max(0.2, load_deadline - time.time()))
                event = json.loads(raw)
                if event.get("id") == 4 and "error" in event:
                    raise Exception(f"Page.navigate failed: {event['error'].get('message', event['error'])}")
                if event.get("method") == "Page.loadEventFired" and event.get("sessionId") == session_id_cdp:
                    loaded = True
                    break
            if not loaded:
                print(f"CDP: load event for session {session_id_cdp} not observed within 15s; proceeding anyway")

    except Exception as e:
        print(f"CDP navigation warning: {e}")
        # Non-fatal - the session is still valid, URL will be available after

    return {
        "session_id": session_id,
        "url": str(request.url),
        "browser": request.browser,
        "headless": request.headless,
        "pid": process.pid,
        "cdp_port": cdp_port,
        "user_data_dir": str(user_data_dir),
        "process": process,
        "status": "running",
        "created_at": datetime.datetime.now(datetime.timezone.utc),
    }


async def get_active_tab_url(cdp_port: int, browser: str) -> str:
    """Get the active tab URL via CDP.

    Raises CDPUnavailableError if the CDP endpoint is unreachable
    (e.g. browser was closed but the process is still alive).
    """
    # First get the WebSocket debugger URL from the HTTP endpoint
    try:
        async with httpx.AsyncClient() as client:
            resp = await client.get(f"http://localhost:{cdp_port}/json/version", timeout=5.0)
            version_data = resp.json()
    except Exception as e:
        raise CDPUnavailableError(f"CDP endpoint unreachable on port {cdp_port}: {e}")

    ws_debugger_url = version_data.get("webSocketDebuggerUrl")
    if not ws_debugger_url:
        print("No WebSocket debugger URL found")
        return "about:blank"

    async with websockets.connect(ws_debugger_url) as ws:
        # Get list of targets (tabs)
        await ws.send(json.dumps({
            "id": 1,
            "method": "Target.getTargets",
            "params": {}
        }))
        response = await ws.recv()
        data = json.loads(response)

        targets = data.get("result", {}).get("targetInfos", [])

        # Find the first page target (type == "page")
        page_target = None
        for target in targets:
            if target.get("type") == "page":
                page_target = target
                break

        if not page_target:
            return "about:blank"

        target_id = page_target.get("targetId")

        # Attach to the target
        await ws.send(json.dumps({
            "id": 2,
            "method": "Target.attachToTarget",
            "params": {"targetId": target_id, "flatten": True}
        }))
        response = await ws.recv()
        data = json.loads(response)
        # Session ID is in params.sessionId from Target.attachedToTarget event
        session_id = data.get("params", {}).get("sessionId") or data.get("result", {}).get("sessionId")

        if not session_id:
            return page_target.get("url", "about:blank")

        # Try Page.getNavigationHistory first
        try:
            await ws.send(json.dumps({
                "id": 3,
                "method": "Page.getNavigationHistory",
                "params": {},
                "sessionId": session_id
            }))
            response = await ws.recv()
            data = json.loads(response)

            if "result" in data:
                current_index = data.get("result", {}).get("currentIndex", -1)
                entries = data.get("result", {}).get("entries", [])
                if 0 <= current_index < len(entries):
                    url = entries[current_index].get("url", page_target.get("url", "about:blank"))
                    if url and url != "about:blank":
                        return url
        except Exception:
            pass

        # Fallback to evaluating location.href
        try:
            await ws.send(json.dumps({
                "id": 4,
                "method": "Runtime.evaluate",
                "params": {"expression": "window.location.href"},
                "sessionId": session_id
            }))
            response = await ws.recv()
            data = json.loads(response)
            url = data.get("result", {}).get("result", {}).get("value")
            if url:
                return url
        except Exception:
            pass

        return page_target.get("url", "about:blank")


async def close_browser_via_cdp(cdp_port: int) -> bool:
    """Close browser via CDP Browser.close command."""
    try:
        # First get the WebSocket debugger URL from the HTTP endpoint
        async with httpx.AsyncClient() as client:
            resp = await client.get(f"http://localhost:{cdp_port}/json/version", timeout=5.0)
            version_data = resp.json()
            ws_debugger_url = version_data.get("webSocketDebuggerUrl")

        if not ws_debugger_url:
            raise Exception("No WebSocket debugger URL found")

        async with websockets.connect(ws_debugger_url) as ws:
            await ws.send(json.dumps({
                "id": 1,
                "method": "Browser.close",
                "params": {}
            }))
            response = await ws.recv()
            return True
    except Exception as e:
        print(f"CDP close error: {e}")
        return False


async def cleanup_session_data(user_data_dir: str) -> bool:
    """Remove user data directory."""
    try:
        shutil.rmtree(user_data_dir, ignore_errors=True)
        return True
    except Exception as e:
        print(f"Cleanup error: {e}")


async def kill_process_tree(process: subprocess.Popen) -> bool:
    """Terminate the browser process tree in a cross-platform way.

    Windows: taskkill /F /T kills the whole tree.
    POSIX: signal the process group started by start_new_session=True.
    """
    if process is None or process.poll() is not None:
        return True
    try:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(process.pid)],
                capture_output=True, check=False,
            )
        else:
            os.killpg(os.getpgid(process.pid), signal.SIGTERM)
            await asyncio.sleep(0.5)
            if process.poll() is None:
                os.killpg(os.getpgid(process.pid), signal.SIGKILL)
        return True
    except Exception as e:
        print(f"Process kill error: {e}")
        return False


# --- Background Task: Session Monitor ---
async def monitor_session(session_id: str):
    """Monitor browser process and update status."""
    while True:
        async with sessions_lock:
            if session_id not in sessions:
                break
            process = sessions[session_id].get("process")

        if process and process.poll() is not None:
            # Process has exited
            async with sessions_lock:
                if session_id in sessions:
                    sessions[session_id]["status"] = "crashed"
            await sse_manager.broadcast({
                "type": "session_update",
                "session_id": session_id,
                "status": "crashed",
                "message": f"Browser process exited with code {process.returncode}"
            })
            break

        await asyncio.sleep(2)

    # Clean up reference
    async with sessions_lock:
        if session_id in sessions:
            sessions[session_id]["process"] = None


# --- API Routes ---

@app.get("/health", response_model=HealthResponse)
async def health():
    active = sum(1 for s in sessions.values() if s.get("status") == "running")
    return HealthResponse(
        status="healthy",
        active_sessions=active,
        timestamp=datetime.datetime.now(datetime.timezone.utc)
    )


@app.get("/events")
async def events_handler():
    """SSE endpoint for real-time session updates."""
    return StreamingResponse(sse_manager.subscribe(), media_type="text/event-stream")


@app.post("/start", response_model=BrowserStartResponse)
async def start_browser(request: BrowserStartRequest, background_tasks: BackgroundTasks):
    """
    Start a new browser session.

    curl -X POST http://localhost:8000/start \
      -H "Content-Type: application/json" \
      -d '{"url": "https://example.com", "browser": "chrome", "headless": true}'
    """
    session_id = uuid.uuid4().hex[:12]

    try:
        session_data = await launch_browser(session_id, request)
        async with sessions_lock:
            sessions[session_id] = session_data

        # Start monitoring task
        background_tasks.add_task(monitor_session, session_id)

        # Broadcast session creation
        await sse_manager.broadcast({
            "type": "session_created",
            "session_id": session_id,
            "url": str(request.url),
            "browser": request.browser,
            "headless": request.headless,
            "pid": session_data["pid"],
            "cdp_port": session_data["cdp_port"]
        })

        return BrowserStartResponse(
            session_id=session_id,
            status="running",
            pid=session_data["pid"],
            cdp_port=session_data["cdp_port"],
            message=f"{request.browser} started successfully"
        )
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to start browser: {str(e)}")


@app.get("/geturl", response_model=BrowserGetUrlResponse)
async def get_url(session_id: str = Query(..., description="Session ID")):
    """
    Get the active tab URL for a session.

    curl "http://localhost:8000/geturl?session_id=abc123"
    """
    async with sessions_lock:
        if session_id not in sessions:
            raise HTTPException(status_code=404, detail="Session not found")
        session = sessions[session_id]

    if session.get("status") != "running":
        raise HTTPException(status_code=400, detail=f"Session is {session.get('status')}")

    cdp_port = session.get("cdp_port")
    browser = session.get("browser")

    if not cdp_port:
        raise HTTPException(status_code=500, detail="CDP port not available")

    try:
        url = await get_active_tab_url(cdp_port, browser)
        return BrowserGetUrlResponse(
            session_id=session_id,
            url=url,
            status=session.get("status", "unknown")
        )
    except CDPUnavailableError as e:
        # Browser's CDP is gone (window closed / renderer lost) even though
        # the status was still 'running'. Record it so callers see a
        # meaningful state instead of a generic error.
        async with sessions_lock:
            if session_id in sessions:
                sessions[session_id]["status"] = "disconnected"
        await sse_manager.broadcast({
            "type": "session_update",
            "session_id": session_id,
            "status": "disconnected",
            "message": str(e)
        })
        raise HTTPException(status_code=409, detail="Browser session is disconnected (CDP unavailable)")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to get URL: {str(e)}")


@app.post("/stop", response_model=BrowserActionResponse)
async def stop_browser(request: BrowserActionRequest):
    """
    Stop a browser session (close browser via CDP).

    curl -X POST http://localhost:8000/stop \
      -H "Content-Type: application/json" \
      -d '{"session_id": "abc123"}'
    """
    session_id = request.session_id

    async with sessions_lock:
        if session_id not in sessions:
            raise HTTPException(status_code=404, detail="Session not found")
        session = sessions[session_id]

    # Try to close via CDP first
    cdp_port = session.get("cdp_port")
    if cdp_port:
        await close_browser_via_cdp(cdp_port)

    # Force terminate process if still running
    process = session.get("process")
    await kill_process_tree(process)

    async with sessions_lock:
        if session_id in sessions:
            sessions[session_id]["status"] = "stopped"
            sessions[session_id]["process"] = None

    await sse_manager.broadcast({
        "type": "session_stopped",
        "session_id": session_id
    })

    return BrowserActionResponse(
        session_id=session_id,
        status="stopped",
        message="Browser stopped successfully"
    )


@app.post("/cleanup", response_model=BrowserActionResponse)
async def cleanup_session(request: BrowserActionRequest):
    """
    Clean up session data (user data dir, cookies, cache).

    curl -X POST http://localhost:8000/cleanup \
      -H "Content-Type: application/json" \
      -d '{"session_id": "abc123"}'
    """
    session_id = request.session_id

    async with sessions_lock:
        if session_id not in sessions:
            raise HTTPException(status_code=404, detail="Session not found")
        session = sessions[session_id]

    # Stop browser first if running
    if session.get("status") == "running":
        cdp_port = session.get("cdp_port")
        if cdp_port:
            await close_browser_via_cdp(cdp_port)

        await kill_process_tree(session.get("process"))

    # Clean up user data directory
    user_data_dir = session.get("user_data_dir")
    if user_data_dir:
        await cleanup_session_data(user_data_dir)

    # Remove session from dictionary
    async with sessions_lock:
        sessions.pop(session_id, None)

    await sse_manager.broadcast({
        "type": "session_cleaned",
        "session_id": session_id
    })

    return BrowserActionResponse(
        session_id=session_id,
        status="cleaned",
        message="Session data cleaned successfully"
    )


@app.get("/sessions", response_model=SessionsListResponse)
async def list_sessions():
    """List all sessions."""
    session_list = []
    for sid, session in sessions.items():
        # Don't expose process object
        safe_session = {k: v for k, v in session.items() if k != "process"}
        safe_session["session_id"] = sid
        session_list.append(SessionInfo(**safe_session))

    return SessionsListResponse(sessions=session_list)


# --- Startup/Shutdown Events ---
@app.on_event("startup")
async def startup_event():
    print("Browser Control Service starting up...")
    # Ensure temp directory exists
    (Path(tempfile.gettempdir()) / "browser_sessions").mkdir(parents=True, exist_ok=True)


@app.on_event("shutdown")
async def shutdown_event():
    print("Shutting down - cleaning up all sessions...")
    for session_id, session in sessions.items():
        await kill_process_tree(session.get("process"))
    # Give processes time to terminate, then force-kill any stragglers
    await asyncio.sleep(1)
    for session_id, session in sessions.items():
        await kill_process_tree(session.get("process"))


# --- Static File Serving ---
if os.path.exists("static"):
    app.mount("/static", StaticFiles(directory="static"), name="static")

@app.get("/", response_class=HTMLResponse)
async def get_index():
    with open("static/index.html", "r", encoding="utf-8") as f:
        return f.read()


if __name__ == "__main__":
    import uvicorn
    port = int(os.environ.get("PORT", 8000))
    uvicorn.run(app, host="0.0.0.0", port=port)