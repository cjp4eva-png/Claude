"""(Block 10, section 6) The Command Center, driven through the three stages.

Showing the screen asks the server again; while a plan is being worked out the
project has a line of its own saying so; and when the plan is there the page
puts it up by itself, with nobody clicking anything.

The real index.html and the real command.js, in a real browser, with a fake
server that answers the three stages in turn.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.page_files import page_files
from tests.test_the_band_and_the_form_belong_to_the_item import served
from tests.test_the_map_engine_redraws import WEB, edge

def the_stages() -> tuple[dict, dict]:
    """What the server really answers at the two stages, built by the screen.

    Written out by hand, a payload drifts from the one the server sends and the
    page throws on a field that is not there - which is how the first run of
    this test had the page render the rows and then stop before asking again.
    """
    from compass.projects import Plan, Project, ProjectStore
    from compass.screens import command

    store = ProjectStore()
    store.projects.extend([Project(name="Conflux", item_id=93105, priority="High"),
                           Project(name="Obsidian Light Pants", item_id=101501, priority="Low")])
    working = command.build(store, {}, reading=True, reading_seconds=42.0)
    done = command.build(store, {p.name: Plan(project=p) for p in store.projects}, reading=False)
    bought = command.Action(number=1, project="Conflux", priority="HIGH",
                            what="Buy 6 things from Legendary Retired Commander Burn Razor",
                            time="now", marked="seen by the API", step="Essence of Animosity",
                            where="Armistice Bastion", cost="0c", kind="buy")
    done["do_next"]["actions"] = [bought.to_dict()]
    return working, done


FAKE = """
<script>
  var STAGES = __STAGES__;
  var asked = 0;
  window.__asked = function () { return asked; };
  window.__errors = [];
  window.addEventListener("error", function (e) {
    window.__errors.push(String(e.message || (e.target && e.target.src) || e.type)
                         + " @ " + String(e.filename || "") + ":" + (e.lineno || ""));
  }, true);
  window.fetch = function (url) {
    var path = String(url).split("?")[0];
    var body = {};
    if (path === "/api/status") body = { loaded: true, stage: "", error: "", loaded_at: "", load_seconds: 1 };
    else if (path === "/api/command") { body = STAGES[Math.min(asked, STAGES.length - 1)]; asked += 1; }
    // Never instantly: a real server takes a moment, and an answer that comes
    // back inside the same task runs before the modules below have loaded.
    return new Promise(function (go) {
      setTimeout(function () {
        go({ ok: true, status: 200, json: function () { return Promise.resolve(body); } });
      }, 5);
    });
  };
</script>
"""

LOOK = """
<script>
  window.__said = [];
  window.__look = function (step) {
    var rows = document.querySelectorAll("#cc-actions .ccaction");
    var said = [];
    rows.forEach(function (row) {
      said.push({
        project: (row.querySelector(".c-project") || {}).textContent || "",
        what: (row.querySelector(".c-what") || {}).textContent || "",
        working: row.classList.contains("working")
      });
    });
    window.__said.push({
      step: step, asked: window.__asked(), rows: said,
      placeholder: (document.querySelector("#cc-actions .placeholder") || {}).textContent || "",
      working_box: !document.getElementById("cc-working").hidden,
      errors: (window.__errors || []).join(" | "),
      screen: window.compassScreens.showing()
    });
  };
</script>
"""

#: Each step waits for the page to say it, never a fixed time (block 35, section 8; the check of 5583e8a,
#: Finding 13): fixed waits of 0.4 s and 2.4 s looked before a busy machine had loaded the modules, and three of
#: these tests failed alone in 3 of 4 runs.  Each wait has a ceiling; a step that never came is looked at all
#: the same, and its test says what was on the page.
CEILING_MS = 15000

DRIVE = """
<script>
  function after(ms) { return new Promise(function (go) { setTimeout(go, ms); }); }
  async function until(test, most) {
    for (var waited = 0; waited < most; waited += 50) {
      try { if (test()) return true; } catch (e) { /* not there yet */ }
      await after(50);
    }
    return false;
  }
  function rows() { return Array.prototype.slice.call(document.querySelectorAll("#cc-actions .ccaction")); }
  (async function () {
    try {
      await until(function () { return window.__asked() >= 1 && rows().length > 0; }, __CEILING__);
      window.__look("shown, and it asked at once");
      var first = window.__asked();
      await until(function () { return window.__asked() > first; }, __CEILING__);
      window.__look("still being worked out");
      await until(function () {
        return rows().some(function (r) { return /Burn Razor/.test(r.textContent); });
      }, __CEILING__);
      window.__look("the plan is there, nobody clicked anything");
    } catch (e) {
      window.__said.push({ step: "threw", error: String(e) });
    }
    document.getElementById("out").textContent = JSON.stringify(window.__said);
  })();
</script>
""".replace("__CEILING__", str(CEILING_MS))


def a_page(folder: Path) -> None:
    for name in page_files():
        shutil.copyfile(WEB / name, folder / name)
    html = (WEB / "index.html").read_text(encoding="utf-8")
    html = html.replace('src="/static/', 'src="/').replace('href="/static/', 'href="/')
    working, done = the_stages()
    html = html.replace("<body>", "<body>" + FAKE.replace(
        "__STAGES__", json.dumps([working, working, done])), 1)
    html = html.replace("</body>", LOOK + DRIVE + '<div id="out">running</div></body>')
    (folder / "item.html").write_text(html, encoding="utf-8")


@unittest.skipUnless(sys.platform == "win32", "the window runs on Edge's engine, on Windows")
class TheThreeStagesTests(unittest.TestCase):
    said: list = []

    @classmethod
    def setUpClass(cls) -> None:
        found = edge()
        if found is None:                       # pragma: no cover - a PC without Edge
            raise unittest.SkipTest("Microsoft Edge is not installed here")
        folder = Path(tempfile.mkdtemp(prefix="command-stages-"))
        a_page(folder)
        with served(folder) as where:
            out = subprocess.run(
                [str(found), "--headless=new", "--disable-gpu", "--no-first-run", "--no-sandbox",
                 "--disable-extensions", f"--virtual-time-budget={3 * CEILING_MS + 5000}",
                 f"--user-data-dir={folder / 'profile'}", "--dump-dom", f"{where}/"],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
        printed = out.stdout
        if 'id="out"' not in printed:           # pragma: no cover
            raise unittest.SkipTest(f"the browser printed no page: {out.stderr[:300]}")
        body = printed.split('<div id="out">')[1].split("</div>")[0]
        if body == "running":                   # pragma: no cover
            raise AssertionError("the page never finished the three stages")
        cls.said = json.loads(body.replace("&quot;", '"').replace("&amp;", "&")
                              .replace("&lt;", "<").replace("&gt;", ">"))

    def step(self, name: str) -> dict:
        found = [s for s in self.said if s.get("step") == name]
        self.assertTrue(found, f"{name!r} is not among {[s.get('step') for s in self.said]}")
        return found[0]

    def test_nothing_threw_and_every_module_loaded(self) -> None:
        self.assertEqual([], [s for s in self.said if s.get("step") == "threw"], self.said)
        for step in self.said:
            self.assertEqual("", step.get("errors", ""), f'{step["step"]}: {step.get("errors")}')

    def test_showing_it_asks_the_server(self) -> None:
        first = self.step("shown, and it asked at once")
        self.assertEqual("command", first["screen"])
        self.assertGreaterEqual(first["asked"], 1)

    def test_each_project_has_its_own_line_while_its_plan_is_read(self) -> None:
        first = self.step("shown, and it asked at once")
        self.assertEqual(["working out Conflux's plan",
                          "working out Obsidian Light Pants's plan"],
                         [r["what"] for r in first["rows"]])
        self.assertEqual(["HIGHConflux", "LOWObsidian Light Pants"],
                         [r["project"] for r in first["rows"]])
        self.assertTrue(all(r["working"] for r in first["rows"]))

    def test_it_says_out_loud_that_it_is_working(self) -> None:
        first = self.step("shown, and it asked at once")
        self.assertTrue(first["working_box"])
        self.assertEqual("Reading your projects' plans", first["placeholder"])

    def test_it_asks_again_by_itself(self) -> None:
        self.assertGreater(self.step("still being worked out")["asked"],
                           self.step("shown, and it asked at once")["asked"])

    def test_the_plan_appears_without_anybody_clicking(self) -> None:
        last = self.step("the plan is there, nobody clicked anything")
        self.assertEqual(["Buy 6 things from Legendary Retired Commander Burn Razor"],
                         [r["what"] for r in last["rows"]])
        self.assertFalse(last["working_box"])
        self.assertEqual("", last["placeholder"])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
