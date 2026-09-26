"""The waiting band, the one strip, the alert box that answers, what the alerts did,
and the Drops tab's search box (block 19, section 6; list items 107, 109, 110, 111).

His words: "its fucking annoying" (the band that came and went with every merge),
"the button does nothing. I dont know if it saved or not", "NONE of the items on
there have actual icons", "why am i seing items on there that are not part of the
alert going off?", "something is deleting what im typing in the search", and "it
should just wait for me to press enter".
"""

from __future__ import annotations

import datetime as _dt
import json
import unittest
from pathlib import Path

from gw2api.clock import drop_clock

from compass import local_copy
from compass.alerts import (A_WALLET_CURRENCY, COIN_ITSELF, LOUDER, NO_PRICE, NOT_A_DROP, NOT_YET, UNDER, Alerts,
                            Rule)
from compass.screens import settings as screen

from tests.compass_support import temp_root
from tests.test_the_viewer import viewer_settings

WEB = Path(__file__).resolve().parents[1] / "compass" / "web"
NOW = _dt.datetime(2026, 9, 24, 18, 40, tzinfo=_dt.timezone.utc)


class TheWaitingBandTests(unittest.TestCase):
    def setUp(self) -> None:
        local_copy._READ.clear()
        root = temp_root()
        self.settings = viewer_settings(root / "mirror", root / "chino", local_copy=str(root / "chino" / "copy"))

    def waiting(self, *rows: tuple[str, float]) -> str:
        path = local_copy.record_path(self.settings)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"machine": "DEDICATED-PC", "waiting": [
            {"seq": n, "kind": kind, "changed_at": (NOW - _dt.timedelta(seconds=age)).isoformat()}
            for n, (kind, age) in enumerate(rows, start=1)]}), encoding="utf-8")
        local_copy._READ.clear()
        return local_copy.waiting_words(self.settings, now=NOW)

    def test_the_routine_kinds_never_count(self) -> None:
        self.assertEqual("", self.waiting(("drops", 600), ("game-sessions", 900), ("earned", 300), ("drops", 30)))

    def test_a_trail_he_edited_counts_after_two_minutes(self) -> None:
        since = (NOW - _dt.timedelta(seconds=300)).astimezone().strftime("%H:%M")
        self.assertEqual(f"1 change waiting for DEDICATED-PC since {since}",
                         self.waiting(("trails", 300), ("drops", 600)))
        self.assertEqual("", self.waiting(("trails", 60)), "not under two minutes, as before")

    def test_his_own_kinds_are_named(self) -> None:
        self.assertEqual(("projects", "mine", "watch", "holdbacks", "alerts", "questions", "recipes", "trails",
                          "stars"), local_copy.HIS_OWN_KINDS)


class TheOneStripTests(unittest.TestCase):
    def test_every_band_lives_in_one_strip_that_keeps_its_height(self) -> None:
        page = (WEB / "index.html").read_text(encoding="utf-8")
        strip = page[page.index('<div id="band-strip"'):page.index('<div id="loading"')]
        for band in ("game-update", "viewer-band", "alert-band", "forge-ask"):
            self.assertIn(f'id="{band}"', strip)
        css = (WEB / "app.css").read_text(encoding="utf-8")
        self.assertRegex(css, r"\.bandstrip\{[^}]*height:54px")

    def test_the_forge_question_grows_over_the_page_never_pushing_it(self) -> None:
        # 123 px for a five-item question and 162 px for his longest on record, measured
        # at 2000 px: taller than the strip, so it opens downward over the page.
        css = (WEB / "app.css").read_text(encoding="utf-8")
        rule = css[css.rindex(".bandstrip > .ask{"):]
        rule = rule[:rule.index("}")]
        for part in ("white-space:normal", "overflow:visible", "align-self:flex-start", "z-index:31"):
            self.assertIn(part, rule)
        page = (WEB / "app.js").read_text(encoding="utf-8")
        self.assertIn('if (q.what_they_do) text.appendChild(node("div", "sub", q.what_they_do));', page,
                      "what the three buttons do sits under the question, not beside the buttons")


class TheAlertBoxAnswersTests(unittest.TestCase):
    def test_the_saved_line(self) -> None:
        alerts = Alerts([Rule(1, True, 10000, sound="levelup.wav")])
        stamp = "2026-09-24T18:29:24+00:00"
        self.assertEqual(f"saved {drop_clock(stamp)} · alert 1 on at 1g with levelup.wav · alerts 2 to 5 off",
                         screen.state_words(alerts, stamp))
        self.assertEqual(f"saved {drop_clock(stamp)} · alert 1 on at 1g with levelup.wav · alerts 2 to 5 off",
                         screen.build(alerts, saved_at=stamp)["alerts"]["state"])

    def test_the_off_ones_grouped(self) -> None:
        alerts = Alerts([Rule(1, True, 0), Rule(3, True, 500, sound="gong.wav")])
        self.assertEqual("alert 1 on at 0c with no sound · alert 3 on at 5s with gong.wav · alerts 2, 4 and 5 off",
                         screen.state_words(alerts))

    def test_saved_is_the_newest_rule_stamp_not_the_file_time(self) -> None:
        # The file's time moves with every merge between the PCs; a save stamps the rule.
        state = temp_root() / "state"
        self.assertIsNone(screen.saved_at_of(Alerts.file(state)), "no file, no time")
        Alerts.load(state).set(1, on=True, threshold=10000, sound="levelup.wav")
        first = screen.saved_at_of(Alerts.file(state))
        rows = json.loads(Alerts.file(state).read_text(encoding="utf-8"))["rules"]
        self.assertEqual(max(str(r["changed_at"]) for r in rows if r.get("changed_at")), first)
        Alerts.load(state).set(3, on=True, threshold=500)
        second = screen.saved_at_of(Alerts.file(state))
        self.assertGreater(_dt.datetime.fromisoformat(second), _dt.datetime.fromisoformat(first))
        rows = json.loads(Alerts.file(state).read_text(encoding="utf-8"))["rules"]
        self.assertEqual(second, str(rows[2]["changed_at"]), "the rule the save changed")
        # A file whose rules carry no stamp says the file's time.
        bare = temp_root() / "bare" / "alerts.json"
        bare.parent.mkdir(parents=True)
        bare.write_text(json.dumps({"rules": [{"number": 1, "on": False}]}), encoding="utf-8")
        self.assertEqual(_dt.datetime.fromtimestamp(bare.stat().st_mtime, tz=_dt.timezone.utc).isoformat(),
                         screen.saved_at_of(bare))

    def test_the_page_keeps_the_button_quiet_until_something_changes(self) -> None:
        page = (WEB / "alerts.js").read_text(encoding="utf-8")
        self.assertIn("save.disabled = true;", page)
        self.assertIn('box.addEventListener("input", function () { save.disabled = false; });', page)
        self.assertIn('line.id = "set-alerts-state";', page)


def a_log_row(at: str, name: str, *, rule: int | None = None, why: str = "", item: int = 1, quantity: int = 1,
              worth: int | None = 100) -> dict:
    return {"at": at, "item_id": item, "name": name, "quantity": quantity, "worth": worth, "rule": rule,
            "sound": "x.wav" if rule else "", "silent_because": why, "rarity": "Exotic",
            "icon": "https://render/x.png"}


class WhatTheAlertsDidTests(unittest.TestCase):
    def test_the_ones_that_sounded_at_most_ten_newest_first(self) -> None:
        log = [a_log_row(f"2026-09-24T18:{50 - n:02d}:00+00:00", f"Thing {n}", rule=1, item=n + 1) for n in range(12)]
        said = screen.what_the_alerts_did(log)
        self.assertEqual([f"Thing {n}" for n in range(10)], [r["name"] for r in said["rows"]])
        self.assertEqual("", said["none"])
        self.assertTrue(all(r["item_id"] and r["icon"] and r["rarity"] for r in said["rows"]), "every one a chip")

    def test_nothing_about_the_silent_ones_is_in_the_box(self) -> None:
        """His words of 25 September 15:3x: "I dont give a fuck about the silent ones on
        that box" (block 24, section 6): no silent rows, no fold line, no "show"."""
        log = [a_log_row("2026-09-24T18:35:00+00:00", "Coin", why=NOT_A_DROP.format(why=COIN_ITSELF), item=1),
               a_log_row("2026-09-24T18:34:00+00:00", "Karma", why=NOT_A_DROP.format(why=A_WALLET_CURRENCY), item=2),
               a_log_row("2026-09-24T18:33:00+00:00", "Dust", why=UNDER, item=24277),
               a_log_row("2026-09-24T18:32:00+00:00", "Queen Bee Infusion", why=NOT_YET, item=81818),
               a_log_row("2026-09-24T18:31:00+00:00", "Torn Page", why=NO_PRICE, item=3),
               a_log_row("2026-09-24T18:30:00+00:00", "Ring", why=LOUDER, item=4),
               a_log_row("2026-09-24T18:29:00+00:00", "Glob of Ectoplasm", rule=3, item=19721)]
        said = screen.what_the_alerts_did(log)
        self.assertEqual({"rows", "none", "columns"}, set(said))
        self.assertEqual(["Glob of Ectoplasm"], [r["name"] for r in said["rows"]])
        for gone in ("SILENT_FOLDED", "SILENT_FOLDED_ONE", "SILENT_PARTS", "SHOW", "_why_silent"):
            self.assertFalse(hasattr(screen, gone), gone)
        page = (WEB / "alerts.js").read_text(encoding="utf-8")
        for gone in ("d.silence.folded", "d.silence.silent", "d.silence.show", "showSilent"):
            self.assertNotIn(gone, page)

    def test_under_the_drops_tabs_day_headings_in_its_columns(self) -> None:
        import datetime as _dt

        from compass.screens import drops as drops_screen

        now = _dt.datetime(2026, 9, 25, 19, 0, tzinfo=_dt.timezone.utc)
        log = [a_log_row("2026-09-25T18:24:13.4878129+00:00", "Glob of Ectoplasm", rule=3, item=19721),
               a_log_row("2026-09-24T18:32:55.1234567+00:00", "Apothecary's Krait Ripper", rule=1, item=36779)]
        log[0]["quantity"], log[1]["quantity"] = 6, 7
        said = screen.what_the_alerts_did(log, now=now)
        self.assertEqual([("2026-09-25", "today", 6, "Alert 3 sounded"),
                          ("2026-09-24", "Thursday 24 September", 7, "Alert 1 sounded")],
                         [(r["day"], r["day_words"], r["quantity"], r["said"]) for r in said["rows"]])
        self.assertEqual([drops_screen._day_words(r["day"], now) for r in said["rows"]],
                         [r["day_words"] for r in said["rows"]], "the Drops tab's own words, one function")
        self.assertEqual(["time", "", "what", "how many", "worth", "what the alert did"],
                         [c["label"] for c in said["columns"]])
        self.assertEqual([c["label"] for c in drops_screen.build()["columns"][:5]],
                         [c["label"] for c in said["columns"][:5]], "the Drops tab's columns")

    def test_the_words(self) -> None:
        said = screen.build(Alerts())
        self.assertEqual("What the alerts did", said["silence"]["title"])
        self.assertEqual("the alerts that sounded, newest first", said["silence"]["subline"])
        self.assertEqual("no alert has sounded yet", said["silence"]["none"])

    def test_the_same_chip_as_the_drops_tab(self) -> None:
        page = (WEB / "alerts.js").read_text(encoding="utf-8")
        self.assertIn("window.compassDrops.itemChip(r)", page)
        drops = (WEB / "drops.js").read_text(encoding="utf-8")
        self.assertIn("var chip = itemChip(r);", drops, "the Drops tab's rows draw with the one function")


class TheSearchBoxTests(unittest.TestCase):
    def test_the_box_is_drawn_once_and_runs_on_enter(self) -> None:
        page = (WEB / "drops.js").read_text(encoding="utf-8")
        body = page[page.index("function renderControls"):page.index("function searchNow")]
        self.assertIn('find.addEventListener("search"', body)
        self.assertIn('e.key === "Enter"', body)
        self.assertNotIn('addEventListener("input"', body, "no request as he types")
        self.assertNotIn("d.search ||", body, "the box never takes a value from the server")
        self.assertNotIn("d.searched", body)
        self.assertIn("if (!state.controls || !box.contains(state.controls.find))", body)

    def test_what_it_found_is_said_by_the_count_line(self) -> None:
        """The muted words beside the box went (block 26, section 7): the count line says
        what was searched and what was found, in one sentence, in one place."""
        from compass.screens import drops

        said = drops.build([], since="2026-09-24", until="2026-09-24", search="Queen")
        self.assertTrue(said["count"].startswith("nothing matches Queen"), said["count"])
        self.assertNotIn("matchwords", (WEB / "drops.js").read_text(encoding="utf-8"))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
