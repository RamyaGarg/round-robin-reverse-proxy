# Playwright configuration for E2E tests
# Run: playwright test tests/e2e/
# Install: playwright install chromium

import os

# Base URL for tests (can be overridden with PLAYWRIGHT_BASE_URL)
BASE_URL = os.environ.get("PLAYWRIGHT_BASE_URL", "http://localhost:8000")

# CI detection
IS_CI = os.environ.get("CI", "false").lower() == "true"

config = {
    # Test discovery
    "testDir": "tests/e2e",
    "testMatch": "**/*.e2e.py",  # Match Python test files

    # Timeouts
    "timeout": 30000,          # Per-test timeout (30s)
    "expect": {"timeout": 10000},  # Assertion timeout (10s)
    "globalTimeout": 300000,   # Global timeout for all tests (5min)

    # Parallel execution
    "fullyParallel": True,
    "workers": "50%" if IS_CI else "max",  # Limit workers in CI

    # Retry strategy (e2e pattern: flaky test prevention)
    "retries": 2 if IS_CI else 0,          # Retry 2x in CI, 0 locally
    "retryTimeout": 10000,                 # Timeout per retry

    # Test isolation - each test gets fresh context
    "use": {
        "baseURL": BASE_URL,
        "trace": "on-first-retry",         # Trace on first retry for debugging
        "screenshot": "only-on-failure",   # Screenshot on failure
        "video": "retain-on-failure",      # Video on failure
        "headless": True,
        "viewport": {"width": 1280, "height": 720},
        "ignoreHTTPSErrors": True,
        "actionTimeout": 10000,
        "navigationTimeout": 20000,
    },

    # Browser projects
    "projects": [
        {
            "name": "chromium",
            "use": {"browserName": "chromium"},
        },
        # Uncomment for cross-browser testing
        # {"name": "firefox", "use": {"browserName": "firefox"}},
        # {"name": "webkit", "use": {"browserName": "webkit"}},
    ],

    # Reporters
    "reporter": [
        ["list", {"printSteps": True}],   # Console output with steps
        ["html", {"outputFolder": "playwright-report", "open": "never"}],  # HTML report
        ["json", {"outputFile": "test-results/results.json"}],  # JSON for CI
    ],

    # Output directories
    "outputDir": "test-results/",

    # Global setup/teardown (optional - for auth, test data, etc.)
    # "globalSetup": "tests/e2e/global_setup.py",
    # "globalTeardown": "tests/e2e/global_teardown.py",

    # Expect snapshot updates (for visual regression)
    "updateSnapshots": "missing",

    # Forbid only test() - use test.describe.serial for ordered tests
    "forbidOnly": IS_CI,
}

# Additional config for pytest-playwright if used
pytest_config = {
    "playwright_browsers": ["chromium"],
    "playwright_headless": True,
    "playwright_slowmo": 0,
}