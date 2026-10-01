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


def run_window(settings: Settings, *, path: str = "/", logger: Any = None, state: AppState | None = None,
               title: str = "GW2 Compass", load_data: bool = True,
               placement: str = "placement.json", on_port: Any = None, at_logon: bool = False,
               hide_on_close: bool = False, recorder_program: Any = None,
               size: tuple[int, int] | None = None) -> str | None:
    """Serve and show the window; returns an error description or None when the
    window was closed normally.

    ``load_data`` is off for the health window: its page reads health files, and
    building the item data and the cost graph to show them would cost four
    hundred megabytes and several seconds for nothing.
    """
    state = state or AppState(settings, logger=logger)
    # A window the logon task opened waits for him (block 16, section 7).
    state.waiting_for_him = bool(at_logon)
    # The Compass Recorder's page asks its program to stop, start and show (block 23, 3).
    state.recorder_program = recorder_program
    server = make_server(settings, state)
    port = server.server_address[1]
    url = f"http://127.0.0.1:{port}{path}"
    if load_data:
        # Where the in-game overlay finds this window (overlay 1, section 1): the port, beside the
        # window's other files, for as long as it serves.
        note_the_port(settings, port, state)
    if on_port is not None:
        on_port(port)
    if load_data:
        state.start_background()
    else:
        # The health window on a viewer keeps the local copy current too, so the copy
        # follows the mirror with either window open.
        state.start_copy_keeper()
    thread =threading.Thread(target=server.serve_forever, name="compass-window-server", daemon=True)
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
            from .viewer import cache_root

            loader = webview.ensure_loader(cache_root(settings, "webview2").parent)
            # The X always ends Compass (block 31, section 1): if the engine's Close does
            # not come back, the window's guard stops the data itself and ends the program.
            window = webview.WebViewWindow(loader=loader, user_data_dir=state_path(settings, "window", "engine-profile"),
                                           placement_file=state_path(settings, "window", placement),
                                           title=title, minimised=bool(at_logon), hide_on_close=hide_on_close,
                                           size=size or webview.FIRST_SIZE, log=state.log, stop_data=state.stop)
            # The page asks for a flash through the server, which is in this
            # process: a page cannot reach a window handle by itself.
            state.flash_the_taskbar = window.flash
            # ...and says when its engine drew it (block 34, section 10a).
            state.frame_drawn = window.frame_drawn
            if recorder_program is not None:
                recorder_program.show_window = window.show
                recorder_program.window_visible = window.visible
            error = window.run(url)
    finally:
        if load_data:
            unnote_the_port(settings, state)
        state.stop()
        server.shutdown()
        server.server_close()
    return error


def note_the_port(settings: Settings, port: int, state: Any = None) -> None:
    """The port note written (compass.overlay.write_note); a note that cannot be written is said in the
    window's log and is never why a window does not open."""
    from . import overlay

    try:
        overlay.write_note(settings, port)
    except OSError as exc:
        log = getattr(state, "log", None)
        if log is not None:
            log.warning("the overlay's port note could not be written: %s", exc)


def unnote_the_port(settings: Settings, state: Any = None) -> None:
    """...and removed at the window's exit, when it is still this window's own."""
    from . import overlay

    try:
        overlay.remove_note(settings)
    except OSError as exc:
        log = getattr(state, "log", None)
        if log is not None:
            log.warning("the overlay's port note could not be removed: %s", exc)


__all__ = ["run_window", "browser_command", "note_the_port", "unnote_the_port"]
