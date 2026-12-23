"""Shared fixtures: spawn demo backends + the proxy, and a Playwright page."""
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
PROXY_PORT = 8200
BACKEND_PORTS = (9201, 9202)
BASE_URL = f"http://localhost:{PROXY_PORT}"


def _wait_http(url: str, timeout: float = 30.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url) as r:
                if r.status == 200:
                    return
        except Exception:
            time.sleep(0.4)
    raise RuntimeError(f"{url} not ready after {timeout:.0f}s")


@pytest.fixture(scope="session")
def proxy_server():
    """Two demo echo backends + the proxy, alive for the whole session."""
    procs = []
    for port in BACKEND_PORTS:
        procs.append(subprocess.Popen(
            [sys.executable, "-m", "backend.demo_backend", str(port)],
            cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        ))
    _wait_http(f"http://localhost:{BACKEND_PORTS[0]}/hello")

    env = {**os.environ, "PORT": str(PROXY_PORT)}
    proxy = subprocess.Popen(
        [sys.executable, "-m", "backend.main"],
        cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    _wait_http(f"{BASE_URL}/health")

    yield BASE_URL

    for p in [proxy, *procs]:
        p.terminate()
        try:
            p.wait(timeout=5)
        except subprocess.TimeoutExpired:
            p.kill()


@pytest.fixture()
def page(proxy_server):
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        pg = browser.new_page()
        yield pg
        browser.close()


@pytest.fixture()
def base_url(proxy_server):
    return proxy_server
