"""Do next's column headings are hidden while it has no row (block 28, section 5; list item
163; the check of block 27, Finding 5).

With no project the headings "project · what · time · marked done by" stood over no rows,
above the sentence that says why (the check's still 02).  Now #cc-head is hidden while no
row is drawn - no action, or the reading words up with none under them - and shown again
with the first row.  The gauges box has no heading row of its own (each bar carries its own
label), so there is nothing there to hide.

The real index.html and command.js in Edge, with a fake server answering the payloads the
screen really builds (command.build), one after another as the drive asks.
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


def the_payloads() -> dict:
    from compass.projects import Plan, Project, ProjectStore
    from compass.screens import command

    none = command.build(ProjectStore(), {})
    store = ProjectStore()
    store.projects.append(Project(name="Obsidian Light Pants", item_id=101501, priority="High"))
    six = command.build(store, {p.name: Plan(project=p) for p in store.projects})
    six["do_next"]["actions"] = [command.Action(
        number=n, project="Obsidian Light Pants", priority="HIGH", what=f"Buy {n} Case of Captured Lightning",
        time="now", marked="seen by the API", step="Case of Captured Lightning", where="", cost="0c",
        kind="buy").to_dict() for n in range(1, 7)]
    reading_none = command.build(ProjectStore(), {}, reading=True, reading_seconds=5.0)
    reading_rows = command.build(store, {}, reading=True, reading_seconds=5.0)
    return {"none": none, "six": six, "reading_none": reading_none, "reading_rows": reading_rows}


FAKE = """
<script>
  var PAYLOADS = __PAYLOADS__;
  window.__stage = "none";
  window.__errors = [];
  window.addEventListener("error", function (e) {
    window.__errors.push(String(e.message || (e.target && e.target.src) || e.type));
  }, true);
  window.fetch = function (url) {
    var path = String(url).split("?")[0];
    var body = {};
    if (path === "/api/status") body = { loaded: true, stage: "", error: "", loaded_at: "", load_seconds: 1 };
    else if (path === "/api/command") body = PAYLOADS[window.__stage];
    return new Promise(function (go) {
      setTimeout(function () {
        go({ ok: true, status: 200, json: function () { return Promise.resolve(body); } });
      }, 5);
    });
  };
</script>
"""

DRIVE = """
<script>
  function after(ms) { return new Promise(function (go) { setTimeout(go, ms); }); }
  function look() {
    var head = document.getElementById("cc-head");
    return { head_shown: !head.hidden && getComputedStyle(head).display !== "none",
             head_words: head.textContent,
             rows: document.querySelectorAll("#cc-actions .ccaction").length,
             placeholder: (document.querySelector("#cc-actions .placeholder") || {}).textContent || "" };
  }
  (async function () {
    var said = {};
    try {
      await after(800);
      said.none = look();
      for (var stage of ["six", "reading_none", "reading_rows", "none", "six"]) {
        window.__stage = stage;
        await window.compassCommand.reload();
        await after(300);
        said[stage + (said[stage] ? "_again" : "")] = look();
      }
    } catch (e) { said.threw = String(e && e.stack || e); }
    said.errors = window.__errors;
    document.getElementById("out").textContent = JSON.stringify(said);
  })();
</script>
"""


@unittest.skipUnless(sys.platform == "win32", "the window runs on Edge's engine, on Windows")
class TheHeadingsStandOverRowsTests(unittest.TestCase):
    said: dict = {}

    @classmethod
    def setUpClass(cls) -> None:
        found = edge()
        if found is None:                       # pragma: no cover - a PC without Edge
            raise unittest.SkipTest("Microsoft Edge is not installed here")
        folder = Path(tempfile.mkdtemp(prefix="do-next-heads-"))
        for name in page_files():
            shutil.copyfile(WEB / name, folder / name)
        html = (WEB / "index.html").read_text(encoding="utf-8")
        html = html.replace('src="/static/', 'src="/').replace('href="/static/', 'href="/')
        html = html.replace("<body>", "<body>" + FAKE.replace("__PAYLOADS__", json.dumps(the_payloads())), 1)
        html = html.replace("</body>", DRIVE + '<div id="out">running</div></body>')
        (folder / "item.html").write_text(html, encoding="utf-8")
        with served(folder) as where:
            out = subprocess.run(
                [str(found), "--headless=new", "--disable-gpu", "--no-first-run", "--no-sandbox",
                 "--disable-extensions", "--virtual-time-budget=12000",
                 f"--user-data-dir={folder / 'profile'}", "--dump-dom", f"{where}/"],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
        shutil.rmtree(folder, ignore_errors=True)
        printed = out.stdout
        if 'id="out"' not in printed:           # pragma: no cover
            raise unittest.SkipTest(f"the browser printed no page: {out.stderr[:300]}")
        body = printed.split('<div id="out">')[1].split("</div>")[0]
        if body == "running":                   # pragma: no cover
            raise AssertionError("the page never finished")
        cls.said = json.loads(body.replace("&quot;", '"').replace("&amp;", "&")
                              .replace("&lt;", "<").replace("&gt;", ">"))

    def test_nothing_threw(self) -> None:
        self.assertNotIn("threw", self.said, self.said.get("threw"))
        self.assertEqual([], self.said["errors"])

    def test_no_project_the_heading_is_not_displayed(self) -> None:
        said = self.said["none"]
        self.assertFalse(said["head_shown"], said)
        self.assertEqual(0, said["rows"])
        self.assertTrue(said["placeholder"].startswith("No projects yet."), said)

    def test_his_plan_back_the_heading_over_six_rows(self) -> None:
        said = self.said["six"]
        self.assertTrue(said["head_shown"], said)
        self.assertEqual(6, said["rows"])
        self.assertEqual("projectwhattimemarked done by", said["head_words"])

    def test_the_reading_words_alone_hide_it_and_rows_under_them_show_it(self) -> None:
        self.assertFalse(self.said["reading_none"]["head_shown"])
        self.assertEqual("Reading your projects' plans", self.said["reading_none"]["placeholder"])
        self.assertTrue(self.said["reading_rows"]["head_shown"])
        self.assertEqual(1, self.said["reading_rows"]["rows"], "the project's working-out row")

    def test_hidden_again_and_shown_again(self) -> None:
        self.assertFalse(self.said["none_again"]["head_shown"])
        self.assertTrue(self.said["six_again"]["head_shown"])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
