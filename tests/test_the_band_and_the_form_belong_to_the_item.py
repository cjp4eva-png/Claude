"""(Block 10, sections 4 and 5) The whole window, driven in a real browser.

Three faults of his first night, all of them in the Item screen and all of them
about something outliving the item it was about:

* "← Back to Warbringer's plan" did nothing on any item: the plan reloaded into
  a screen nobody could see, because the handler pushed the address and reloaded
  but never showed the Projects screen;
* the purple "You came here from the plan" band stayed on every item he opened
  afterwards - on an Ancient Bone opened from the Market screen, for a project
  that had been removed;
* the watch form stayed on the page filled in for a Glob of Ectoplasm while an
  Ancient Bone was on screen, "Watch it" answered "You already watch Glob of
  Ectoplasm for that", and "Watch this item" did nothing because the button was
  still disabled.

So the real index.html, the real modules, and a fake server: the page is driven
through opening an item from a plan, opening another from the search box, and
opening the watch form on one item and another item after it.
"""

from __future__ import annotations

import contextlib
import functools
import http.server
import json
import shutil
import socketserver
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

from compass.screens.watches import form_words
from tests.page_files import page_files
from tests.test_the_map_engine_redraws import WEB, edge

#: What the fake server answers.  Only what these three journeys touch.
ITEM_ONE = {
    "item": {"id": 19721, "name": "Glob of Ectoplasm", "rarity": "Rare", "type": "CraftingMaterial",
             "icon": "", "chat_link": "[&AgEBAAAA]", "tradable": True},
    "tiles": {}, "freshness": {"prices_text": "just now"}, "book": {"buys": [], "sells": []},
    "projects": ["Warbringer"], "safe_to_sell": 681,
    "position_tab": {"cost": {"break_even": 3563, "average": 3000}, "committed": {}},
    # The form's words come down with the item (block 34, section 4).
    "watch_form": form_words(),
}
ITEM_TWO = {
    **ITEM_ONE,
    "item": {"id": 19697, "name": "Ancient Bone", "rarity": "Basic", "type": "CraftingMaterial",
             "icon": "", "chat_link": "[&AgERAAAA]", "tradable": True},
    "safe_to_sell": 12,
}
#: ...and the same item once Warbringer is not a project any more.
ITEM_TWO_NO_PROJECT = {**ITEM_TWO, "projects": []}

PAGE_TAIL = """
<script>
  window.__said = [];
  function look(step) {
    var band = document.getElementById("fromplan");
    var form = document.querySelector("#watch-form .watchform");
    var what = form ? form.querySelector(".what") : null;
    window.__said.push({
      step: step,
      screen: window.compassScreens.showing(),
      band_hidden: !!band.hidden,
      band_words: (document.getElementById("fromplan-note").textContent || "").trim(),
      back_words: (document.getElementById("back-to-plan").textContent || "").trim(),
      form_on_page: !!form,
      form_about: what ? what.textContent : "",
      watch_disabled: !!document.getElementById("watch-this").disabled,
      errors: (window.__errors || []).join(" | ")
    });
  }
  window.__look = look;
</script>
"""

DRIVE = """
<script>
  function after(ms) { return new Promise(function (go) { setTimeout(go, ms); }); }
  function up() {
    // The page's own mark that every file of it is in (block 26, section 1).
    return new Promise(function (go) {
      (function poll() { if (window.compassPage && window.compassPage.up) go(); else setTimeout(poll, 20); })();
    });
  }
  (async function () {
    try {
      await up();
      await after(300);
      window.__look("landed on the item from the plan");
      document.getElementById("watch-this").click();
      await after(150);
      window.__look("the watch form is open for it");
      window.__openItem(19697);
      await after(400);
      window.__look("another item, opened from the search box");
      document.getElementById("watch-this").click();
      await after(150);
      window.__look("the watch form on the new item");
      document.getElementById("nav-projects").click();
      await after(100);
      window.__openItem(19721, "with the project gone");
      await after(400);
      window.__look("back on the first item, project removed");
      window.__backToPlan();
      await after(200);
      window.__look("back to the plan");
    } catch (e) {
      window.__said.push({ step: "threw", error: String(e) });
    }
    document.getElementById("out").textContent = JSON.stringify(window.__said);
  })();
</script>
"""

#: What stands in for the server.  Every address the window asks for while these
#: journeys run, and nothing else: anything unexpected comes back as an error the
#: page shows rather than a silent hang.
FAKE = """
<script>
  var PAYLOADS = __PAYLOADS__;
  var gone = false;
  window.fetch = function (url, options) {
    var path = String(url).split("?")[0];
    var body = null;
    if (path === "/api/status") body = { loaded: true, stage: "", error: "", loaded_at: "", load_seconds: 1 };
    else if (path.indexOf("/api/item/19721") === 0 && path.indexOf("/", 15) < 0) body = gone ? PAYLOADS.one_gone : PAYLOADS.one;
    else if (path.indexOf("/api/item/19697") === 0 && path.indexOf("/", 15) < 0) body = PAYLOADS.two;
    else if (path.indexOf("/history") > 0) body = { rows: [], points: [] };
    else if (path.indexOf("/trades") > 0) body = { rows: [], summary: {} };
    else if (path.indexOf("/getmore") > 0) body = { working: true };
    else if (path === "/api/projects") body = PAYLOADS.projects;
    else if (path === "/api/command") body = { reading: false, quiet: { parts: [], lead: "", note: "" },
      do_next: { title: "Do next", subline: "", columns: [], actions: [], shown: 6, rest: "" },
      map: {}, gauges: { title: "", subline: "", bars: [] },
      appointments: { title: "", subline: "", rows: [] },
      checklist: { title: "", subline: "", rows: [], parking: {} } };
    else body = {};
    return Promise.resolve({ ok: true, status: 200, json: function () { return Promise.resolve(body); } });
  };
  window.__errors = [];
  window.addEventListener("error", function (e) {
    window.__errors.push(String(e.message) + " @ " + String(e.filename) + ":" + e.lineno);
  });
  window.__markGone = function () { gone = true; };
  // What the Projects screen leaves behind when he clicks "other ways" on a plan
  // row: the project, the step, how many are still needed, and which item it is
  // about.  The window is opened at that item's address in the same breath.
  try {
    sessionStorage.setItem("compass.fromPlan", JSON.stringify({
      project: "Warbringer", step: "Gift of Conquering", need: 1, item_id: "19721",
      open: "Warbringer", showAll: false, scroll: 0 }));
  } catch (e) { /* a private window keeps nothing */ }
</script>
"""

HELPERS = """
<script>
  // The two doors the journeys use, named so the driver can call them without
  // knowing how the modules are wired.
  window.__openItem = function (id, andTheProjectIsGone) {
    if (andTheProjectIsGone) window.__markGone();
    window.compassItem.open(id);
  };
  window.__backToPlan = function () { document.getElementById("back-to-plan").click(); };
</script>
"""


def a_page(folder: Path) -> Path:
    """The real window, with a fake server in front of it."""
    for name in page_files():
        shutil.copyfile(WEB / name, folder / name)
    html = (WEB / "index.html").read_text(encoding="utf-8")
    # Absolute, because the page is served at /item/<id> as the real window is:
    # a relative src would look for the modules under /item/.
    html = html.replace('src="/static/', 'src="/').replace('href="/static/', 'href="/')
    payloads = json.dumps({"one": ITEM_ONE, "one_gone": {**ITEM_ONE, "projects": []},
                           "two": ITEM_TWO_NO_PROJECT,
                           "projects": {"tabs": [], "header": {"name": "Warbringer"}, "lines": [],
                                        "total": 0, "shown": 0, "summary": {}, "subtitle": "",
                                        "footnote": "", "account": {}}})
    head = FAKE.replace("__PAYLOADS__", payloads)
    html = html.replace("<body>", "<body>" + head, 1)
    html = html.replace("</body>", PAGE_TAIL + HELPERS + DRIVE + '<div id="out">running</div></body>')
    # The address the window opens on: the Item screen, arrived at from a plan.
    page = folder / "item.html"
    page.write_text(html, encoding="utf-8")
    return page


@contextlib.contextmanager
def served(folder: Path):  # type: ignore[no-untyped-def]
    """The page over http, on a port of its own.

    Not file://: the window pushes real addresses ("/item/19697") as he moves
    about, and a page opened off the disk is refused them - "a history state
    object with URL ... cannot be created in a document with origin null".  The
    real window is served over http, so this one is too.  It serves the folder
    and nothing else; every API call is answered inside the page.
    """
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *args):  # noqa: ANN001, ANN201 - a test server says nothing
            return

        def do_GET(self):  # noqa: ANN201 - every address inside the window is the page
            # The window's own addresses; never /projects.js, which is a module.
            where = self.path.split("?")[0]
            if where.startswith("/item/") or where in ("/projects", "/command", "/"):
                self.path = "/item.html"
            return super().do_GET()

    class Threaded(socketserver.ThreadingMixIn, socketserver.TCPServer):
        # A browser opens several connections at once for the modules; one
        # request at a time left one of them unanswered and the page came up
        # with a module missing and no error anybody could see.
        daemon_threads = True
        allow_reuse_address = True

    made = functools.partial(Quiet, directory=str(folder))
    with Threaded(("127.0.0.1", 0), made) as httpd:
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{httpd.server_address[1]}"
        finally:
            httpd.shutdown()
            thread.join(timeout=5)


@unittest.skipUnless(sys.platform == "win32", "the window runs on Edge's engine, on Windows")
class TheBandAndTheFormBelongToTheItemTests(unittest.TestCase):
    said: list = []

    @classmethod
    def setUpClass(cls) -> None:
        found = edge()
        if found is None:                       # pragma: no cover - a PC without Edge
            raise unittest.SkipTest("Microsoft Edge is not installed here")
        folder = Path(tempfile.mkdtemp(prefix="band-and-form-"))
        a_page(folder)
        with served(folder) as where:
            out = subprocess.run(
                [str(found), "--headless=new", "--disable-gpu", "--no-first-run", "--no-sandbox",
                 "--disable-extensions", "--virtual-time-budget=8000",
                 f"--user-data-dir={folder / 'profile'}", "--dump-dom",
                 f"{where}/item/19721?for=Warbringer&step=Gift%20of%20Conquering&need=1"],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=180)
        printed = out.stdout
        if 'id="out"' not in printed:           # pragma: no cover - a browser that printed nothing
            raise unittest.SkipTest(f"the browser printed no page: {out.stderr[:300]}")
        body = printed.split('<div id="out">')[1].split("</div>")[0]
        if body == "running":                   # pragma: no cover
            raise AssertionError("the page never finished its journeys")
        cls.said = json.loads(body.replace("&quot;", '"').replace("&amp;", "&")
                              .replace("&lt;", "<").replace("&gt;", ">"))

    def step(self, name: str) -> dict:
        found = [s for s in self.said if s.get("step") == name]
        self.assertTrue(found, f"{name!r} is not among {[s.get('step') for s in self.said]}")
        return found[0]

    def test_nothing_threw_and_every_module_loaded(self) -> None:
        threw = [s for s in self.said if s.get("step") == "threw"]
        self.assertEqual([], threw, f"the page threw: {threw}")
        for step in self.said:
            self.assertEqual("", step.get("errors", ""), f'{step["step"]}: {step.get("errors")}')

    # -- section 4: the band ------------------------------------------------

    def test_the_band_is_there_on_the_item_he_opened_from_the_plan(self) -> None:
        first = self.step("landed on the item from the plan")
        self.assertFalse(first["band_hidden"])
        self.assertIn("You came here from the plan", first["band_words"])
        self.assertEqual("← Back to Warbringer's plan", first["back_words"])

    def test_it_is_gone_on_the_next_item_he_opens(self) -> None:
        self.assertTrue(self.step("another item, opened from the search box")["band_hidden"])

    def test_it_is_gone_when_the_project_is_not_a_project_any_more(self) -> None:
        self.assertTrue(self.step("back on the first item, project removed")["band_hidden"])

    # -- section 4: back to the plan ----------------------------------------

    def test_back_to_the_plan_really_shows_the_plan(self) -> None:
        self.assertEqual("projects", self.step("back to the plan")["screen"])

    # -- section 5: the watch form ------------------------------------------

    def test_the_form_opens_for_the_item_on_screen(self) -> None:
        open_one = self.step("the watch form is open for it")
        self.assertTrue(open_one["form_on_page"])
        self.assertEqual("Watch · Glob of Ectoplasm", open_one["form_about"])
        self.assertTrue(open_one["watch_disabled"], "the button is its own door and stays shut")

    def test_opening_another_item_takes_it_off_the_page(self) -> None:
        after = self.step("another item, opened from the search box")
        self.assertFalse(after["form_on_page"], "the form for the last item is gone")
        self.assertFalse(after["watch_disabled"], "and the button works again")

    def test_the_new_items_own_form_opens_for_the_new_item(self) -> None:
        second = self.step("the watch form on the new item")
        self.assertTrue(second["form_on_page"])
        self.assertEqual("Watch · Ancient Bone", second["form_about"])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
