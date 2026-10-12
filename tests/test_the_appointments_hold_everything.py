"""The Appointments box holds everything with a time and the daily and weekly tasks (block 40, section 3; the
appointments picture's P1 rows 1, 2, 3, 4 and 6 and P3 rows 1, 4 and 5, his "Yes to p1 p2 p3 my own row words move
into appointments too" of 29 Sep 02:30, the map bonus rewards out).

Every row is worked out here from made game data in the shapes the reference holds - the achievement categories
with today's and tomorrow's raid bounties, the achievements, the daily crafts, the wiki's agent table and the map
data - and a made account, at the picture's own moment (29 Sep 05:31:46 UTC, 01:31 his time); its sentences are
held against PART 6's exactly, the clocks worked out from the game's UTC rules on this PC's clock as the box does.
"""

from __future__ import annotations

import datetime as _dt
import json
import unittest
from pathlib import Path
from types import SimpleNamespace

from compass import tasks
from compass.account import AccountState, AchievementProgress, AreaStatus
from compass.command import Mine
from compass.everywhere import BOUNTIES_NOT_ON_RECORD, NO_TIME, NO_WVW_MATCH, NOT_SINCE_DAILY_RESET
from compass.maps.places import maps_on_disk
from compass.resets import Judged, last_daily_reset, last_weekly_reset
from compass.screens import command
from tests.compass_support import temp_root

#: The picture's moment: 29 September 05:31:46 UTC, 01:31 his time.
NOW = _dt.datetime(2026, 9, 29, 5, 31, 46, tzinfo=_dt.timezone.utc)


def local(moment: _dt.datetime) -> str:
    return f"{moment.astimezone():%H:%M}"


def day_of(moment: _dt.datetime) -> str:
    return f"{moment.astimezone():%A}"


BOUNTIES_TODAY = {9138: "Old Lion's Court", 9139: "Fraenir of Jormag", 9146: "Soulless Horror",
                  9196: "Xunlai Jade Junkyard"}
BOUNTIES_TOMORROW = {9122: "Gorseval", 9134: "Temple of Febe", 9168: "Harvest Temple", 9189: "Ura"}
STRIKE_PARTS = ["Shiverpeaks Pass", "Fraenir of Jormag", "Voice of the Fallen and Claw of the Fallen",
                "Whisper of Jormag", "Boneskinner", "Cold War", "Aetherblade Hideout", "Xunlai Jade Junkyard",
                "Kaineng Overlook", "Harvest Temple", "Cosmic Observatory", "Temple of Febe", "Old Lion's Court",
                "Guardian's Glade"]
#: The picture's day 4 (28 Sep 08:00 to 29 Sep 08:00 UTC): agent, place, map id, map, kind, code.
DAY_FOUR = [("Mehem the Traveled", "Restoration Refuge", 988, "Dry Top", "landmark", "[&BIcHAAA=]"),
            ("The Fox", "Lionguard Waystation Waypoint", 34, "Caledon Forest", "waypoint", "[&BEwDAAA=]"),
            ("Specialist Yana", "Rally Waypoint", 51, "Straits of Devastation", "waypoint", "[&BNIEAAA=]"),
            ("Lady Derwena", "Marshwatch Haven Waypoint", 73, "Bloodtide Coast", "waypoint", "[&BKYBAAA=]"),
            ("Despina Katelyn", "Ridgerock Camp Waypoint", 30, "Frostgorge Sound", "waypoint", "[&BIMCAAA=]"),
            ("Verma Giftrender", "Haymal Gore", 22, "Fireheart Rise", "landmark", "[&BA8CAAA=]")]
REGIONS = ["maguuma wastes", "maguuma jungle", "orr", "kryta", "shiverpeaks", "ascalon"]
CRAFTS = {43772: ("charged_quartz_crystal", "Charged Quartz Crystal", "Rare"),
          46744: ("glob_of_elder_spirit_residue", "Glob of Elder Spirit Residue", "Ascended"),
          46742: ("lump_of_mithrilium", "Lump of Mithrillium", "Ascended"),
          46740: ("spool_of_silk_weaving_thread", "Spool of Silk Weaving Thread", "Ascended"),
          46745: ("spool_of_thick_elonian_cord", "Spool of Thick Elonian Cord", "Ascended")}


def the_template() -> str:
    """The wiki's Template:Pact Supply Network Agent row in its own shape: the day's index from 29 October 2015
    08:00 UTC, a place a day for each region (day 4 the picture's), and the example table's NPCs row."""
    blocks = []
    for column, region in enumerate(REGIONS):
        days = "\n".join(f" | {day} = {DAY_FOUR[column][1] if day == 4 else f'{region.title()} Place {day}'}"
                         for day in range(7))
        blocks.append(f"{{{{#vardefine:{region}|{{{{#switch: {{{{#var:index}}}}\n{days}\n}}}}}}}}")
    npcs = "".join(f"| [[{agent}]]\n" for agent, *_ in DAY_FOUR)
    return ("<includeonly>{{#if: <!-- hide whitespace -->\n"
            "{{#vardefine:index|{{#expr: (({{#time: U | {{{date|now}}} {{{1|}}} }} - {{#time: U | 2015/10/29 08:00 }})"
            "/(60*60*24)) mod 7 }}}}\n\n" + "\n\n".join(blocks) + "\n}}\n"
            "{{#arraymap: {{{locations|maguuma wastes, maguuma jungle, orr, kryta, shiverpeaks, ascalon}}} |,|@@@| x }}"
            "</includeonly><noinclude>\n|- style=\"font-size:smaller\"\n| NPCs:\n" + npcs + "|-\n</noinclude>")


def a_map(map_id: int, name: str, places: list[tuple[str, str, str]]) -> dict:
    return {"id": map_id, "name": name, "default_floor": 1,
            "continent_rect": [[0, 0], [1000, 1000]], "map_rect": [[-1000, -1000], [1000, 1000]],
            "points_of_interest": {str(n): {"name": place, "type": kind, "coord": [10, 10], "id": n,
                                            "chat_link": code}
                                   for n, (place, kind, code) in enumerate(places, start=map_id * 10)},
            "sectors": {}, "mastery_points": [], "tasks": {}, "skill_challenges": [], "adventures": []}


def write_rows(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(r) for r in [{"_compass": {"endpoint": path.parent.name}}] + rows) + "\n",
                    encoding="utf-8")


def a_reference(*, read_at: str = "2026-09-29T05:33:02Z") -> Path:
    root = temp_root() / "reference"
    write_rows(root / "api-achievement-categories" / "achievements-categories.jsonl", [
        {"id": 475, "name": "Daily Raid Bounties", "observed_at": read_at,
         "achievements": [{"id": i} for i in BOUNTIES_TODAY], "tomorrow": [{"id": i} for i in BOUNTIES_TOMORROW]}])
    names = [{"id": i, "name": f"Raid Bounty: {n}", "flags": ["Daily"]}
             for i, n in {**BOUNTIES_TODAY, **BOUNTIES_TOMORROW}.items()]
    names.append({"id": 9125, "name": "Weekly Raid Encounters", "flags": ["Weekly"],
                  "bits": [{"type": "Text", "text": part} for part in STRIKE_PARTS]})
    write_rows(root / "api-achievements" / "achievements.jsonl", names)
    write_rows(root / "api-dailycrafting" / "dailycrafting.jsonl", [{"id": slug} for slug, _, _ in CRAFTS.values()])
    page = root / "wiki-pact-supply" / "pact-supply.jsonl"
    write_rows(page, [{"title": "Pact Supply Network Agent", "wikitext": "the page"},
                      {"title": "Template:Pact Supply Network Agent row", "revid": 2544046,
                       "wikitext": the_template()}])
    maps = [a_map(map_id, map_name, [(place, kind, code)]) for _, place, map_id, map_name, kind, code in DAY_FOUR]
    maps.append(a_map(1400, "Fields of Ruin (Private)", [("Haymal Gore", "landmark", "[&BA8CAAA=]")]))
    continents = root / "api-continents" / "continents.jsonl"
    continents.parent.mkdir(parents=True, exist_ok=True)
    continents.write_text("\n".join(json.dumps(r) for r in [
        {"_compass": {"endpoint": "continents"}},
        {"id": 1, "compass_kind": "continent", "name": "Tyria"},
        {"id": 1, "compass_kind": "floor", "continent_id": 1,
         "regions": {"1": {"name": "Tyria", "maps": {str(m["id"]): m for m in maps}}}}]) + "\n", encoding="utf-8")
    maps_on_disk.cache_clear()
    return root


def the_items() -> dict[int, SimpleNamespace]:
    items = {i: SimpleNamespace(id=i, name=name, rarity=rarity, icon=f"https://render.example/{i}.png")
             for i, (_, name, rarity) in CRAFTS.items()}
    for ident, rarity in ((79514, "Exotic"), (86374, "Masterwork")):
        items[ident] = SimpleNamespace(id=ident, name="Karmic Retribution", rarity=rarity,
                                       icon=f"https://render.example/{ident}.png")
    return items


def an_account(*, read: str = "2026-09-29T05:14:10Z", bounties_done=(), strike_bits=(), crafts_done=None,
               match: dict | None = None) -> AccountState:
    account = AccountState()
    for area in ("achievements", "dailycrafting"):
        account.areas[area] = AreaStatus(area, True, at=read, last_observed=read)
    account.achievements = {i: AchievementProgress(i, done=True) for i in bounties_done}
    if strike_bits:
        account.achievements[9125] = AchievementProgress(9125, current=len(strike_bits),
                                                         bits=frozenset(strike_bits))
    account.daily_done = set(slug for slug, _, _ in CRAFTS.values()) if crafts_done is None else set(crafts_done)
    account.holdings = {86374: SimpleNamespace(total=4334)}
    if match is not None:
        account.wvw_match = match
    return account


def counted(now: _dt.datetime = NOW) -> dict[str, Judged]:
    return {"daily": Judged("daily", False, last_daily_reset(now)),
            "weekly": Judged("weekly", False, last_weekly_reset(now))}


def a_row(key: str, account: AccountState | None = None, *, now: _dt.datetime = NOW, judged=None,
          reference: Path | None = None) -> dict:
    seen = tasks.Seen(reference or a_reference(), account if account is not None else an_account(),
                      judged if judged is not None else counted(now), the_items(), now)
    return tasks.pinned_row(key, seen, "pin-1")


NEXT_DAILY = _dt.datetime(2026, 9, 30, 0, 0, tzinfo=_dt.timezone.utc)
#: The made account's lists were read at 05:14:10 UTC: "Read at 01:14." on his clock (block 40, section 6).
READ = f"Read at {local(_dt.datetime(2026, 9, 29, 5, 14, 10, tzinfo=_dt.timezone.utc))}."
NEXT_WEEKLY = _dt.datetime(2026, 10, 5, 7, 30, tzinfo=_dt.timezone.utc)
NEXT_MOVE = _dt.datetime(2026, 9, 29, 8, 0, tzinfo=_dt.timezone.utc)
MATCH = {"id": "1-2", "start_time": "2026-09-26T02:00:00Z", "end_time": "2026-10-03T01:58:00Z"}


class TheRowsReadAsThePicture(unittest.TestCase):
    """PART 6's rows, word for word, the numbers from the made data."""

    def test_raid_bounties_today(self) -> None:
        row = a_row(tasks.RAID_BOUNTIES.key)
        self.assertEqual(("Raid bounties today", f"change at {local(NEXT_DAILY)}"), (row["what"], row["when"]))
        self.assertEqual("Old Lion's Court, Fraenir of Jormag, Soulless Horror and Xunlai Jade Junkyard. "
                         f"None done yet today. {READ}", row["said"],
                         "PART 6's sentence, and since section 6 when the achievements were read, as every ticked row")
        self.assertEqual("clock", row["shape"])

    def test_wvw_skirmish(self) -> None:
        row = a_row(tasks.WVW_SKIRMISH.key, an_account(match=MATCH))
        reset = _dt.datetime(2026, 10, 3, 2, 0, tzinfo=_dt.timezone.utc)
        self.assertEqual(f"next at {local(_dt.datetime(2026, 9, 29, 6, 0, tzinfo=_dt.timezone.utc))}", row["when"])
        self.assertEqual(f"A new skirmish every 2 hours. Your matchup resets on {day_of(reset)} at {local(reset)}.",
                         row["said"])

    def test_weekly_reset(self) -> None:
        row = a_row(tasks.WEEKLY_RESET.key)
        self.assertEqual(f"{day_of(NEXT_WEEKLY)} at {local(NEXT_WEEKLY)}", row["when"])
        self.assertEqual("It brings back your Wizard's Vault week, raid rewards, the weekly Black Lion key, the weekly "
                         "achievements and the vendors' weekly limits.", row["said"])

    def test_pact_supply_network_agents(self) -> None:
        row = a_row(tasks.PSNA.key)
        self.assertEqual(f"until {local(NEXT_MOVE)}", row["when"])
        self.assertEqual(
            "Mehem the Traveled is at Restoration Refuge on Dry Top [&BIcHAAA=], The Fox at Lionguard Waystation "
            "Waypoint on Caledon Forest [&BEwDAAA=], Specialist Yana at Rally Waypoint on Straits of Devastation "
            "[&BNIEAAA=], Lady Derwena at Marshwatch Haven Waypoint on Bloodtide Coast [&BKYBAAA=], Despina Katelyn "
            "at Ridgerock Camp Waypoint on Frostgorge Sound [&BIMCAAA=] and Verma Giftrender at Haymal Gore on "
            f"Fireheart Rise [&BA8CAAA=]. They move at {local(NEXT_MOVE)}, and what they sell changes at "
            f"{local(NEXT_DAILY)}.", row["said"])
        self.assertEqual([code for *_, code in DAY_FOUR], [p["w"] for p in row["pieces"] if "w" in p],
                         "each code is the waypoint chip, from the game's map data")

    def test_daily_crafting(self) -> None:
        row = a_row(tasks.DAILY_CRAFTING.key)
        read = _dt.datetime(2026, 9, 29, 5, 14, 10, tzinfo=_dt.timezone.utc)
        self.assertEqual(f"back at {local(NEXT_DAILY)}", row["when"])
        self.assertEqual("All five made today: Charged Quartz Crystal, Glob of Elder Spirit Residue, Lump of "
                         "Mithrillium, Spool of Silk Weaving Thread and Spool of Thick Elonian Cord. "
                         f"Read at {local(read)}.", row["said"])
        drawn = [p["i"]["item_id"] for p in row["pieces"] if "i" in p]
        self.assertEqual([43772, 46744, 46742, 46740, 46745], drawn, "each craft's icon before its name")

    def test_weekly_strike_missions(self) -> None:
        row = a_row(tasks.WEEKLY_STRIKES.key)
        self.assertEqual(f"back on {day_of(NEXT_WEEKLY)} at {local(NEXT_WEEKLY)}", row["when"])
        self.assertEqual({"text": "None of the 14 done yet this week.", "ok": False, "by_api": True}, row["tick"])
        self.assertEqual([{"t": READ}], row["pieces"], "when the achievements were read (section 6)")
        self.assertEqual("tick", row["shape"])


class TheTicksCount(unittest.TestCase):
    def test_the_bounties_done_are_named(self) -> None:
        self.assertTrue(a_row(tasks.RAID_BOUNTIES.key, an_account(bounties_done=[9146]))["said"].endswith(
            f"One done today: Soulless Horror. {READ}"))
        self.assertTrue(a_row(tasks.RAID_BOUNTIES.key, an_account(bounties_done=[9138, 9196]))["said"].endswith(
            f"Two done today: Old Lion's Court and Xunlai Jade Junkyard. {READ}"))
        self.assertTrue(a_row(tasks.RAID_BOUNTIES.key, an_account(bounties_done=list(BOUNTIES_TODAY)))["said"]
                        .endswith(f"All four done today. {READ}"))

    def test_the_bounties_change_with_the_day(self) -> None:
        tomorrow = NOW + _dt.timedelta(days=1)
        self.assertTrue(a_row(tasks.RAID_BOUNTIES.key, now=tomorrow)["said"].startswith(
            "Gorseval, Temple of Febe, Harvest Temple and Ura."), "the next UTC day is the read's tomorrow")
        later = a_row(tasks.RAID_BOUNTIES.key, now=NOW + _dt.timedelta(days=2))
        self.assertEqual(BOUNTIES_NOT_ON_RECORD.format(day="29 September"), later["said"],
                         "a day the list on disk does not cover is said, never another day's four")

    def test_a_tick_before_his_first_login_says_the_reset_sentence(self) -> None:
        stale = {"daily": Judged("daily", True, last_daily_reset(NOW), "last_modified"),
                 "weekly": Judged("weekly", False, last_weekly_reset(NOW))}
        sentence = NOT_SINCE_DAILY_RESET.format(clock=local(last_daily_reset(NOW)))
        row = a_row(tasks.RAID_BOUNTIES.key, an_account(bounties_done=[9146]), judged=stale)
        self.assertTrue(row["said"].endswith(f"{sentence} {READ}"), row["said"])
        crafts = a_row(tasks.DAILY_CRAFTING.key, judged=stale)
        self.assertIn(sentence, crafts["said"])
        self.assertNotIn("made today", crafts["said"])

    def test_a_list_read_before_the_reset_is_not_counted(self) -> None:
        row = a_row(tasks.DAILY_CRAFTING.key, an_account(read="2026-09-28T23:40:00Z"))
        self.assertIn("Last read before the daily reset", row["said"])

    def test_the_crafts_say_which_are_made(self) -> None:
        none = a_row(tasks.DAILY_CRAFTING.key, an_account(crafts_done=[]))["said"]
        self.assertTrue(none.startswith("None made yet today: Charged Quartz Crystal, "), none)
        some = a_row(tasks.DAILY_CRAFTING.key, an_account(crafts_done=["lump_of_mithrilium",
                                                                       "charged_quartz_crystal"]))["said"]
        self.assertTrue(some.startswith("Two made today: Charged Quartz Crystal and Lump of Mithrillium. Not yet: "
                                        "Glob of Elder Spirit Residue, Spool of Silk Weaving Thread and Spool of "
                                        "Thick Elonian Cord. Read at "), some)

    def test_the_strikes_count_their_parts(self) -> None:
        some = a_row(tasks.WEEKLY_STRIKES.key, an_account(strike_bits=[0, 4, 5]))["tick"]
        self.assertEqual(("Three of the 14 done this week.", False), (some["text"], some["ok"]))
        every = a_row(tasks.WEEKLY_STRIKES.key, an_account(strike_bits=range(14)))["tick"]
        self.assertEqual(("All 14 done this week.", True), (every["text"], every["ok"]))

    def test_no_match_on_record_guesses_no_time(self) -> None:
        row = a_row(tasks.WVW_SKIRMISH.key)
        self.assertEqual(NO_TIME, row["when"])
        self.assertEqual(f"A new skirmish every 2 hours. {NO_WVW_MATCH}", row["said"])

    def test_a_match_read_last_week_still_steps_its_clocks(self) -> None:
        later = NOW + _dt.timedelta(days=7)
        row = a_row(tasks.WVW_MATCHUP.key, an_account(match=MATCH), now=later)
        reset = _dt.datetime(2026, 10, 10, 2, 0, tzinfo=_dt.timezone.utc)
        self.assertEqual(f"{day_of(reset)} at {local(reset)}", row["when"])


class TheBoxHoldsThemAll(unittest.TestCase):
    """His pins and his own rows, all in one place (the picture's P3)."""

    def setUp(self) -> None:
        self.reference = a_reference()
        self.mine = Mine(path=Mine.file(temp_root() / "state"))
        self.mine.pin("Convergence", kind="event", key="Convergence")
        for task in (tasks.RAID_BOUNTIES, tasks.WVW_SKIRMISH, tasks.WEEKLY_RESET, tasks.PSNA, tasks.DAILY_CRAFTING,
                     tasks.WEEKLY_STRIKES):
            self.mine.pin(task.name, kind=tasks.KIND, key=task.key)
        self.mine.add(tasks.PSNA_GOODS.name, kind=tasks.KIND, cadence="daily", key=tasks.PSNA_GOODS.key)
        self.mine.add("Kill 25 for Karmic Retribution", cadence="daily")
        self.mine.add("Rich Orichalcum Vein", kind=command.PARKING_KIND, cadence="daily")

    def the_box(self) -> dict:
        from compass.projects import ProjectStore

        return command.appointments(ProjectStore([]), {}, self.mine, {}, NOW, account=an_account(match=MATCH),
                                    judged=counted(), reference_dir=self.reference, names=the_items())

    def test_the_clocked_rows_stand_among_his_pins_and_the_ticked_after_them(self) -> None:
        box = self.the_box()
        self.assertEqual(["Convergence", "Raid bounties today", "WvW skirmish", "Weekly reset",
                          "Pact Supply Network Agents", "Daily crafting", "Weekly strike missions"],
                         [r["what"] for r in box["pinned"]])
        self.assertEqual([None, "clock", "clock", "clock", "clock", "clock", "tick"],
                         [r.get("shape") for r in box["pinned"]])

    def test_his_own_rows_follow_and_the_parking_spot_stays_on_the_checklist(self) -> None:
        box = self.the_box()
        self.assertEqual(["Pact Supply Network Agents: buy the day's goods", "Kill 25 for Karmic Retribution"],
                         [r["what"] for r in box["yours"]])
        goods, words = box["yours"]
        self.assertEqual(f"back at {local(NEXT_DAILY)}", goods["when"])
        self.assertEqual("☐ tick it yourself One thing from each of the six agents, once a day.", goods["said"])
        self.assertEqual("☐ tick it yourself Written in your own words.", words["said"])
        self.assertEqual([{"t": "Kill 25 for "},
                          {"i": {"item_id": 86374, "icon": "https://render.example/86374.png", "rarity": "Masterwork"}},
                          {"t": "Karmic Retribution"}], words["name"],
                         "the item he names, with its icon: the Karmic Retribution he holds, of the two of that name")
        from compass.projects import ProjectStore

        checklist = command.checklist(None, self.mine, ProjectStore([]), {}, {}, NOW)
        self.assertEqual(["Rich Orichalcum Vein"], [r["name"] for r in checklist["yours"]])

    def test_the_overlay_passes_over_the_task_rows(self) -> None:
        from compass.overlay import box_appointment

        rows = command.rows_in_order(self.the_box())
        self.assertIsNone(box_appointment(rows[1:], {}, NOW), "a task row names no schedule entry")


class PinningATask(unittest.TestCase):
    def setUp(self) -> None:
        self.mine = Mine(path=Mine.file(temp_root() / "state"))
        self.state = SimpleNamespace(mine=lambda: self.mine)

    def post(self, body: dict) -> dict:
        from compass.server import AppState

        return AppState.command_post(self.state, "/api/command/pin", body)

    def test_the_agents_bring_the_day_s_goods_once(self) -> None:
        said = self.post({"what": "anything", "kind": "task", "key": "task:psna"})
        self.assertEqual(("Pact Supply Network Agents", "task", "task:psna"),
                         (said["pin"]["what"], said["pin"]["kind"], said["pin"]["key"]))
        self.assertEqual(["Pact Supply Network Agents: buy the day's goods"], [a.what for a in self.mine.activities])
        self.post({"kind": "task", "key": "task:psna"})
        self.assertEqual(1, len(self.mine.pins))
        self.assertEqual(1, len(self.mine.activities), "pinned again, nothing doubles")

    def test_a_task_is_pinned_by_its_own_key_never_typed_free(self) -> None:
        with self.assertRaises(ValueError):
            self.post({"what": "Map bonus rewards", "kind": "task", "key": "task:map-bonus"})
        with self.assertRaises(ValueError):
            self.post({"kind": "task", "key": "task:psna-goods"})


class ThePageDrawsThem(unittest.TestCase):
    def test_the_add_row_is_the_box_s_and_the_rows_are_drawn_from_pieces(self) -> None:
        root = Path(command.__file__).resolve().parent.parent / "web"
        page = (root / "index.html").read_text(encoding="utf-8")
        box = page[page.index('id="cc-appt-title"'):page.index('id="cc-check-title"')]
        for part in ('id="cc-own-note"', 'id="cc-add"', 'id="cc-add-cadence"', 'id="cc-add-at"', 'id="cc-add-go"'):
            self.assertIn(part, box)
        script = (root / "command.js").read_text(encoding="utf-8")
        # Its take-off is made by the page's one takeOff since block 55 (section 3): the row greys at the press.
        self.assertIn("function shapedRow(row, takeIt, link)", script)    # the link's words since block 56 (4)
        self.assertIn('window.compassIcon.make(p.i)', script)
        self.assertIn('(a.yours || []).forEach', script)
        self.assertNotIn("c.add_box", script)

    def test_the_numbers_have_one_table(self) -> None:
        from compass.words import number_words

        self.assertEqual(["one", "five", "ten", "14"], [number_words(n) for n in (1, 5, 10, 14)])
        self.assertNotIn("_NUMBERS = {", Path(command.__file__).read_text(encoding="utf-8"))


class ThePhoneCarriesTheRows(unittest.TestCase):
    def test_a_task_row_is_said_as_the_box_says_it(self) -> None:
        from compass.mcp.tools import _appointment_words

        row = a_row(tasks.WEEKLY_STRIKES.key)
        self.assertEqual(f"None of the 14 done yet this week. {READ}", _appointment_words(row))
        self.assertEqual("Mount Balrior [&BK4OAAA=] · event · pinned by you",
                         _appointment_words({"part": "pinned", "where": "Mount Balrior", "waypoint": "[&BK4OAAA=]",
                                             "kind": "event"}))


if __name__ == "__main__":
    unittest.main()
