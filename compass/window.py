"""Open the Compass window: start the local server, open the page in the
Windows web engine (or a chosen browser in app mode), serve until the window
closes."""

from __future__ import annotations

import subprocess
import threading
from pathlib import Path
from typing import Any

from gw2api.settings import Settings

from .server import AppState, make_server
from .graph.factory import state_path
from . import webview


def browser_command(browser: str, url: str, profile: Path) -> list[str]:
    """A browser in app mode: no address bar, no tabs, its own profile so the
    window's place is remembered, sounds allowed without a click."""
    name = Path(browser).name.lower()
    if "firefox" in name:
        # Firefox has no app mode; a plain new window is the nearest it offers.
        return [browser, "--new-window", url, "-P", "GW2Compass", "-no-remote"]
    return [browser, f"--app={url}", f"--user-data-dir={profile}", "--no-first-run", "--no-default-browser-check",
            *webview.BROWSER_ARGUMENTS.split()]


def run_window(settings: Settings, *, path: str = "/", logger: Any = None, state: AppState | None = None) -> str | None:
    """Serve and show the window; returns an error description or None when the
    window was closed normally."""
    state = state or AppState(settings, logger=logger)
    server = make_server(settings, state)
    port = server.server_address[1]
    url = f"http://127.0.0.1:{port}{path}"
    state.start_background()
    thread = threading.Thread(target=server.serve_forever, name="compass-window-server", daemon=True)
    thread.start()
    error: str | None = None
    try:
        if settings.window.browser:
            browser = settings.window.browser
            if not Path(browser).is_file():
                return f"window.browser points at {browser}, which does not exist"
            profile = state_path(settings, "window", "browser-profile")
            profile.mkdir(parents=True, exist_ok=True)
            process = subprocess.Popen(browser_command(browser, url, profile))
            process.wait()
        else:
            if webview.runtime_installed() is None:
                return ("the Windows web engine (WebView2 runtime) is not installed on this computer; install it from "
                        f"{webview.RUNTIME_DOWNLOAD}, or set window.browser to a browser to use instead")
            loader = webview.ensure_loader(settings.reference.directory)
            window = webview.WebViewWindow(loader=loader, user_data_dir=state_path(settings, "window", "engine-profile"),
                                           placement_file=state_path(settings, "window", "placement.json"))
            error = window.run(url)
    finally:
        state.stop()
        server.shutdown()
        server.server_close()
    return error


__all__ = ["run_window", "browser_command"]
