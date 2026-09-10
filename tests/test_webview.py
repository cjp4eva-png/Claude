"""The Compass window: the engine loader's install, and the browser fallback's command line."""

from __future__ import annotations

import hashlib
import io
import json
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from compass import webview
from compass.window import browser_command

from tests.compass_support import temp_root


def package(blob: bytes) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(webview.LOADER_MEMBER, blob)
        archive.writestr("LICENSE.txt", "Copyright (C) Microsoft Corporation. BSD.")
    return buffer.getvalue()


class LoaderTests(unittest.TestCase):
    def test_the_loader_is_fetched_once_checked_and_recorded(self) -> None:
        root = temp_root()
        blob = b"not really a dll, but hashed like one"
        calls: list[str] = []

        def fetch(url: str) -> bytes:
            calls.append(url)
            return package(blob)

        with mock.patch.object(webview, "LOADER_SHA256", hashlib.sha256(blob).hexdigest()):
            path = webview.ensure_loader(root, fetch=fetch)
            self.assertEqual(blob, path.read_bytes())
            manifest = json.loads((path.parent / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(webview.LOADER_VERSION, manifest["version"])
            self.assertTrue((path.parent / "LICENSE.txt").is_file())
            webview.ensure_loader(root, fetch=fetch)
        self.assertEqual(1, len(calls), "already right on disk: not fetched again")

    def test_a_wrong_hash_is_refused_and_nothing_is_installed(self) -> None:
        root = temp_root()
        with self.assertRaises(RuntimeError):
            webview.ensure_loader(root, fetch=lambda url: package(b"tampered"))
        self.assertFalse(webview.loader_path(root).exists())

    def test_vtable_positions_match_the_pinned_header(self) -> None:
        # From WebView2.h 1.0.2903.40: the slots the host calls.  A change here means the pinned
        # loader version changed and the header was re-read.
        self.assertEqual((3, 6, 25, 5, 3), (webview.ENV_CREATE_CONTROLLER, webview.CTRL_PUT_BOUNDS,
                                            webview.CTRL_GET_COREWEBVIEW2, webview.WV_NAVIGATE, webview.WV_GET_SETTINGS))


class BrowserFallbackTests(unittest.TestCase):
    def test_a_chromium_browser_opens_in_app_mode_with_sound_allowed(self) -> None:
        command = browser_command(r"C:\Program Files\Google\Chrome\Application\chrome.exe", "http://127.0.0.1:1234/item/1", Path(r"C:\x\profile"))
        self.assertEqual("--app=http://127.0.0.1:1234/item/1", command[1])
        self.assertIn("--autoplay-policy=no-user-gesture-required", command)
        self.assertIn("--disable-background-timer-throttling", command)

    def test_firefox_has_no_app_mode_and_gets_a_plain_window(self) -> None:
        command = browser_command(r"C:\Program Files\Mozilla Firefox\firefox.exe", "http://127.0.0.1:1/", Path(r"C:\x"))
        self.assertEqual("--new-window", command[1])


if __name__ == "__main__":
    unittest.main()
