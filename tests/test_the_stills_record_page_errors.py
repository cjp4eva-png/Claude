"""Block 25, section 3: the stills harness records every page error (list item 142).

The check of block 24 once saw the Drops tab drawn half - the filter row, the tick box
and two empty date boxes, then nothing - in a harness that recorded no page error, and
could not say why.  The stills tool now puts a recorder into every page before the
page's own scripts run: every window.onerror (a script or picture that did not load
among them), every unhandled rejection, every console.error, and every fetch that fails
or answers not-ok; each still's line in stills-run.txt says "page errors: 0" or lists
them."""

from __future__ import annotations

import base64
import json
import unittest
from unittest import mock

from tests.compass_support import temp_root
from tools import take_the_stills as stills


class FakePage:
    asked: list = []

    def __init__(self, url: str) -> None:
        self.sock = mock.Mock()

    def ask(self, method: str, **params):  # noqa: ANN201
        FakePage.asked.append(method)
        if method == "Page.captureScreenshot":
            return {"data": base64.b64encode(b"a png").decode()}
        return {}

    called_off = 0

    def js(self, script: str):  # noqa: ANN201
        if "__pageErrors" in script:
            return FakePage.errors
        if "__calledOff" in script:
            return FakePage.called_off
        return True


def answered(request, timeout=None):  # noqa: ANN001, ANN201
    url = request.full_url if hasattr(request, "full_url") else str(request)
    body = json.dumps({"id": "t1", "webSocketDebuggerUrl": "ws://127.0.0.1:1/devtools/page/t1"}) \
        if "/json/new" in url else "{}"
    return mock.Mock(read=lambda: body.encode())


class TheStillsRecordPageErrorsTests(unittest.TestCase):
    def take(self, errors: list, called_off: int = 0) -> str:
        FakePage.asked, FakePage.errors, FakePage.called_off = [], errors, called_off
        into = temp_root()
        with mock.patch.object(stills, "Devtools", FakePage), \
                mock.patch.object(stills.urllib.request, "urlopen", side_effect=answered), \
                mock.patch.object(stills.time, "sleep"), mock.patch("builtins.print"):
            self.assertEqual(0, stills.take("http://127.0.0.1:1", into, [("6-drops.png", "/", "", "true")]))
        return (into / "stills-run.txt").read_text(encoding="utf-8")

    def test_the_recorder_is_in_before_the_page_is_opened(self) -> None:
        self.take([])
        self.assertLess(FakePage.asked.index("Page.addScriptToEvaluateOnNewDocument"),
                        FakePage.asked.index("Page.navigate"))

    def test_each_stills_line_says_page_errors_0(self) -> None:
        self.assertRegex(self.take([]), r"^6-drops\.png: 5 bytes; page errors: 0\n$")

    def test_or_lists_them(self) -> None:
        said = self.take([{"kind": "did not load", "text": "SCRIPT http://127.0.0.1:1/static/money.js"},
                          {"kind": "unhandledrejection", "text": "TypeError: compassMoney is undefined"}])
        self.assertIn("page errors: 2: did not load: SCRIPT http://127.0.0.1:1/static/money.js; "
                      "unhandledrejection: TypeError: compassMoney is undefined", said)

    def test_a_question_the_page_called_off_is_counted_apart(self) -> None:
        # Block 26, section 1: the Drops tab calls off a question a newer one replaces
        # (its AbortController) - the page working, not a page error.
        self.assertRegex(self.take([], called_off=2),
                         r"^6-drops\.png: 5 bytes; page errors: 0; questions the page called off itself: 2\n$")
        self.assertIn('err.name === "AbortError"', stills.PAGE_ERRORS)

    def test_the_recorder_hears_the_four_kinds(self) -> None:
        for kind in ('"error"', '"unhandledrejection"', "console.error", '"fetch not ok"', '"fetch failed"',
                     '"did not load"'):
            self.assertIn(kind, stills.PAGE_ERRORS)


if __name__ == "__main__":
    unittest.main()
