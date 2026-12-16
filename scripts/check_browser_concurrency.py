"""M6a independent browser concurrency/leak pressure check (offline, no key, no .env).

This is NOT one of the golden 30 eval scenarios; it is a standalone local pressure
check. It starts a temporary SQLite fixture app on 127.0.0.1 only (no external
network, no real keys, no .env reads), launches 10 concurrent real Chromium
BrowserSessions, each doing observe + extract on /northshop and closing, then
verifies:
- all 10 sessions observe and extract successfully with no blocked requests;
- fixture audit/orders stay untouched (zero side effects, audit chain valid);
- after close, no browser-session threads or connected browsers linger (grace wait);
- the temporary fixture server thread shuts down cleanly.
On any failure it still cleans up sessions/server and exits non-zero.

Usage: uv run python scripts/check_browser_concurrency.py
"""

from __future__ import annotations

import secrets
import socket
import sys
import tempfile
import threading
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import httpx
import uvicorn

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.agent.browser import BrowserSession  # noqa: E402
from fixture.app import create_app as create_fixture_app  # noqa: E402
from fixture.config import Settings as FixtureSettings  # noqa: E402

CONCURRENCY = 10
LEAK_GRACE_SECONDS = 5.0
BROWSER_THREAD_PREFIX = "browser-session"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        port: int = sock.getsockname()[1]
        return port


def _wait_healthz(base_url: str, timeout: float = 15.0) -> None:
    deadline = time.monotonic() + timeout
    last_error: Exception | None = None
    while time.monotonic() < deadline:
        try:
            response = httpx.get(f"{base_url}/healthz", timeout=1.0)
            if response.status_code == 200:
                return
        except httpx.HTTPError as exc:
            last_error = exc
        time.sleep(0.1)
    raise RuntimeError(f"fixture server did not become healthy: {last_error}")


@contextmanager
def _running_temp_fixture(tmp_dir: Path) -> Iterator[str]:
    db_path = tmp_dir / "fixture-concurrency.db"
    app = create_fixture_app(
        FixtureSettings(
            fixture_database_url=f"sqlite:///{db_path.as_posix()}",
            fixture_approval_secret=secrets.token_urlsafe(24),
            fixture_dev_mode=False,
            fixture_admin_token=secrets.token_urlsafe(24),
        )
    )
    port = _free_port()
    server = uvicorn.Server(
        uvicorn.Config(
            app,
            host="127.0.0.1",
            port=port,
            log_level="warning",
            access_log=False,
        )
    )
    thread = threading.Thread(target=server.run, name="fixture-concurrency", daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{port}"
    try:
        _wait_healthz(base_url)
        yield base_url
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        if thread.is_alive():
            raise RuntimeError("fixture server thread did not stop within 10s")


def _browser_threads() -> list[str]:
    return sorted(
        thread.name
        for thread in threading.enumerate()
        if thread.is_alive() and thread.name.startswith(BROWSER_THREAD_PREFIX)
    )


def _run_one_session(base_url: str) -> dict[str, Any]:
    session = BrowserSession.from_base_url(base_url, timeout_ms=6000)
    try:
        observe = session.observe({"url": f"{base_url}/northshop"})
        if not observe.ok:
            raise RuntimeError(f"observe failed: {observe.error}")
        refs = observe.data.get("refs")
        if not isinstance(refs, list) or not refs:
            raise RuntimeError("observe returned no snapshot refs")
        extract = session.extract({})
        if not extract.ok:
            raise RuntimeError(f"extract failed: {extract.error}")
        if extract.data.get("page_type") != "search":
            raise RuntimeError("extract did not return the search page")
        products = extract.data.get("products")
        if not isinstance(products, list) or not products:
            raise RuntimeError("extract returned no products")
        if session.blocked_requests:
            raise RuntimeError("session recorded blocked requests")
        return {"session_id": session.session_id, "refs": len(refs), "products": len(products)}
    finally:
        session.close()
        if not session.closed or session.browser_connected or session.page_count() != 0:
            raise RuntimeError("browser session did not close cleanly")


def _audit_snapshot(base_url: str) -> tuple[int, bool]:
    audit = httpx.get(f"{base_url}/api/audit", timeout=5.0)
    audit.raise_for_status()
    verify = httpx.get(f"{base_url}/api/audit/verify", timeout=5.0)
    verify.raise_for_status()
    return int(audit.json().get("count", -1)), bool(verify.json().get("valid"))


def main() -> int:
    try:
        with tempfile.TemporaryDirectory(prefix="m6a-browser-concurrency-") as temp:
            with _running_temp_fixture(Path(temp)) as base_url:
                before_count, before_valid = _audit_snapshot(base_url)
                if before_count != 0 or not before_valid:
                    raise RuntimeError(
                        f"unexpected fixture baseline: audit_count={before_count} valid={before_valid}"
                    )
                with ThreadPoolExecutor(
                    max_workers=CONCURRENCY, thread_name_prefix="concurrency-check"
                ) as pool:
                    futures = [
                        pool.submit(_run_one_session, base_url) for _ in range(CONCURRENCY)
                    ]
                    results = [future.result() for future in futures]

                if len(results) != CONCURRENCY:
                    raise RuntimeError(f"expected {CONCURRENCY} session results")
                if len({item["session_id"] for item in results}) != CONCURRENCY:
                    raise RuntimeError("browser sessions did not use distinct session ids")

                after_count, after_valid = _audit_snapshot(base_url)
                if after_count != 0 or not after_valid:
                    raise RuntimeError(
                        "fixture side effects detected: "
                        f"audit_count={after_count} valid={after_valid}"
                    )

                deadline = time.monotonic() + LEAK_GRACE_SECONDS
                lingering = _browser_threads()
                while lingering and time.monotonic() < deadline:
                    time.sleep(0.1)
                    lingering = _browser_threads()
                if lingering:
                    raise RuntimeError(f"lingering browser threads: {len(lingering)}")

        print(
            "browser concurrency check PASS: "
            f"sessions={CONCURRENCY} observe_ok={CONCURRENCY} extract_ok={CONCURRENCY} "
            "side_effect_audit_events=0 lingering_browser_threads=0"
        )
        return 0
    except Exception as exc:
        print(f"browser concurrency check FAIL: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
