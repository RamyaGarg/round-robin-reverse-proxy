"""E2E flows: control plane, round-robin data plane, failover, UI + SSE, multi-tab."""
import json
import urllib.request

import pytest

DEAD_PORT = 9299  # nothing listens here
BACKENDS = ("127.0.0.1:9201", "127.0.0.1:9202")


def http(method: str, base: str, path: str, body: dict | None = None):
    """Tiny sync client for the API (avoids an extra dep)."""
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        f"{base}{path}", data=data, method=method,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req) as r:
        raw = r.read()
        return r.status, json.loads(raw) if raw else None


def create_pool(base: str, name: str, backend_prefix: str = "/v1", backends=None) -> tuple[str, str]:
    """Create a pool under a per-test /proxy/<name> prefix; returns (pool_id, prefix)."""
    backends = backends or [
        {"host": "127.0.0.1", "port": 9201},
        {"host": "127.0.0.1", "port": 9202},
    ]
    prefix = f"/proxy/{name}"
    _, pool = http("POST", base, "/api/pools",
                   {"name": name, "path_prefix": prefix, "backend_prefix": backend_prefix,
                    "backends": backends})
    return pool["id"], prefix


def proxy_get(base: str, path: str) -> tuple[int, dict, bytes]:
    with urllib.request.urlopen(f"{base}{path}") as r:
        return r.status, dict(r.headers), r.read()


def get_header(headers: dict, name: str):
    """Case-insensitive header lookup (uvicorn lowercases some wire headers)."""
    for k, v in headers.items():
        if k.lower() == name.lower():
            return v
    return None


# ---------------------------------------------------------------- control plane

def test_create_pool_and_round_robin(base_url):
    pid, prefix = create_pool(base_url, "api")
    seen = [get_header(proxy_get(base_url, f"{prefix}/items")[1], "X-Proxy-Backend") for _ in range(4)]
    # Two backends → strict alternation starting from a fresh cursor.
    assert seen[0] != seen[1] and seen[2] == seen[0] and seen[3] == seen[1]
    assert sorted({seen[0], seen[1]}) == sorted(BACKENDS)
    # Path rewrite: /proxy/api/items → backend /v1/items (demo backend's route).
    assert b"demo-backend" in proxy_get(base_url, f"{prefix}/items")[2]
    # Control plane visible after the pool existed.
    _, pools = http("GET", base_url, "/api/pools")
    assert any(p["id"] == pid for p in pools)


def test_failover_reports_dead_backend(base_url):
    pid, prefix = create_pool(base_url, "fail", backend_prefix="",
                              backends=[{"host": "127.0.0.1", "port": DEAD_PORT},
                                         {"host": "127.0.0.1", "port": 9201}])
    status, headers, _ = proxy_get(base_url, f"{prefix}/hello")
    assert status == 200
    assert get_header(headers, "X-Proxy-Backend") == "127.0.0.1:9201"
    failed = json.loads(get_header(headers, "X-Proxy-Failed") or "[]")
    assert any(str(DEAD_PORT) in f for f in failed)


def test_unknown_prefix_503(base_url):
    with pytest.raises(urllib.error.HTTPError) as e:
        proxy_get(base_url, "/proxy/does-not-exist/x")
    assert e.value.code == 503


def test_stats_and_recent(base_url):
    _, prefix = create_pool(base_url, "stats")
    proxy_get(base_url, f"{prefix}/items")
    _, stats = http("GET", base_url, "/api/stats")
    assert stats["total_requests"] >= 1
    _, recent = http("GET", base_url, "/api/recent?limit=5")
    assert recent and recent[0]["method"] == "GET" and recent[0]["path"].startswith("/proxy/")


# ---------------------------------------------------------------- UI + SSE

def test_ui_create_pool_sees_live_traffic(base_url, page):
    page.goto(base_url)
    # SSE badge goes Live.
    page.wait_for_selector("#sse-status-text:has-text('Live')", timeout=10_000)

    # Create a pool through the form; point the pre-filled rows at the
    # test-session backends (9201/9202) so the pool actually has live peers.
    page.fill("#pool-name", "ui-pool")
    page.fill("#pool-path-prefix", "/proxy/ui")
    page.fill("#pool-backend-prefix", "/v1")
    rows = page.locator("#backend-rows .backend-row")
    rows.nth(0).locator("input").nth(1).fill("9201")
    rows.nth(1).locator("input").nth(1).fill("9202")
    page.click("[data-testid='create-pool-btn']")
    page.wait_for_selector(".pool-card:has-text('ui-pool')", timeout=10_000)

    # Drive a proxied request and watch it appear in the live traffic table.
    proxy_get(base_url, "/proxy/ui/items")
    row = page.wait_for_selector("#traffic-body tr:has-text('/proxy/ui/items')", timeout=10_000)
    assert row.is_visible()

    # Stats card picked up the request (SSE-triggered refresh).
    page.wait_for_function(
        "document.getElementById('stat-total').textContent !== '–' && "
        "document.getElementById('stat-total').textContent !== '0'",
        timeout=10_000,
    )


def test_multi_tab_pool_sync(base_url, page):
    """Pool created in tab 1 shows up in tab 2 via the SSE pool_changed event."""
    page2 = page.context.browser.new_context().new_page()
    page.goto(base_url)
    page2.goto(base_url)
    page.wait_for_selector("#sse-status-text:has-text('Live')")
    page2.wait_for_selector("#sse-status-text:has-text('Live')")

    page.fill("#pool-name", "shared")
    page.fill("#pool-path-prefix", "/proxy/shared")
    page.click("[data-testid='create-pool-btn']")
    page.wait_for_selector(".pool-card:has-text('shared')")

    # Tab 2 should re-render its pool list from the broadcast event.
    page2.wait_for_selector(".pool-card:has-text('shared')", timeout=10_000)
    assert page2.query_selector(".pool-card:has-text('shared')") is not None


def test_sse_reconnect_replays(base_url, page):
    """Prior request events replay to a fresh /events subscriber (ring buffer)."""
    page.goto(base_url)
    page.wait_for_selector("#sse-status-text:has-text('Live')")
    _, prefix = create_pool(base_url, "replay")
    proxy_get(base_url, f"{prefix}/items")

    # Leave and come back: the new EventSource has no Last-Event-ID, so the
    # server replays its last 50 events — the request above must reappear.
    page.goto("about:blank")
    page.goto(base_url)
    page.wait_for_selector("#sse-status-text:has-text('Live')", timeout=15_000)
    row = page.wait_for_selector("#traffic-body tr:has-text('/proxy/replay/items')", timeout=10_000)
    assert row.is_visible()
