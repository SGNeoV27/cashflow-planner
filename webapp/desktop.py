"""Run the app in its own desktop window instead of a browser.

This is what the Windows program starts. It runs the same local web app as
``python -m webapp`` on 127.0.0.1 and shows it in a native window (Microsoft
Edge WebView2 on Windows, which is built in to Windows 10 and 11). Client
records stay in the same encrypted file, ``~/CashflowPlanner/clients.db``.

    python -m webapp.desktop            open the window
    python -m webapp.desktop --check    start the server, check it answers, exit

``--check`` needs no window, so the Windows build can test the packaged
program on a build machine.
"""

from __future__ import annotations

import argparse
import logging
import os
import socket
import sys
import threading
import time
import urllib.request
from pathlib import Path

import uvicorn

APP_NAME = "Footes Cashflow Forecast & IHT"
PREFERRED_PORT = 8765
HOME = Path(os.environ.get("CASHFLOW_HOME", Path.home() / "CashflowPlanner"))
log = logging.getLogger("cashflow.desktop")


def _setup_logging() -> None:
    """A windowed program has no console, so send output to a log file."""
    logs = HOME / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    if sys.stdout is None or sys.stderr is None or getattr(sys, "frozen", False):
        stream = open(logs / "desktop.log", "a", encoding="utf-8", buffering=1)
        sys.stdout = sys.stdout or stream
        sys.stderr = sys.stderr or stream
        handler: logging.Handler = logging.StreamHandler(stream)
    else:
        handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)


def _free_port() -> int:
    """Use the usual port when it is free, so saved settings (such as the
    adviser name on reports) are kept between runs. Otherwise any free port."""
    for port in (PREFERRED_PORT, 0):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
            except OSError:
                continue
            return s.getsockname()[1]
    raise RuntimeError("No free port on 127.0.0.1")


def start_server(port: int) -> uvicorn.Server:
    """Start the local web app in a background thread and wait until it answers."""
    from webapp.app import app  # imported here so --help stays quick

    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_config=None, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, name="uvicorn", daemon=True)
    thread.start()
    deadline = time.monotonic() + 30
    while not server.started:
        if not thread.is_alive() or time.monotonic() > deadline:
            raise RuntimeError("The app's local server did not start")
        time.sleep(0.05)
    return server


def check(port: int) -> int:
    """Smoke test for the packaged program: the page, the static files and
    the built-in reports must all be reachable. Returns an exit code."""
    server = start_server(port)
    base = f"http://127.0.0.1:{port}"
    try:
        for path in ("/", "/static/app.js", "/static/chart.umd.js", "/api/import/template"):
            with urllib.request.urlopen(base + path, timeout=30) as r:
                body = r.read()
                if r.status != 200 or not body:
                    raise RuntimeError(f"{path} returned {r.status}")
                print(f"ok  {path}  {len(body):,} bytes")
        # Render the sample report end to end, which needs the fonts and logo.
        from cashflow_engine.serialize import loads
        from reporting import build, render_pdf, render_xlsx

        root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
        plan = loads((root / "examples" / "voyant_baseline.json").read_text(encoding="utf-8"))
        data = build(plan)
        print(f"ok  sample PDF report  {len(render_pdf(data)):,} bytes")
        print(f"ok  sample Excel export  {len(render_xlsx(data)):,} bytes")
        from cashflow_engine.iht_scenarios import apply_iht_scenario, suggested_iht_scenarios
        from reporting import build_iht, render_iht_pdf

        plans = [plan] + [apply_iht_scenario(plan, sc) for sc in suggested_iht_scenarios(plan)]
        print(f"ok  sample IHT report  {len(render_iht_pdf(build_iht(plans))):,} bytes")
        print("CHECK PASSED")
        return 0
    finally:
        server.should_exit = True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog=APP_NAME, description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="start the server, check it answers, then exit")
    args = parser.parse_args(argv)

    _setup_logging()
    port = _free_port()
    if args.check:
        return check(port)

    import webview  # pywebview

    # Reports are saved to Documents\\Footes reports and opened in the PDF viewer.
    os.environ["CASHFLOW_DESKTOP"] = "1"
    log.info("Starting %s on 127.0.0.1:%s", APP_NAME, port)
    server = start_server(port)
    # Reports and the import template are offered with a Save As box.
    webview.settings["ALLOW_DOWNLOADS"] = True
    webview.create_window(
        APP_NAME,
        f"http://127.0.0.1:{port}/",
        width=1400,
        height=900,
        min_size=(1000, 650),
        text_select=True,
        confirm_close=False,
    )
    storage = HOME / "window"
    storage.mkdir(parents=True, exist_ok=True)
    try:
        # private_mode=False keeps small window settings (such as the adviser
        # name typed for reports) between runs. Client records are never
        # stored here: they stay in the encrypted clients.db.
        webview.start(private_mode=False, storage_path=str(storage))
    finally:
        server.should_exit = True
        log.info("Window closed, stopping")
    return 0


if __name__ == "__main__":
    sys.exit(main())
