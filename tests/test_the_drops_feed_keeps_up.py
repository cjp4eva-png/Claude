"""(Block 10, section 9) The Drops tab keeps up where he plays.

On CHINO-DESKTOP the tab read the combined copy on the NAS - at 03:50 its
newest drop was from 00:09 - while Black Box's own archive on that machine had
been written a minute before.  The switch was set by hand on 19 September and
the day went from 86 rows to 1,458; he then said: "the drops window is still
like 10 to 15 seconds behind the actual drops if not more".

It was.  The page had no timer at all - it loaded when the tab was opened and
never again - and the server would not re-read a day more than once a minute.

Now: where Black Box's live archive is on this PC, this PC's own rows come off
it as they land and what other computers recorded still comes from the combined
copy, joined on the events' own dedup_key.  While the tab is showing, the page
asks every couple of seconds for what has landed since the newest row it holds.

The writer here is a second process inserting into the live archive in WAL mode
while the window reads it, which is what Black Box does.
"""

from __future__ import annotations

import datetime as _dt
import json
import sqlite3
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path

from compass import blackbox
from compass.server import AppState, make_server

from tests.compass_support import make_settings, temp_root
from tests.page_files import page_files
from tests.test_blackbox_reader import SCHEMA

#: What the writer process does: insert one event, commit, and leave the file
#: as Black Box leaves it - WAL on, nothing locked.
WRITER = '''
import datetime, sqlite3, sys, time
path, first, many = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
base = datetime.datetime.fromisoformat(sys.argv[4])
conn = sqlite3.connect(path)
conn.execute("PRAGMA journal_mode=WAL")
for n in range(many):
    at = (base + datetime.timedelta(seconds=n)).isoformat()
    conn.execute("INSERT INTO events VALUES (" + ",".join("?" * 20) + ")",
                 (first + n, "live-%d" % (first + n), 1, "CHINO-DESKTOP", at, "", "Babyrasta", 0,
                  "item", 24295, 1, 1330, "drf-live", 4000, "live", None, 8932, 0.0, 0.0, 0.0))
    conn.commit()
    print(first + n, at, flush=True)
    if n + 1 < many:
        time.sleep(1.2)
conn.close()
'''


#: The moment these tests stand on, never the real clock (block 14, section 1b;
#: list item 78).  They took the real "now", wrote events "two minutes ago" and
#: asked for TODAY - and in the first minutes after local midnight "two minutes
#: ago" was yesterday, so nine of them failed every night.  Local noon of a day
#: that has passed is the same day in any time zone, with hours on either side.
DAY = "2026-09-20"
MOMENT = _dt.datetime(2026, 9, 20, 12, 0).astimezone().astimezone(_dt.timezone.utc)


def an_empty_archive(path: Path, *, wal: bool = False) -> Path:
    """Black Box's shape, with the names its rows join to and no events."""
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.executescript(SCHEMA)
    if wal:
        conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("INSERT INTO schema_version VALUES (1, '2026-09-08T08:26:34Z')")
    conn.execute("INSERT INTO items VALUES (24295,'Vial of Powerful Blood','Rare','CraftingMaterial',"
                 "'v.png',0,1,'',NULL,NULL,1,NULL,NULL,80,NULL,0)")
    conn.execute("INSERT INTO items VALUES (8932,'Half-Eaten Backpack','Exotic','Container',"
                 "'b.png',0,0,'',NULL,NULL,0,NULL,NULL,80,NULL,0)")
    conn.execute("INSERT INTO maps VALUES (1330,'Hearth''s Glow','Tyria','Public','')")
    conn.execute("INSERT INTO currencies VALUES (1,'Coin','c.png','')")
    conn.execute("INSERT INTO sources VALUES (1,'drf','x','CHINO-DESKTOP','','',0,0,0,0,'','')")
    conn.commit()
    conn.close()
    return path


def an_event(conn: sqlite3.Connection, event_id: int, *, at: str, key: str = "",
             machine: str = "DEDICATED-PC", item: int = 24295) -> None:
    conn.execute("INSERT INTO events VALUES (" + ",".join("?" * 20) + ")",
                 (event_id, key or f"k{event_id}", 1, machine, at, "", "Babyrasta", 0,
                  "item", item, 1, 1330, "drf-live", 4000, "live", None, 8932, 0.0, 0.0, 0.0))
    conn.commit()


class TheTwoCopiesAreOneFeedTests(unittest.TestCase):
    """The live file on this PC, and the combined copy, read as one archive."""

    def setUp(self) -> None:
        self.root = temp_root()
        self.live = an_empty_archive(self.root / "blackbox" / "live.db", wal=True)
        self.nas = an_empty_archive(self.root / "blackbox" / "archive.db")
        self.day = DAY
        self.at = MOMENT

    def stamp(self, minutes: int = 0) -> str:
        return (self.at - _dt.timedelta(minutes=minutes)).isoformat()

    def both(self) -> blackbox.Both:
        return blackbox.Both(blackbox.Archive(self.live), blackbox.Archive(self.nas))

    def test_this_pcs_rows_and_the_other_pcs_rows_are_both_there(self) -> None:
        with sqlite3.connect(self.live) as conn:
            an_event(conn, 1, at=self.stamp(1), key="mine", machine="CHINO-DESKTOP")
        with sqlite3.connect(self.nas) as conn:
            an_event(conn, 77, at=self.stamp(2), key="theirs", machine="DEDICATED-PC")
        found = self.both().feed(day=self.day)
        self.assertEqual(["mine", "theirs"], [e.dedup_key for e in found], "newest first")

    def test_a_row_in_both_copies_is_one_row(self) -> None:
        with sqlite3.connect(self.live) as conn:
            an_event(conn, 1, at=self.stamp(1), key="same", machine="CHINO-DESKTOP")
        with sqlite3.connect(self.nas) as conn:
            an_event(conn, 55, at=self.stamp(1), key="same", machine="CHINO-DESKTOP")
        found = self.both().feed(day=self.day)
        self.assertEqual(["same"], [e.dedup_key for e in found])
        self.assertEqual(1, self.both().count(self.day), "and the day counts it once")

    def test_with_the_nas_quiet_the_live_rows_are_still_the_feed(self) -> None:
        with sqlite3.connect(self.live) as conn:
            an_event(conn, 1, at=self.stamp(1), key="mine", machine="CHINO-DESKTOP")
        gone = blackbox.Both(blackbox.Archive(self.live),
                             blackbox.Archive(self.root / "not there" / "archive.db"))
        self.assertEqual(["mine"], [e.dedup_key for e in gone.feed(day=self.day)])
        self.assertEqual(1, gone.count(self.day))
        self.assertTrue(gone.present)

    def test_with_no_live_file_nothing_changes(self) -> None:
        with sqlite3.connect(self.nas) as conn:
            an_event(conn, 77, at=self.stamp(2), key="theirs")
        reader = blackbox.Reader(self.nas, live_path=self.root / "blackbox" / "nothing.db")
        self.assertIsInstance(reader.archive, blackbox.Archive)
        self.assertFalse(reader.live_here)
        self.assertEqual(["theirs"], [e.dedup_key for e in reader.look(day=self.day)])

    def test_a_live_source_is_never_held_for_the_minute(self) -> None:
        reader = blackbox.Reader(self.nas, live_path=self.live)
        self.assertTrue(reader.live_here)
        reader.look(day=self.day)
        self.assertTrue(reader.due(), "a file on this disk is read again whenever it is asked")

    def test_the_cursor_is_a_time_because_two_archives_have_two_sets_of_ids(self) -> None:
        with sqlite3.connect(self.nas) as conn:
            an_event(conn, 500, at=self.stamp(5), key="old")
        with sqlite3.connect(self.live) as conn:
            an_event(conn, 1, at=self.stamp(1), key="new", machine="CHINO-DESKTOP")
        reader = blackbox.Reader(self.nas, live_path=self.live)
        found = reader.newer_than(self.stamp(2), day=self.day)
        self.assertEqual(["new"], [e.dedup_key for e in found],
                         "the live file's id 1 is newer than the copy's id 500")


class ARealWriterWhileTheWindowReadsTests(unittest.TestCase):
    """A second process writing in WAL mode, which is what Black Box does."""

    def setUp(self) -> None:
        self.root = temp_root()
        self.live = an_empty_archive(self.root / "blackbox" / "live.db", wal=True)
        an_empty_archive(self.root / "blackbox" / "archive.db")
        self.settings = make_settings(self.root)
        self.state = AppState.__new__(AppState)
        self.state.settings = self.settings
        self.state.lock = threading.RLock()

    def test_each_event_is_readable_within_three_seconds_of_being_written(self) -> None:
        script = self.root / "writer.py"
        script.write_text(WRITER, encoding="utf-8")
        reader = blackbox.Reader(self.settings.drops.archive_path,
                                 live_path=self.settings.drops.live_archive_path)
        self.assertTrue(reader.live_here)
        day = DAY
        writer = subprocess.Popen([sys.executable, str(script), str(self.live), "1", "3", MOMENT.isoformat()],
                                  stdout=subprocess.PIPE, text=True)
        seen: list[tuple[str, float]] = []
        try:
            for line in writer.stdout:                       # type: ignore[union-attr]
                written_at = time.monotonic()
                key = "live-" + line.split()[0]
                while time.monotonic() - written_at < 3.0:
                    if any(e.dedup_key == key for e in reader.archive.feed(day=day, limit=50)):
                        seen.append((key, time.monotonic() - written_at))
                        break
                    time.sleep(0.05)
        finally:
            if writer.stdout is not None:
                writer.stdout.close()
            writer.wait(timeout=30)
        self.assertEqual(["live-1", "live-2", "live-3"], [key for key, _ in seen],
                         "every event the writer wrote was read while it kept writing")
        for key, took in seen:
            self.assertLess(took, 3.0, f"{key} took {took:.2f}s to appear")
        self.said = seen                                     # for the report

    def test_the_window_never_writes_to_either_copy(self) -> None:
        reader = blackbox.Reader(self.settings.drops.archive_path,
                                 live_path=self.settings.drops.live_archive_path)
        self.assertIn("mode=ro", reader.archive.live.uri())
        self.assertIn("mode=ro", reader.archive.combined.uri())
        with reader.archive.live.open() as conn:
            with self.assertRaises(sqlite3.OperationalError):
                conn.execute("DELETE FROM events")


class TheSublineFollowsTheSourceTests(unittest.TestCase):
    def test_live_and_not_live_say_the_same_words(self) -> None:
        """Block 17, section 7: Compass hears the drops itself, so the subline no
        longer says how far behind Black Box's copy can be."""
        from compass.screens import drops as screen

        live = screen.subline(r"\\\\192.168.1.88\\NAZ\\x\\archive.db", live=True)
        nas = screen.subline(r"\\\\192.168.1.88\\NAZ\\x\\archive.db", live=False)
        self.assertEqual(live, nas)
        self.assertIn("Compass hears your drops the moment they land", live)
        self.assertNotIn("up to a few hours behind", live)

    def test_the_payload_tells_the_page_whether_to_keep_asking(self) -> None:
        from compass.screens import drops as screen

        live = screen.build(live=True)
        self.assertTrue(live["live"])
        self.assertEqual(blackbox.LIVE_EVERY_SECONDS, live["every_seconds"])
        self.assertFalse(screen.build()["live"])
        self.assertEqual(0, screen.build()["every_seconds"])


class WhatTheServerAnswersThePollTests(unittest.TestCase):
    """``/api/drops/since``: nothing at all when nothing landed, the new rows when
    something did, through the filters the page has set."""

    def setUp(self) -> None:
        from tests.test_graph import build_world

        self.root = temp_root()
        build_world(self.root)
        self.live = an_empty_archive(self.root / "blackbox" / "live.db", wal=True)
        an_empty_archive(self.root / "blackbox" / "archive.db")
        self.settings = make_settings(self.root)
        self.state = AppState(self.settings)
        self.state.load()
        self.server = make_server(self.settings, self.state, port=0)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.day = DAY
        self.at = MOMENT

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def get(self, path: str) -> dict:
        import urllib.request

        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}{path}", timeout=30) as answer:
            return json.loads(answer.read().decode("utf-8"))

    def write(self, event_id: int, *, seconds: int, item: int = 24295) -> str:
        at = (self.at - _dt.timedelta(seconds=seconds)).isoformat()
        with sqlite3.connect(self.live) as conn:
            an_event(conn, event_id, at=at, key=f"live-{event_id}", machine="CHINO-DESKTOP",
                     item=item)
        return at

    def test_the_tab_says_it_is_live(self) -> None:
        self.write(1, seconds=120)
        said = self.get(f"/api/drops?from={self.day}&to={self.day}")
        self.assertTrue(said["live"])
        self.assertIn("Compass hears your drops the moment they land", said["subline"])
        self.assertEqual(blackbox.LIVE_EVERY_SECONDS, said["every_seconds"])

    def test_a_poll_with_nothing_new_answers_no_rows(self) -> None:
        after = self.write(1, seconds=120)
        self.get(f"/api/drops?from={self.day}&to={self.day}")
        said = self.get(f"/api/drops/since?day={self.day}&after={after}")
        self.assertEqual([], [r for r in said["rows"] if r["key"] != "live-1"])

    def test_a_row_that_lands_comes_back_with_its_key_and_its_time(self) -> None:
        first = self.write(1, seconds=120)
        self.get(f"/api/drops?from={self.day}&to={self.day}")
        self.write(2, seconds=1)
        said = self.get(f"/api/drops/since?day={self.day}&after={first}")
        keys = [r["key"] for r in said["rows"]]
        self.assertIn("live-2", keys)
        row = [r for r in said["rows"] if r["key"] == "live-2"][0]
        self.assertEqual("Vial of Powerful Blood", row["name"])
        self.assertTrue(row["at"])
        self.assertTrue(said["live"])

    def test_the_filters_the_page_has_set_are_applied_to_what_lands(self) -> None:
        first = self.write(1, seconds=120)
        self.get(f"/api/drops?from={self.day}&to={self.day}")
        self.write(2, seconds=1)
        said = self.get(f"/api/drops/since?day={self.day}&after={first}"
                        f"&which=coins%20and%20currencies")
        self.assertEqual([], said["rows"], "a drop is not a coin, and the filter says so")

    def test_the_days_count_comes_back_with_the_rows(self) -> None:
        first = self.write(1, seconds=120)
        self.get(f"/api/drops?from={self.day}&to={self.day}")
        self.write(2, seconds=1)
        said = self.get(f"/api/drops/since?day={self.day}&after={first}")
        self.assertEqual(2, said["counted"])


# --------------------------------------------------------------- the page --

FAKE = """
<script>
  var STAGES = __STAGES__;
  var asked = 0;
  window.__asked = function () { return asked; };
  window.__errors = [];
  window.addEventListener("error", function (e) {
    window.__errors.push(String(e.message || (e.target && e.target.src) || e.type));
  }, true);
  // A landing is handed out only once the drive below has let it land (window.__land): until then every ask
  // of the page's own poll is answered "nothing new", so no look ever races a landing (block 41, section 1c -
  // the block-40 check's Finding 14: under a loaded whole suite the page's first look, 300 ms after its click,
  // already held the row that "lands" two seconds later).
  var allowed = 0, handed = 0;
  window.__land = function () { allowed += 1; };
  window.fetch = function (url) {
    var path = String(url).split("?")[0];
    var body = {};
    if (path === "/api/status") body = { loaded: true, stage: "", error: "", loaded_at: "", load_seconds: 1 };
    else if (path === "/api/drops") body = STAGES.first;
    else if (path === "/api/drops/since") {
      if (handed < allowed && handed < STAGES.landings.length) { body = STAGES.landings[handed]; handed += 1; }
      else body = STAGES.quiet[Math.min(handed, STAGES.quiet.length - 1)];
      asked += 1;
    }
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
    var rows = [];
    document.querySelectorAll("#drops-rows .drow").forEach(function (row) {
      rows.push({ time: (row.querySelector(".d-time") || {}).textContent || "",
                  what: (row.querySelector(".d-what") || {}).textContent || "" });
    });
    var heads = [];
    document.querySelectorAll("#drops-rows .dayhead").forEach(function (head) {
      heads.push(head.textContent);
    });
    window.__said.push({ step: step, asked: window.__asked(), rows: rows, heads: heads,
                         subline: document.getElementById("drops-sub").textContent,
                         screen: window.compassScreens.showing(),
                         errors: (window.__errors || []).join(" | ") });
  };
</script>
"""

DRIVE = """
<script>
  function after(ms) { return new Promise(function (go) { setTimeout(go, ms); }); }
  // The page's own signals - the screen it settled on, its rows drawn - never a count at a moment (block 41,
  // section 1c): wait until the test holds, up to most milliseconds.
  async function until(test, most) {
    for (var waited = 0; waited < most; waited += 50) {
      if (test()) return;
      await after(50);
    }
  }
  function drawn(rows, most) {
    return until(function () { return document.querySelectorAll("#drops-rows .drow").length >= rows; }, most);
  }
  (async function () {
    try {
      // After the window has settled on the screen it opens on: boot() shows the Command Center once the page's
      // scripts are in, and a click before that is a click it would undo - so the click waits for that screen
      // (a fixed 400 ms was too soon for eight pages loading at once).
      await until(function () {
        return window.compassScreens && window.compassScreens.showing() === "command";
      }, 5000);
      document.getElementById("nav-drops").click();
      await drawn(1, 3000);
      window.__look("the tab, with the day it had");
      window.__land();
      await drawn(2, 6000);
      window.__look("one landed while he was reading");
      window.__land();
      await drawn(3, 6000);
      window.__look("and another");
      window.compassScreens.show("command");
      var was = window.__asked();
      await after(3000);
      window.__said.push({ step: "he left the tab", asked: window.__asked(), was: was,
                           rows: [], heads: [], subline: "", screen: window.compassScreens.showing(),
                           errors: "" });
    } catch (e) {
      window.__said.push({ step: "threw", error: String(e) });
    }
    document.getElementById("out").textContent = JSON.stringify(window.__said);
  })();
</script>
"""


def the_stages() -> dict:
    """What the server answers: the day as it was, then two rows landing.

    Built out of real events and real verdicts through the screen's own
    builder, because a payload written out by hand drifts from the one the
    server sends and the page then draws nothing at all.
    """
    from compass.drops import KIND_DROP, Verdict
    from compass.screens import drops as screen

    when = _dt.datetime(2026, 9, 19, 23, 30, tzinfo=_dt.timezone.utc)

    def an_event_at(key: str, minutes: int) -> blackbox.Event:
        at = (when - _dt.timedelta(minutes=minutes)).isoformat()
        return blackbox.Event(id=abs(hash(key)) % 10_000, dedup_key=key, occurred_at=at,
                              machine="CHINO-DESKTOP", character="Babyrasta", entity_kind="item",
                              entity_id=24295, quantity=1, map_id=1330, map_name="Hearth's Glow",
                              name="Vial of Powerful Blood", rarity="Rare", tradable=True,
                              unit_price_copper=4000, source_entity_id=8932,
                              source_name="Half-Eaten Backpack")

    def a_verdict() -> Verdict:
        return Verdict(KIND_DROP, says="out of a Half-Eaten Backpack", confirmed=True)

    day = f"{when.astimezone():%Y-%m-%d}"
    held = an_event_at("held", 30)
    first = screen.build([(day, [(held, a_verdict())])], since=day, until=day, live=True,
                         recorded_by_day={day: 1}, read_at_by_day={day: "23:00"})

    def landing(key: str, minutes: int, counted: int) -> dict:
        event = an_event_at(key, minutes)
        return {"day": day, "live": True, "newest": event.occurred_at, "counted": counted,
                "read_at": "23:31", "rows": [screen.row_of(event, a_verdict())],
                "heading": screen.day_heading(day, shown=counted, read=counted,
                                              recorded=counted, drops=counted, read_at="23:31")}

    def quiet(counted: int) -> dict:
        """The page's poll answered "nothing new": the day's count as the page already shows it."""
        return {"day": day, "live": True, "newest": "", "counted": counted, "read_at": "23:31", "rows": []}

    return {"first": first, "landings": [landing("landed-1", 1, 2), landing("landed-2", 0, 3)],
            "quiet": [quiet(1), quiet(2), quiet(3)]}


def a_page(folder: Path) -> None:
    import shutil

    from tests.test_the_map_engine_redraws import WEB

    for name in page_files():
        shutil.copyfile(WEB / name, folder / name)
    html = (WEB / "index.html").read_text(encoding="utf-8")
    html = html.replace('src="/static/', 'src="/').replace('href="/static/', 'href="/')
    html = html.replace("<body>", "<body>" + FAKE.replace("__STAGES__", json.dumps(the_stages())), 1)
    html = html.replace("</body>", LOOK + DRIVE + '<div id="out">running</div></body>')
    (folder / "item.html").write_text(html, encoding="utf-8")


@unittest.skipUnless(sys.platform == "win32", "the window runs on Edge's engine, on Windows")
class ThePageKeepsUpByItselfTests(unittest.TestCase):
    said: list = []

    @classmethod
    def setUpClass(cls) -> None:
        import tempfile

        from tests.test_the_band_and_the_form_belong_to_the_item import served
        from tests.test_the_map_engine_redraws import edge

        found = edge()
        if found is None:                       # pragma: no cover - a PC without Edge
            raise unittest.SkipTest("Microsoft Edge is not installed here")
        folder = Path(tempfile.mkdtemp(prefix="drops-live-"))
        a_page(folder)
        with served(folder) as where:
            out = subprocess.run(
                [str(found), "--headless=new", "--disable-gpu", "--no-first-run", "--no-sandbox",
                 "--disable-extensions", "--virtual-time-budget=14000",
                 f"--user-data-dir={folder / 'profile'}", "--dump-dom", f"{where}/"],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
        printed = out.stdout
        if 'id="out"' not in printed:           # pragma: no cover
            raise unittest.SkipTest(f"the browser printed no page: {out.stderr[:300]}")
        body = printed.split('<div id="out">')[1].split("</div>")[0]
        if body == "running":                   # pragma: no cover
            raise AssertionError("the page never finished")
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

    def test_the_tab_opens_on_what_it_had(self) -> None:
        first = self.step("the tab, with the day it had")
        self.assertEqual("drops", first["screen"])
        self.assertEqual(1, len(first["rows"]))
        self.assertIn("Compass hears your drops the moment they land", first["subline"])

    def test_a_row_that_lands_goes_on_top_by_itself(self) -> None:
        after = self.step("one landed while he was reading")
        self.assertGreaterEqual(after["asked"], 1, "the page asked without anybody clicking")
        self.assertEqual(2, len(after["rows"]))

    def test_and_the_next_one_after_it(self) -> None:
        self.assertEqual(3, len(self.step("and another")["rows"]))

    def test_the_day_heading_counts_what_is_there_now(self) -> None:
        self.assertIn("3", self.step("and another")["heads"][0])

    def test_a_tab_he_has_left_asks_for_nothing(self) -> None:
        left = self.step("he left the tab")
        self.assertEqual("command", left["screen"])
        self.assertEqual(left["was"], left["asked"], "no poll while another screen is showing")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
