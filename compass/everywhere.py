"""Every source on disk that can speak about a thing, asked in one place.

Block 11, section 1.  His words on 20 September, after the fourth time in a week
that he was told "there is no data" when there was: *"YOU KEEP DOING THIS ... SO
MUCH WASTED TIME AND TOKENS AND MY MONEY BECAUSE OF THIS!!!"*  He was talking to
the design session; Compass has the same fault, and most of that night's findings
are cases of it:

* "no known way to obtain this" on a Perfect Mist Core, while gw2.app's own page
  for it says: double-click four Mist Core Fragments;
* "nothing on record says where this comes from" on ninety-three places that are
  all in ArenaNet's map data, on the right map, with coordinates;
* "cannot tell" on skins the account record answers; a seller with no waypoint, a
  meta with no timer, a locked collection, a WvW rank.

So there is one lookup, and **only it may say Compass does not know**.  Every
screen asks it before writing any sentence of that kind; the sentences
themselves are the constants below and live nowhere else.

What it asks, for one thing, by id and by name:

* his own recorded recipes, ArenaNet's crafting recipes, and the Mystic Crafting
  addon's recipes - the forge's and the rest;
* that addon's live vendor offers;
* **every kind** of entry on gw2.app's page for it, in ``acquisitionMethods`` and
  in ``usedIn``: vendoritem, containeritem, recipe, mysticforgerecipe,
  achievement, dailypsna, wvlisting - and ``customrecipe``, which nothing read
  before this block and which is how a Perfect Mist Core is made;
* the wiki's facts: who sells it, what contains it, what drops it, where it is
  gathered, what rewards it;
* the achievements whose own reward it is;
* ArenaNet's map data: a name that is a waypoint, a point of interest, a sector
  or a map is a **place**, and a place is somewhere he can go;
* the map chests and the event schedule with Compass's own additions;
* the wallet: a currency the game describes in its own words.

A viewer PC holds no item pages - its copy takes the packs and the one-file summary
instead (``compass.local_copy``) - so every read of a page goes
through :class:`compass.graph.gw2app_data.Gw2AppData`, which reads a pack when
the pages are not there.  Nothing here reads a page file directly.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

# ---------------------------------------------------------------- the words --
#
# The only sentences in Compass that say it does not know.  They are here, and
# nowhere else, because a sentence that can be written in six places is a
# sentence six screens can write without asking (list item 48).

#: A plan row nobody knows a way to.  The picture's own words (page 1, the
#: NOT KNOWN row).
NOT_KNOWN_ROW = ('Compass does not know how this is got. Nothing it has says: check in game, '
                 'and tell Compass with "record how it is made".')
#: What the Get more tab says in place of a price when no way is on record.
NOT_KNOWN_COST = "no known way to obtain this"
#: What a collection says when even the wiki's own page does not say what opens it.
NOT_KNOWN_UNLOCK = "nothing on record says what unlocks it"
#: What a gem store row says when nothing can ever tell whether he owns it.
CANNOT_TELL = "cannot tell"
#: A gem store thing none of the four places a price is kept has a price for
#: (block 13, section 3f): its cell shows "–" with these words as its title.
NO_STORE_PRICE = "no price on record yet"
#: A gem store thing with no dated period anywhere (block 13, 3b and 6d).
NO_STORE_DATES = "no store dates on record"
#: An earlier period of a gem store thing whose discount the wiki's history does
#: not carry (block 14, section 5e).
NO_DISCOUNT = "discount not on record"
#: Where a gem store price is kept, every one asked before NO_STORE_PRICE is said.
STORE_PRICE_SOURCES: tuple[str, ...] = (
    "the wiki's store list", "the wiki's historical store facts", "gw2.app's Gem Store seller",
    "the add-on database's Gem Store seller")
#: Where a dated store period is kept, every one asked before NO_STORE_DATES is said.
STORE_DATE_SOURCES: tuple[str, ...] = (
    "the game's own schedule", "its own wiki page", "the wiki's historical store facts")

# -- what the GAME's data does not say, said once (block 14, section 4d) -----
#
# List item 61: these were written in a dozen places - "nothing on record prices
# it" three times over (the plan, the alerts, the conditions).  A sentence about
# what the game's data says lives here, once, and every screen imports it; a
# sentence about what HIS RECORDER has or has not read stays with the recorder's
# words (tests/test_compass_asks_every_source.py names every one allowed outside
# this file, and why).

#: A thing nothing on record puts a price on.  Was the plan's NOT_PRICED_AT_ALL,
#: the alerts' NO_PRICE and the conditions' NO_PRICE.
NOT_PRICED = "nothing on record prices it"
#: An earned-by-playing row nothing on disk explains.
NOT_KNOWN_WHERE = "nothing on record says where this comes from"
#: A requirement of a collection, a story or a mastery nothing on disk explains.
NOT_KNOWN_HOW = "nothing on record says how to do this"
#: A thing the cost model can only buy, when the plan asks for its usual way.
NOT_KNOWN_ORDINARY = "nothing on record says the ordinary way to get this"
#: A daily chest whose meta nothing on disk names.
NOT_KNOWN_META = "nothing on record says which meta pays it"
#: A project nothing on disk gives a single requirement for.
NOT_KNOWN_NEEDS = "nothing on record says what {name} needs, so there is no plan to show yet"
#: A mastery tier whose track nothing on disk names.
NOT_KNOWN_TRACK = "which track it belongs to is not on record; unknown, check in game"
#: A mastery track whose region nothing on disk names.
NOT_KNOWN_REGION = "which region pays for it is not on record - unknown, check in game"
#: The API's hero points: it answers [] for every character (a bug since End of
#: Dragons' "What Lies Beneath"), so no hero point can be checked.
HERO_POINTS_UNCHECKABLE = ("the API answers with no hero points for any character, so this cannot be "
                           "checked - unknown, check in game")
#: A guild upgrade: the reference holds no guild upgrade list.
NO_GUILD_UPGRADES = "guild upgrades are not loaded; unknown, check in game"
#: The Command Center's line under what the game is stopping.
NOT_KNOWN_THINGS = "Compass does not know how to get {many:,} thing{s}: {named}"
#: What the typed Item command says under HOW TO GET IT when only the trading
#: post is on record.
NOTHING_BEYOND_THE_TP = "nothing on record beyond the trading post"
#: A plan whose thing nothing on record makes.
ONLY_BUYING = "Nothing on record makes this, so the plan is to buy it: {price}"
#: Get more's label for a road whose kind nothing on record names.
NO_KNOWN_WAY_LABEL = "No known way"
#: A seller the add-on database lists with a placeholder for a name.
NO_VENDOR_NAME = "a vendor (name not on record)"
#: The Wizard's Vault season whose end no source gives.
NO_SEASON_END = "this season's end is not on record"
#: ArenaNet's map data, where a seller's place is.
NO_MAP_DATA = "map data not loaded"
NO_MAP = "map not on record"
NO_SPOT = "in {map} (exact spot not on record)"
NO_WAYPOINT_ON_MAP = "in {map} (no waypoint on record for that map)"
#: A container's contents whose amounts the wiki's drop research leaves out.
NO_AMOUNTS = "amounts not recorded"
#: A salvage that gives one of three kinds of charm or symbol, which the wiki
#: does not say.
NOT_WHICH_KIND = "one of three kinds, which is not recorded - not priced"
#: A parking spot whose page nobody has read yet.
NO_SPOT_PAGE = "not on record yet"
#: A drop whose map Black Box's archive does not name.
NO_MAP_NAME = "not on record"
#: ...and a drop of Compass's own record heard while no window listened where he
#: plays: nothing said where he stood, so its map goes in the NOT KNOWN box
#: (block 17, section 7), with this said on the box's hover.
NO_MAP_HEARD = "heard while the window on the PC that plays was closed: nothing said where you stood"
#: A Drops row of a wallet currency whose quantity is more than the plans can spend today
#: through priced routes (``CurrencyRate.value_of`` None): its worth goes in the NOT KNOWN
#: box in place of the coins (block 33, section 3a) - never a blank, never the smallest
#: rung times the quantity.  The block's words, exactly.
BEYOND_THE_PLANS = "more than the plans can spend today"
#: A Drops row whose magic find nothing recorded - a trade, or a row with no
#: number - in the "magic find" column (block 17, section 8; his words).
NO_MAGIC_FIND = "not recorded"
#: The health window's drop cards (block 17, section 9) when there is nothing to
#: read: the recorder's health file has no "drf" part (a recorder from before
#: block 17), and Compass's own record has no line yet.
NO_DRF_PART = "the recorder's health file says nothing about DRF yet"
NO_DROP_HEARD = "no drop heard yet"
#: The difference log of the two meta schedules, when one of them is not loaded.
NO_SCHEDULE = "one of the two schedules is not on record yet"
#: A timed thing no schedule on disk gives a time to (block 14, section 6b).
NO_TIME = "no time on record"
#: ...and a meta the wiki says has no timer at all: players start it.  Never "no
#: time on record" there, which says a schedule forgot something (block 12, 6d).
NO_TIMER = "no timer: players start it"
#: The Diminishing returns tab (block DR1; the approved pages of 28 September): a character
#: whose Karmic Retribution all came before the first kill any record counted has no run to
#: show, and the NOT KNOWN box says why.  ``{day}``: the first kill on record ("23 Sep").
NO_KILL_COUNTS = "Kills were not counted before {day}, so there is no run to show."
#: ...a character whose Karmic Retribution since kills were counted all dropped with no kill and no
#: position of any PC on record around them - no reading in the two minutes before each (block DR2,
#: section 2; Monitored's two of 28 September, 19:53): no run to show, and not because of the day.
NO_KILLS_OR_POSITIONS = "No kills or positions were on record when they dropped, so there is no run to show."
#: ...under the tab's "By map" rows, the drops no position places on a map: no reading of any PC in
#: the two minutes before them (block DR2, section 2).  ``{n}`` how many, ``{kr}`` the item as the
#: page draws it.
NO_POSITION_FOR_THE_MAP = "{n} {kr}dropped where no position says which map."
#: ...a character's first run on record with no reading of that character before it (block 34, section 2;
#: the checks of DR1 and DR2): its before-it cell said "Straight after the run before." with no run before.
NOTHING_BEFORE_THE_RUN = "Nothing on record before this run."
#: ...and a character whose Karmic Retribution since kills were counted dropped where a position places
#: it, with no kill of his around it - the add-on not running, or a kill that was not his killing blow
#: (block 34, section 2; the check of DR2's made "Made Nokill").
NO_KILL_OF_YOURS = "No kill of yours was on record when it dropped, so there is no run to show."
#: The map's heading when no PC has said where he is for longer than the position card's five minutes -
#: the game shut everywhere - over the line "Your position: last seen at <time> on <map>" (block 34, section
#: 7; the check of 687be43, Finding 19: "where you are now" stood over a position 14 h 55 min old).
WHERE_LAST_SEEN = "where you were last seen"
#: The phone's "done today" / "done this week" when the account has not been logged in since the reset (block
#: 34, section 9; the design chat's sentences, for his yes): the game updates those lists only while he is logged
#: in, so until then they are the day or the week before.  ``{clock}``: the reset on his own clock ("20:00"),
#: ``{day}``: its weekday ("Monday").
NOT_SINCE_DAILY_RESET = ("Not logged in since the daily reset ({clock}): the game's list is yesterday's, so "
                         "nothing is counted yet.")
NOT_SINCE_WEEKLY_RESET = ("Not logged in since the weekly reset ({day} {clock}): the game's list is last week's, "
                          "so nothing is counted yet.")
#: ...and when he has logged in since, but this list's own last read is from before the reset - the newest read of it
#: failed, and the list is the one an older read carried (block 40, section 2: the reset check's third guard).
READ_BEFORE_DAILY_RESET = ("Last read before the daily reset ({clock}): the game's list is yesterday's, so nothing is "
                           "counted yet.")
READ_BEFORE_WEEKLY_RESET = ("Last read before the weekly reset ({day} {clock}): the game's list is last week's, so "
                            "nothing is counted yet.")
#: The checklist row's short form of any of the four above, on one line of its narrow state column - the whole
#: sentence on hover and in the phone's answer (block 41, section 1g; the block-40 check's Finding 19: the whole
#: sentence wrapped over four lines there).  ``{older}``: "yesterday's" or "last week's".
NOT_COUNTED_YET = "Not counted yet: the game's list is {older}."
#: The Appointments box's game tasks (block 40, section 3) where what a row reads is not on record: today's raid
#: bounties when the game's list of them on disk is not today's or tomorrow's (``{day}``: the day it is for, "30
#: September" - the list is read again after each daily reset since section 5)...
BOUNTIES_NOT_ON_RECORD = "Today's raid bounties are not on record yet: the game's list on disk is for {day}."
#: ...a list of his account the recorder has not read yet (``{what}``: "your achievements", "your daily crafting")...
NOT_READ_YET = "Not read yet: the recorder reads {what} every 30 minutes."
#: ...his WvW match, before the recorder has read it (section 5): no skirmish time and no reset day is guessed...
NO_WVW_MATCH = "No read of your WvW match is on record yet, so its times are not known."
#: ...and a list of the game's the reference on disk does not hold (``{what}``: "the weekly strike missions", "the
#: Pact Supply Network Agents' places", "the daily crafts").
NOT_ON_DISK = "The game's list of {what} is not on disk."
#: The Diminishing returns tab with no kill count on any record - between an install and the first kill counted
#: (the saved-logs import, or the add-on's first day file): no run to show, and the tab says only this (block 35,
#: section 7a; the report of block 34, Finding 1: the tab answered 500 and drew two empty boxes).
NO_KILL_COUNTED_YET = "No kill has been counted yet, so there is no run to show."
#: A wallet currency or a coin pickup whose message says nothing of where it came from (block 31, section 6c;
#: block 35, section 6: a plain coin pickup left the Drops tab's "from" cell empty where Karma said this) - said
#: in place, never a blank.
NOT_SAID_WHERE_FROM = "the feed does not say where it came from"
#: The phone's drops answer while the door warms the drops record (block 43, section 4; his 248): it answers from the
#: days that are ready and says which days it leaves out - never an answer that looks whole.  ``{done}`` of ``{days}``
#: ("4 of 23 days"), ``{left}`` ("2 days"), ``{names}`` (the days, newest first: "2026-09-25 and 2026-09-24").  No
#: comma of its own: with a list of three days and "and 2 more" it stays one sayable sentence (``mcp.words.problems``).
DROPS_WARMING = ("Compass is still warming the drops record ({done} of {days} ready) and this answer leaves out {left} "
                 "you asked for: {names}; ask again in a few minutes for all of them")
#: ...and a species the game gives no name - ArcDPS's saved logs and the karma add-on name it
#: only by a placeholder ("ch27033-5399"), and every other source was asked (THE GATE,
#: tools/design-session/find_everywhere.py): it is said by its number, "species 27033".
NO_SPECIES_NAME = "(the game gives it no name)"
#: The price of an item over time (block 41, section 4; THE list item 185: compass.history.over_time), said in place
#: on the Item tab's chart, by the CLI item screen and in the phone's averages - never a blank, never a zero: an item
#: with no price in any record Compass keeps (no point of the recorder's series, no line of the history store)...
NO_PRICES_YET = "Compass has no prices of it yet"
#: ...a window that ends before the first price on record for it (``{day}``: its first day, "2012-10-12")...
NO_PRICE_BEFORE = "no price recorded before {day}"
#: ...and a window between two of its prices with none inside it (``{since}`` and ``{until}``: its days).
NO_PRICES_BETWEEN = "No prices recorded between {since} and {until}."
#: ...and, on a PC that only views (block 41, section 5), a window the history store's hourly or minute figures would
#: answer on DEDICATED-PC: this PC holds its daily part alone (``{first}`` and ``{last}``: the chart's own words for
#: the period drawn by the day, "2 Sep 2026").
DAILY_ONLY_HERE = "this PC holds the daily history only: {first} to {last} by the day (DEDICATED-PC holds it by the hour)"
#: ...and, on a PC that only views (block 42, section 1(a); question 224), a window reaching before the recorder's first
#: day when the history store's file could not be read from the NAS - the NAS not answering, or the mirror's folder not
#: there - said in the chart's covers line and in the Item Prices panel's source line (``{day}``: the chart's own words
#: for the recorder's first day in the window, "10 Sep 2026").
NAS_HISTORY_UNREAD = "the history before {day} lies on the NAS and could not be read now"
#: THE ROTATION HELPER (rotation 1; THE list item 187).  A step of a pulled loop the benchmark log never cast, in its
#: first full repetition of the loop (Snow Crows writes a skill the benchmark did not need there).
NO_CAST_IN_THE_LOG = "no cast in the log"
#: ...a precast step cast before the log began: the build page says how long before the fight it may be cast.
BEFORE_THE_LOG = "cast before the log began"
#: A character whose active bar no Snow Crows benchmark build matches (his 64: then a list to pick from).
NO_BENCHMARK_MATCH = "no benchmark build matches {name}'s bar: {profession}, {specialisation}, {weapons}"
#: ...the parts of that sentence a bar can lack.
NO_ELITE_SPECIALISATION = "no elite specialisation"
NO_WEAPONS = "no weapons"
#: A character in no characters record (a new one, or the record not read yet).
NOT_IN_THE_CHARACTERS_RECORD = "{name} is not in the characters record yet, so no build can be matched"
#: A build matched or picked whose rotation the refresh job has not read yet (it reads one at its next hourly pass,
#: on the PC the refresh job runs on).
ROTATION_NOT_READ_YET = "{build}: its rotation is not read yet"
#: A build of his pick list whose page none of Compass's readers can read (block 43, section 3; his 241 and 256):
#: never silent - the pick list row says so, with the reader's own reason in plain words.
CANNOT_READ_THE_PAGE = "Compass cannot read this build's page: {reason}"
#: ...and a build whose benchmark log dps.report no longer holds opens with its log, the reason after it unchanged
#: ("its log is not on dps.report (404)"; block 47, (b) - the block-46 report's Finding 7); a page keeps "page".
CANNOT_READ_THE_LOG = "Compass cannot read this build's log: {reason}"
#: A build read whose loop the benchmark log does not time (block 44, section 1(h): "Condition Evoker Specialized
#: Elements - Scepter & Focus" refused the whole copy of 2 October 22:05): kept, with these words on its own row -
#: never a reason to refuse the copy.
LOOP_NOT_TIMED = "its loop is not timed by its log"
#: The food or the utility of a build, none held anywhere the holdings record reads.
NONE_HELD = "none in your bags, bank or materials"
#: ...and the same row while this window has not read his holdings yet: never "none" for a count not read.
HOLDINGS_NOT_READ = "your holdings are not read yet"
#: No builds.json at all: the refresh job has not made its first pass of the rotations.
NO_ROTATIONS_YET = "no rotations are read yet: Compass's refresh job reads them at its next pass"
#: A character he has picked no build for: his pick decides the build, never the match - no pick, no strip (block 42,
#: section 2(b); his 167).  The add-on's two approved words of rotation 1 (his 168), joined.
PICK_A_BUILD = "no rotation from Compass yet: pick a build"
#: THE FOUR BUILD SITES (block 49; THE list items 197 and 198).  A build of a site whose rotation none of Compass's
#: readers reads into skills (GuildJen's prose that names no skill of the page's bars, a page with no rotation part):
#: listed and offered, never drawn on the strip - its pick list entry says so after its words, and its row the reason.
NO_ROTATION_COMPASS_CAN_READ = "no rotation Compass can read"
#: A build of kind "priority" (aw2.help's, Snow Crows' AccessiBuilds, a priority list): the strip's row of its skills
#: in order, its words (his 335 - "works for me for those low intensity builds").
USE_OFF_COOLDOWN = "use these off cooldown, in this order"
#: A pick list entry's words (his 337: "name, site, updated words, apm if there is any which stands for actions per
#: minute"): "<name> · <site> · <the site's updated words> · <n> apm" - the apm part only where the site states it, the
#: site's own words as it writes them (his 336); a build with no readable rotation " · no rotation Compass can read"
#: after them.
CHOICE_SEPARATOR = " · "
CHOICE_APM = "{apm} apm"


def choice_words(name: str, site: str, updated: str = "", apm: str | int | None = None, readable: bool = True) -> str:
    """"<name> · MetaBattle · last updated on <date> and is up to date for the <date> patch · 30 apm" -
    an entry of the pick list in his words (block 49, section 3); a part the site does not state is left out."""
    parts = [str(name or "").strip(), str(site or "").strip()]
    if str(updated or "").strip():
        parts.append(str(updated).strip())
    if apm not in (None, ""):
        parts.append(CHOICE_APM.format(apm=apm))
    if not readable:
        parts.append(NO_ROTATION_COMPASS_CAN_READ)
    return CHOICE_SEPARATOR.join(p for p in parts if p)


#: The health page's refresh row, for the four sites at once (block 49, section 5): "<site> <n> builds (<n> read)" for
#: the first, "<site> <n> (<n> read)" for the others, then the Peu way.
SITE_COUNTS_FIRST = "{site} {builds:,} builds ({read:,} read)"
SITE_COUNTS = "{site} {builds:,} ({read:,} read)"
#: A site not read on this PC yet, in the same line.
SITE_NOT_READ_YET = "{site} not read yet"
#: The way to the needle's target (block 44, section 4): its map has no walked network - no pack of his has a ground
#: trail there and he has not walked it - so there is no way, and the overlay draws its straight line.  The sentence
#: names the TARGET's map (block 45, section 1(d); his 286): under "Lowland Shore · where you are now" it read as if
#: Lowland Shore had none.  ``{map}`` is the map's name ("this map" when the map data has none).
NO_ROUTES_HERE = "no routes known for {map} yet"


def no_routes_for(map_name: str | None) -> str:
    """"no routes known for Victory or Death yet" - the target's map named."""
    return NO_ROUTES_HERE.format(map=str(map_name or "").strip() or "this map")
#: ...and a target that lies off every piece of the known ground (no point of it within 60 m, no big piece within
#: 300 m): the way's last stretch is the straight line through the air (his 264).
TARGET_OFF_THE_KNOWN_GROUND = "the target lies off every known path: the last stretch is through the air"


def no_time(meta: str = "", on_a_timer: bool = True) -> str:
    """What a daily chest no schedule on disk has says in place of a time.

    The meta the wiki says pays it, named, and then either "no time on record"
    or - where the wiki says the meta is not on a timer - "no timer: players
    start it" (block 14, section 6b; list item 79): "Into the Spider's Lair ·
    no timer: players start it".  Never a guessed time.
    """
    said = NO_TIME if on_a_timer else NO_TIMER
    return f"{meta} \u00b7 {said}" if meta else said

#: Every one of them, for the test that walks the screens.
#: The keeper's sentence in the health window (block 34, section 12): the NAS archive holds every record Compass
#: cannot make again, up to a time; or what waits for it and since when; and what it refused.
KEEPER_HOLDS = "the NAS holds every record up to {clock}"
KEEPER_WAITING = "{files} waiting for the NAS since {clock}"
KEEPER_REFUSED = "{files} refused: shorter than the copy on the NAS ({names})"
KEEPER_NOT_YET = "the keeper has not been to the NAS yet"
#: ...and until every part of it has had its first round since the recorder started: never "every record" before
#: that, and nothing is wrong - the health row draws it in the muted colour (block 37, section 4; the check of
#: f5bae75, Finding 4; his 78).
KEEPER_FIRST_ROUND = "The keeper's first round: {done} of {parts} parts done."
#: ...and where the settings name no keeper folder: no keeper, said in the health window's row and by `check`
#: (block 36, section 5; the check of cef1e4f, Finding 15; his 56: the default pointed at his real archive).
KEEPER_NONE_NAMED = "No NAS keeper folder is named in the settings: nothing is kept on the NAS."
KEEPER_NONE_NAMED_CHECK = "no keeper folder is named in the settings - nothing is kept on the NAS"

SENTENCES: tuple[str, ...] = (NOT_KNOWN_ROW, NOT_KNOWN_COST, NOT_KNOWN_UNLOCK, CANNOT_TELL,
                              NO_STORE_PRICE, NO_STORE_DATES,
                              NOT_KNOWN_WHERE,
                              "nothing in the data says where this comes from",
                              NOT_KNOWN_HOW, NOT_KNOWN_ORDINARY, NO_KILL_COUNTS, NO_SPECIES_NAME,
                              NO_KILLS_OR_POSITIONS, NO_POSITION_FOR_THE_MAP, NOTHING_BEFORE_THE_RUN,
                              NO_KILL_OF_YOURS, WHERE_LAST_SEEN, NOT_SINCE_DAILY_RESET, NOT_SINCE_WEEKLY_RESET,
                              READ_BEFORE_DAILY_RESET, READ_BEFORE_WEEKLY_RESET, NOT_COUNTED_YET,
                              BOUNTIES_NOT_ON_RECORD, NOT_READ_YET, NO_WVW_MATCH, NOT_ON_DISK,
                              KEEPER_HOLDS, KEEPER_WAITING, KEEPER_REFUSED, KEEPER_NOT_YET, KEEPER_FIRST_ROUND,
                              NOT_SAID_WHERE_FROM,
                              NO_KILL_COUNTED_YET, KEEPER_NONE_NAMED, KEEPER_NONE_NAMED_CHECK,
                              NO_PRICES_YET, NO_PRICE_BEFORE, NO_PRICES_BETWEEN, DAILY_ONLY_HERE,
                              NAS_HISTORY_UNREAD, NO_ROUTES_HERE, TARGET_OFF_THE_KNOWN_GROUND)

def store_price_unknown(asked: Iterable[str]) -> str:
    """"no price on record yet" - said only once every place a price is kept was asked.

    The gem store's state module asks the four in turn and hands over the list it
    asked; a list missing one of them is a question not finished, and is refused
    rather than answered (block 13, section 3f; list item 48).
    """
    missing = [one for one in STORE_PRICE_SOURCES if one not in set(asked)]
    if missing:
        raise ValueError("not every price source was asked: " + ", ".join(missing))
    return NO_STORE_PRICE


def store_dates_unknown(asked: Iterable[str]) -> str:
    """"no store dates on record" - said only once every dated source was asked."""
    missing = [one for one in STORE_DATE_SOURCES if one not in set(asked)]
    if missing:
        raise ValueError("not every dated source was asked: " + ", ".join(missing))
    return NO_STORE_DATES


# -- what is in a box (block 17, section 1a) ----------------------------------
#
# A box of lasting things - Braham's Heavy Armor Skin, a mini three-pack, a
# backpack set - read "used up, nothing to own" on the gem store, because the
# rule took the API's Container type as used up (76 rows on 23 September).  A
# box is answered through what is in it, the way the catalogue's bundles are,
# and what is in it is asked of every place that lists it, in this order.

#: A gem store box no source on disk lists the contents of.  His words, 23 Sep.
NO_BOX_CONTENTS = "not known: no source lists what is in this box"
#: Every place that can list what is in a box, in the order they are asked.  The
#: API's own item never lists a container's contents today; it is asked all the
#: same, so the day it does, it answers.
BOX_CONTENT_SOURCES: tuple[str, ...] = ("the store's own list", "the game's API", "the wiki's facts", "gw2.app")
#: How a part comes out of its box: all of them, one he chooses, or one at random.
GUARANTEED, CHOICE, CHANCE = "guaranteed", "choice", "chance"


def box_contents_unknown(asked: Iterable[str]) -> str:
    """NO_BOX_CONTENTS - said only once every place that lists a box's contents was asked."""
    missing = [one for one in BOX_CONTENT_SOURCES if one not in set(asked)]
    if missing:
        raise ValueError("not every place that lists a box's contents was asked: " + ", ".join(missing))
    return NO_BOX_CONTENTS


@dataclass(frozen=True)
class BoxPart:
    """One thing that comes out of a box: its name, its API item where one is
    joined, and how it comes out (GUARANTEED, CHOICE or CHANCE)."""

    name: str
    item_id: int | None
    chance: str = GUARANTEED
    #: A currency of his wallet (Trade Contract), which is spent, never owned.
    currency: bool = False


@dataclass(frozen=True)
class Box:
    """What is in one box, and who said so."""

    parts: tuple[BoxPart, ...] = ()
    #: The place that listed the parts (one of BOX_CONTENT_SOURCES), "" when none did.
    listed_by: str = ""
    #: Every place asked, in order - all of them when none listed anything.
    asked: tuple[str, ...] = ()

    @property
    def random(self) -> bool:
        """One part at random: a dye kit, a mini egg, a mystery box."""
        return any(part.chance == CHANCE for part in self.parts)

    @property
    def choice(self) -> bool:
        """One part of his choosing: a voucher, a selection box."""
        return any(part.chance == CHOICE for part in self.parts)

    @property
    def whole(self) -> bool:
        """Every part comes out of it: a box of things."""
        return bool(self.parts) and not self.random and not self.choice

    @property
    def unknown(self) -> str:
        """NO_BOX_CONTENTS when no place listed anything, else ""."""
        return box_contents_unknown(self.asked) if not self.parts else ""


def _chance_of(said: Any) -> str:
    text = str(said or "").strip().lower()
    if text in ("", "guaranteed"):
        return GUARANTEED
    return CHOICE if text == "choice" else CHANCE


class _WikiBoxes:
    """The wiki's "Contains item" facts turned round - a box's page to what is in
    it - and its "Has game id" facts both ways, read from the facts file once per
    change of it.  Only those two properties' lines are parsed: the file is a
    quarter of a gigabyte and the rest of it is not needed here."""

    def __init__(self, path: Path) -> None:
        self.contains: dict[str, list[tuple[str, str, bool]]] = {}
        self.ids_of_page: dict[str, list[int]] = {}
        self.pages_of_id: dict[int, list[str]] = {}
        if not path.is_file():
            return
        with path.open(encoding="utf-8") as handle:
            for line in handle:
                if '"property": "Contains item",' in line:
                    kind = "contains"
                elif '"property": "Has game id",' in line:
                    kind = "id"
                else:
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                page = str(row.get("key") or row.get("page") or "")
                if not page:
                    continue
                extra = row.get("extra") or {}
                if kind == "id":
                    value = str(row.get("value") or "")
                    if value.isdigit():
                        self.ids_of_page.setdefault(page, []).append(int(value))
                        self.pages_of_id.setdefault(int(value), []).append(page)
                    continue
                chance = (extra.get("Has contained item chance") or [""])[0]
                closed = str((extra.get("Has availability") or [""])[0]).strip().lower() not in ("", "current")
                for box in extra.get("Contained in") or ():
                    self.contains.setdefault(str(box), []).append((page, _chance_of(chance), closed))


class _ItemLines:
    """Every API item on disk, found by id or by name without holding them all:
    where each one's line starts in the items file, read once per change of the
    file (half a second for 74,000 items), and the line itself read when asked."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.at: dict[int, int] = {}
        self.named: dict[str, list[int]] = {}
        self._kept: dict[int, dict[str, Any] | None] = {}
        if not path.is_file():
            return
        with path.open("rb") as handle:
            where = 0
            for line in handle:
                try:
                    row = json.loads(line)
                except ValueError:
                    row = None
                if isinstance(row, Mapping):
                    row = row.get("data", row) if isinstance(row.get("data"), Mapping) else row
                    if row.get("id") is not None and "_compass" not in row:
                        self.at[int(row["id"])] = where
                        self.named.setdefault(str(row.get("name") or ""), []).append(int(row["id"]))
                where += len(line)

    def get(self, item_id: int) -> dict[str, Any] | None:
        if item_id in self._kept:
            return self._kept[item_id]
        found = None
        where = self.at.get(int(item_id))
        if where is not None:
            try:
                with self.path.open("rb") as handle:
                    handle.seek(where)
                    row = json.loads(handle.readline())
                found = dict(row.get("data", row) if isinstance(row.get("data"), Mapping) else row)
            except (OSError, ValueError):
                found = None
        self._kept[item_id] = found
        return found


_ITEM_LINES: dict[str, tuple[Any, _ItemLines]] = {}


def _item_lines(reference_dir: Path) -> _ItemLines:
    path = Path(reference_dir) / "api-items" / "items.jsonl"
    try:
        stamp: Any = path.stat().st_mtime_ns
    except OSError:
        stamp = None
    kept = _ITEM_LINES.get(str(path))
    if kept is not None and kept[0] == stamp:
        return kept[1]
    found = _ItemLines(path)
    _ITEM_LINES.clear()
    _ITEM_LINES[str(path)] = (stamp, found)
    return found


_WIKI_BOXES: dict[str, tuple[Any, _WikiBoxes]] = {}


def _wiki_boxes(reference_dir: Path) -> _WikiBoxes:
    path = Path(reference_dir) / "wiki-requirements" / "requirements.jsonl"
    try:
        stamp: Any = path.stat().st_mtime_ns
    except OSError:
        stamp = None
    kept = _WIKI_BOXES.get(str(path))
    if kept is not None and kept[0] == stamp:
        return kept[1]
    found = _WikiBoxes(path)
    _WIKI_BOXES.clear()
    _WIKI_BOXES[str(path)] = (stamp, found)
    return found


class BoxContents:
    """What is in a box, asked of every place that lists it (block 17, 1a).

    The store's own list first (a catalogue bundle's contents, handed in by the
    caller, who holds the catalogue), then the API's item, then the wiki's
    "Contains item" facts (the box's page by its game id, else by its name),
    then gw2.app's page for the box.  The first place that lists anything
    answers; the parts are joined to API items by the wiki's own game id, else
    by the one item of exactly that name, else left as a name."""

    def __init__(self, *, reference_dir: str | Path, items_by_id: Mapping[int, Mapping[str, Any]],
                 items_by_name: Mapping[str, Sequence[Mapping[str, Any]]], gw2app: Any = None) -> None:
        self.reference_dir = Path(reference_dir)
        self.items_by_id = items_by_id
        self.items_by_name = items_by_name
        self.gw2app = gw2app
        self._wiki: _WikiBoxes | None = None
        self._lines: _ItemLines | None = None
        self._asked: dict[tuple[Any, ...], Box] = {}

    @property
    def wiki(self) -> _WikiBoxes:
        if self._wiki is None:
            self._wiki = _wiki_boxes(self.reference_dir)
        return self._wiki

    @property
    def lines(self) -> _ItemLines:
        if self._lines is None:
            self._lines = _item_lines(self.reference_dir)
        return self._lines

    @property
    def currencies(self) -> set[str]:
        """The wallet's currencies by name, lower case: a part that is one is spent."""
        if getattr(self, "_currencies", None) is None:
            names: set[str] = set()
            path = self.reference_dir / "api-currencies" / "currencies.jsonl"
            try:
                with path.open(encoding="utf-8") as handle:
                    for line in handle:
                        try:
                            row = json.loads(line)
                        except ValueError:
                            continue
                        row = row.get("data", row) if isinstance(row.get("data"), Mapping) else row
                        if row.get("name"):
                            names.add(str(row["name"]).strip().lower())
            except OSError:
                pass
            self._currencies: set[str] | None = names
        return self._currencies or set()

    def item(self, item_id: int | None) -> Mapping[str, Any] | None:
        """The API's own record of any item - a part is rarely a thing of the store."""
        if item_id is None:
            return None
        return self.items_by_id.get(int(item_id)) or self.lines.get(int(item_id))

    def of(self, item_id: int | None, names: Sequence[str] = (),
           catalogue: Sequence[tuple[str, int | None]] = ()) -> Box:
        """What is in the box with this item id (and these names): a Box."""
        key = (item_id, tuple(names), tuple(catalogue))
        kept = self._asked.get(key)
        if kept is None:
            kept = self._asked[key] = self._ask(item_id, names, catalogue)
        return kept

    def _ask(self, item_id: int | None, names: Sequence[str],
             catalogue: Sequence[tuple[str, int | None]]) -> Box:
        asked: list[str] = []
        for source in BOX_CONTENT_SOURCES:
            asked.append(source)
            if source == "the store's own list":
                parts: tuple[BoxPart, ...] = tuple(BoxPart(name=str(n), item_id=i) for n, i in catalogue)
            elif source == "the game's API":
                parts = self._from_the_api(item_id)
            elif source == "the wiki's facts":
                parts = self._from_the_wiki(item_id, names)
            else:
                parts = self._from_gw2app(item_id)
            parts = tuple(p for p in parts if item_id is None or p.item_id != int(item_id))
            if parts:
                return Box(parts=parts, listed_by=source, asked=tuple(asked))
        return Box(parts=(), listed_by="", asked=tuple(asked))

    def _from_the_api(self, item_id: int | None) -> tuple[BoxPart, ...]:
        item = self.item(item_id)
        listed = ((item or {}).get("details") or {}).get("contents") or ()
        out = []
        for one in listed if isinstance(listed, list) else ():
            found = self.item(int(one.get("id") or 0)) if isinstance(one, Mapping) else None
            if found is not None:
                out.append(BoxPart(name=str(found.get("name") or ""), item_id=int(found["id"])))
        return tuple(out)

    def _from_the_wiki(self, item_id: int | None, names: Sequence[str]) -> tuple[BoxPart, ...]:
        wiki = self.wiki
        pages = list(wiki.pages_of_id.get(int(item_id), ())) if item_id is not None else []
        pages += [str(n) for n in names if n]
        for page in dict.fromkeys(pages):
            facts = wiki.contains.get(page) or []
            current = [f for f in facts if not f[2]] or facts
            parts = []
            for name, chance, _closed in current:
                joined = self._item_of_page(name)
                parts.append(BoxPart(name=name, item_id=joined, chance=chance,
                                     currency=joined is None and name.strip().lower() in self.currencies))
            parts = [p for p in parts if item_id is None or p.item_id != int(item_id)]
            if parts:
                return tuple(parts)
        return ()

    def _item_of_page(self, page: str) -> int | None:
        """The API item a wiki page is: its own game id (the one of that name where
        it carries several), else the one item of exactly that name."""
        ids = [i for i in dict.fromkeys(self.wiki.ids_of_page.get(page, ())) if i in self.lines.at]
        if len(ids) == 1:
            return ids[0]
        plain = re.sub(r"\s*\([^)]*\)\s*$", "", page).strip()
        named = [i for i in ids if str((self.item(i) or {}).get("name") or "") in (page, plain)]
        if named:
            return min(named)
        if ids:
            return min(ids)
        for name in (page, plain):
            found = self.lines.named.get(name) or ()
            if len(found) == 1:
                return int(found[0])
        return None

    def _from_gw2app(self, item_id: int | None) -> tuple[BoxPart, ...]:
        if item_id is None or self.gw2app is None:
            return ()
        try:
            page = self.gw2app.page(int(item_id)) or {}
        except Exception:                                # noqa: BLE001 - no page is no answer
            return ()
        data = page.get("data", page) if isinstance(page, Mapping) else {}
        out = []
        for entry in (data or {}).get("usedIn") or ():
            body = entry.get("containeritem") if isinstance(entry, Mapping) else None
            if not isinstance(body, Mapping):
                continue
            holder = body.get("container") or {}
            if int(holder.get("item_id") or 0) != int(item_id):
                continue
            made = body.get("output_item") or {}
            out.append(BoxPart(name=str(made.get("name") or ""),
                               item_id=int(body.get("output_item_id") or 0) or None,
                               chance=_chance_of(body.get("chance_kind"))))
        return tuple(out)


#: What a row's "kind" column reads for each way this lookup can find.
CRAFT, FORGE, COMBINE, BUY, OPEN, EARN, VISIT, SALVAGE, GET = (
    "craft", "forge", "combine", "buy", "open", "earn", "visit", "salvage", "get")


@dataclass(frozen=True)
class Ingredient:
    """One thing a way asks for: an item of his, or a currency of his wallet."""

    item_id: int
    quantity: int
    name: str = ""
    #: Set instead of ``item_id`` when the game asks for a wallet currency.
    currency_id: int = 0

    @property
    def is_currency(self) -> bool:
        return bool(self.currency_id)

    def to_dict(self) -> dict[str, Any]:
        return {"item_id": self.item_id, "quantity": self.quantity, "name": self.name,
                "currency_id": self.currency_id}


@dataclass(frozen=True)
class Way:
    """One way of getting a thing, from whichever source knows it."""

    kind: str
    #: What the row says in "how, where, who", in plain words.
    words: str
    #: Which source knew.  For the report and the tests; never shown to him
    #: (list item 30: no source talk).
    source: str
    ingredients: tuple[Ingredient, ...] = ()
    place: str = ""
    waypoint: str = ""
    #: The thing this way makes or gives, where it is an item of its own.
    item_id: int | None = None
    #: A chance rather than a certainty says so on the line.
    chance: str = ""
    #: How many one turn of this way gives, where the source says.
    gives: int = 1
    #: For a way that opens something: that thing's item id, where the source
    #: says - so a thing is never its own source (block 14, section 4b-iii).
    source_id: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {"kind": self.kind, "words": self.words, "source": self.source,
                "ingredients": [i.to_dict() for i in self.ingredients], "place": self.place,
                "waypoint": self.waypoint, "item_id": self.item_id, "chance": self.chance,
                "gives": self.gives}


@dataclass(frozen=True)
class PartThatOpens:
    """A collection's part that is sold behind a requirement of its own (block 14, 4a)."""

    name: str
    item_id: int
    #: What the row carries: "its part Astralaria Vol. 4: purchasable after ... (Hobbs, Lion's Arch)".
    words: str
    #: What goes behind the row's "i": the part's own page, whole.
    whole: str


def _names_the_collection(requirement: str, collection: str) -> bool:
    """Whether an offer's requirement is the collection itself ("Astralaria IV: The Cosmos")."""
    return _key(requirement) == _key(collection)


def _plural_name(name: str, many: int) -> str:
    """"4 Mist Core Fragments" - only where a count makes it plural."""
    said = str(name or "")
    if many <= 1 or not said or said.endswith(("s", "x", "z")):
        return said
    return said + "s"


def _and_then(parts: Iterable[str]) -> str:
    said = [p for p in parts if p]
    if len(said) <= 1:
        return said[0] if said else ""
    return " + ".join(said)


class Everywhere:
    """The one lookup.  Built once per read and handed to every screen.

    Every source is read lazily and kept: a plan asks about hundreds of things
    and the item pages, the map data and the wiki facts are each read once.
    """

    def __init__(self, *, reference_dir: str | Path, state_dir: str | Path | None = None,
                 graph: Any = None, data: Any = None, gw2app: Any = None, curated: Any = None,
                 recipes: Any = None, account: Any = None,
                 achievements: Mapping[int, Mapping[str, Any]] | None = None) -> None:
        self.reference_dir = Path(reference_dir)
        self.state_dir = Path(state_dir) if state_dir else None
        self.graph = graph
        #: The wiki's facts (compass.projects.requirements.RequirementData).
        self._data = data
        self._gw2app = gw2app
        self._curated = curated
        self._recipes = recipes
        self.account = account
        self._achievements = achievements
        self._places: dict[str, tuple[str, Any]] | None = None
        #: The four one-time wiki loads of block 11, section 4, read when first
        #: asked for and not before: most screens never ask.
        self._unlocks: dict[str, Any] | None = None
        self._ranks: dict[int, Any] | None = None
        self._counted: dict[int, Any] | None = None
        self._metas: dict[str, Any] | None = None
        self._rewarded_by: dict[int, list[tuple[int, str]]] | None = None
        self._api_recipes: dict[int, list[Any]] | None = None
        self._currencies: dict[int, Mapping[str, Any]] | None = None
        self._schedule: Mapping[str, Mapping[str, Any]] | None = None
        self._map_names: Mapping[int, str] | None = None
        self._asked: dict[tuple[int, str], tuple[Way, ...]] = {}
        self._parts_of: dict[str, list[str]] | None = None
        self._acquisition: dict[str, str] | None = None

    # -- the sources, each read once -----------------------------------------

    @property
    def gw2app(self) -> Any:
        if self._gw2app is None:
            from .graph.gw2app_data import Gw2AppData

            bundled = not (self.reference_dir / "gw2app" / "items").is_dir()
            self._gw2app = Gw2AppData(self.reference_dir, bundled=bundled)
        return self._gw2app

    @property
    def curated(self) -> Any:
        if self._curated is None and self.graph is not None:
            self._curated = getattr(self.graph, "curated", None)
        return self._curated

    @property
    def data(self) -> Any:
        return self._data

    def item(self, item_id: int) -> Any:
        """The API's own record of an item, or None."""
        reference = getattr(self.graph, "reference", None)
        items = getattr(reference, "items", None) if reference is not None else None
        return items.get(int(item_id)) if items else None

    def _named(self, name: str) -> Any:
        """The one item of this exact name, or None - never a guess between two.

        "Dragon's Stand: Commander's Choice Chest" is two items (a Container and
        the Gizmo that comes out of it), and a name two items share names neither.
        This asked the reference for a ``by_name`` it does not have, so it always
        answered None; it reads the reference's own name index now.
        """
        reference = getattr(self.graph, "reference", None)
        if reference is None or not name:
            return None
        ids = (getattr(reference, "_by_name", None) or {}).get(str(name).strip().lower(), [])
        return self.item(ids[0]) if len(ids) == 1 else None

    def item_named(self, name: str) -> Any:
        """The one item of this exact name, or None (see ``_named``)."""
        return self._named(name)

    # -- the map data --------------------------------------------------------

    def place(self, name: str) -> tuple[str, Any] | None:
        """``(map name, Place)`` where this name is somewhere on ArenaNet's map.

        Ninety-three rows of his Obsidian Light Pants plan read "nothing on
        record says where this comes from"; every one of them is the name of a
        waypoint or a point of interest, on the right map, with coordinates.
        """
        if self._places is None:
            self._places = {}
            try:
                from .maps.places import maps_on_disk

                for found in maps_on_disk(str(self.reference_dir)).values():
                    for one in found.places:
                        key = _key(one.name)
                        if key and key not in self._places:
                            self._places[key] = (found.name, one)
            except Exception:                            # noqa: BLE001 - no map data is an answer
                self._places = {}
        return self._places.get(_key(name))

    # -- the achievements ----------------------------------------------------

    def rewarded_by(self, item_id: int) -> list[tuple[int, str]]:
        """The achievements whose own reward is this item: ``(id, name)``."""
        if self._rewarded_by is None:
            self._rewarded_by = {}
            for record in (self._achievements or {}).values():
                name = str(record.get("name") or "")
                for reward in record.get("rewards") or ():
                    if str(reward.get("type")) == "Item" and reward.get("id"):
                        self._rewarded_by.setdefault(int(reward["id"]), []).append(
                            (int(record.get("id") or 0), name))
        return self._rewarded_by.get(int(item_id), [])

    def achievement(self, achievement_id: int) -> Mapping[str, Any] | None:
        """ArenaNet's own record of one achievement, or None."""
        return (self._achievements or {}).get(int(achievement_id))

    # -- what comes out of what ----------------------------------------------

    def contained_in(self, item_id: int) -> list[tuple[int, str]]:
        """The containers this comes out of, guaranteed: ``(item id, name)``.

        gw2.app's page for the thing says so, on the item's own side; the wiki
        says the same in prose ("Contained in: Chest of the Obscure
        (guaranteed)").  A chance of it is not a way of getting it and is not
        listed here.
        """
        try:
            page = self.gw2app.page(int(item_id))
        except Exception:                                # noqa: BLE001 - no page is an answer
            return []
        found: list[tuple[int, str]] = []
        for entry in ((page or {}).get("data") or {}).get("acquisitionMethods") or ():
            if not isinstance(entry, Mapping):
                continue
            body = entry.get("containeritem")
            if not isinstance(body, Mapping):
                continue
            if str(body.get("chance_kind") or "").lower() != "guaranteed":
                continue
            holder = body.get("container") or {}
            where = holder.get("item_id") or holder.get("id")
            name = str(holder.get("name") or "")
            if where and name:
                found.append((int(where), name))
        return found

    # -- what a collection hands him -----------------------------------------

    def collection_pays(self, record: Mapping[str, Any], item_id: int) -> str:
        """What finishing this collection hands him that holds the thing, or "".

        Three answers, in order: the collection's own reward IS the thing; the
        reward is a container the thing comes out of, guaranteed; the reward has
        the NAME of such a container.  The third is not pedantry - ArenaNet gives
        each lantern map its own Chest of the Obscure (100159, 100962, 101477)
        and gw2.app records the contents of one of the three, under the name they
        share.
        """
        holds = self.contained_in(int(item_id))
        by_id = {found: name for found, name in holds}
        by_name = {_key(name): name for _found, name in holds}
        for reward in record.get("rewards") or ():
            if str(reward.get("type")) != "Item" or not reward.get("id"):
                continue
            paid = int(reward["id"])
            if paid == int(item_id):
                item = self.item(paid)
                return str(getattr(item, "name", "") or "")
            if paid in by_id:
                return by_id[paid]
            item = self.item(paid)
            name = str(getattr(item, "name", "") or "")
            if name and _key(name) in by_name:
                return by_name[_key(name)]
        return ""

    def parts_are_places(self, record: Mapping[str, Any]) -> tuple[str, int] | None:
        """``(the map, how many parts)`` when every part is a place on the map.

        Ninety-three rows of his plan were the parts of two such collections, and
        every one of them was a waypoint or a point of interest on ArenaNet's own
        map data.  A collection like that is one thing done over and over, so it
        is one row with a count; a collection whose parts are different things to
        get still opens into rows of its own.

        The map is the one most of the parts stand on: five of Illuminating
        Amnytas's fifty-five are inside The World Spire, one of Illuminating
        Skywatch Archipelago's fifty-seven shares its name with a place in Lion's
        Arch, and neither makes the collection something other than that map's.
        """
        bits = record.get("bits") or ()
        if not bits:
            return None
        maps: dict[str, int] = {}
        for bit in bits:
            name = str((bit or {}).get("text") or "").strip() if isinstance(bit, Mapping) else ""
            found = self.place(name) if name else None
            if found is None:
                return None
            maps[found[0]] = maps.get(found[0], 0) + 1
        where = max(maps, key=lambda one: (maps[one], one))
        return where, len(bits)

    # -- the four one-time wiki loads (block 11, section 4) ------------------

    def what_unlocks(self, name: str) -> str:
        """What the game wants before it gives him this collection, or "".

        The wiki's own sentence, loaded once per game build: "To unlock this
        collection, you need to loot a victory chest from any of the available
        Raid encounters."  Where nobody has written one down the answer is ""
        and the row says so - never a guess.
        """
        if self._unlocks is None:
            from .sources.wiki_unlocks import load as load_unlocks

            try:
                self._unlocks = load_unlocks(self.reference_dir)
            except Exception:                            # noqa: BLE001 - no load is an answer
                self._unlocks = {}
        found = self._unlocks.get(str(name or ""))
        return found.says if found is not None else ""

    def parts_that_open(self, record: Mapping[str, Any]) -> list["PartThatOpens"]:
        """Where no source has a sentence for what unlocks a collection, its own
        parts are asked (block 14, section 4a; list item 57).

        Astralaria IV: The Cosmos and Nevermore IV: The Raven Spirit have no
        sentence anywhere, and 123 rows of the sweep said "nothing on record says
        what unlocks it" - while the disk says it: "Astralaria Vol. 4" is one of
        the collection's own parts, and its own page reads "Purchasable after
        crafting The Mechanism and training the Scholar of Secrets mastery".

        Nearly every part of those two has a page and a seller of its own - 45
        of Astralaria's 54 - and most of them are what the collection asks him to
        go and get once it is open.  The part that says what opens it is the one
        sold behind a requirement of its own that is not the collection itself:
        the add-on database's offer ("requires Scholar of Secrets") or the wiki's
        ("Has requirement" on the seller's offer).  No source says in so many
        words that buying it unlocks the collection, so nothing here says that
        either: the row names the part and what its own page says.
        """
        collection = str(record.get("name") or "")
        if not collection:
            return []
        ids: list[int] = []
        for bit in record.get("bits") or ():
            if isinstance(bit, Mapping) and str(bit.get("type") or "") == "Item" and bit.get("id"):
                ids.append(int(bit["id"]))
        for name in self._parts_named_by_the_wiki(collection):
            item = self._named(name)
            found = getattr(item, "id", None)
            if found is not None and int(found) not in ids:
                ids.append(int(found))
        opens: list[PartThatOpens] = []
        for item_id in ids:
            part = self._part_that_opens(collection, item_id)
            if part is not None:
                opens.append(part)
        return opens

    def _parts_named_by_the_wiki(self, collection: str) -> list[str]:
        """The pages the wiki's facts file under "Is part of collection" for it."""
        if self._parts_of is None:
            self._parts_of = {}
            data = self.data
            for page, facts in (getattr(data, "by_page", None) or {}).items():
                for fact in facts:
                    if fact.property == "Is part of collection" and fact.value:
                        self._parts_of.setdefault(str(fact.value), []).append(str(page))
        return list(self._parts_of.get(collection, ()))

    def _part_that_opens(self, collection: str, item_id: int) -> "PartThatOpens | None":
        item = self.item(item_id)
        name = str(getattr(item, "name", "") or "")
        if not name:
            return None
        asks: list[str] = []
        seller, zone = "", ""
        addon = self.curated
        if addon is not None:
            try:
                offers = addon.vendor_offers(item_id)
            except Exception:                            # noqa: BLE001 - a database that will not answer
                offers = []
            for offer in offers:
                wants = str(getattr(offer, "requirement", "") or "").strip()
                if wants and not _names_the_collection(wants, collection):
                    asks.append(wants)
                    seller = seller or str(offer.vendor_name or "")
                    zone = zone or self._zone_of(offer)
        data = self.data
        if data is not None:
            try:
                sold = [f for f in data.for_page(name, group="acquisition") if f.property == "Sells item"]
            except Exception:                            # noqa: BLE001
                sold = []
            for fact in sold:
                wanted = [str(f.value) for f in data.by_page.get(fact.source_page, ())
                          if f.property == "Has requirement" and f.value]
                if wanted and not any(_names_the_collection(w, collection) for w in wanted):
                    asks.extend(w for w in wanted if w not in asks)
                    seller = seller or str(((fact.extra or {}).get("Has vendor") or [""])[0])
        if not asks:
            return None
        text = self.acquisition_text(name)
        where = ", ".join(p for p in (seller, zone) if p)
        if text:
            first = text.split(";")[0].strip(" .")
            said = first[:1].lower() + first[1:]
        else:
            said = (f"sold by {seller}, " if seller else "") + "requires " + " and ".join(asks)
            where = zone
        words = f"its part {name}: {said}" + (f" ({where})" if where else "")
        return PartThatOpens(name=name, item_id=item_id, words=words,
                             whole=f"{name}: {text}" if text else words)

    def _zone_of(self, offer: Any) -> str:
        """The map a seller stands on, from ArenaNet's map data (Trader's Forum is in Lion's Arch)."""
        places = getattr(self.graph, "places", None)
        if places is None:
            return ""
        try:
            found = places.resolve_map(tuple(offer.locations or ()), getattr(offer, "x", None),
                                       getattr(offer, "y", None))
        except Exception:                                # noqa: BLE001 - no map data is an answer
            return ""
        return str(getattr(found, "name", "") or "")

    def acquisition_text(self, name: str) -> str:
        """The wiki's own acquisition sentence for a page, or ""."""
        if self._acquisition is None:
            from .sources.wiki_acquisition import load_acquisition_text

            try:
                self._acquisition = load_acquisition_text(self.reference_dir)
            except Exception:                            # noqa: BLE001 - no load is an answer
                self._acquisition = {}
        return str(self._acquisition.get(str(name or ""), "") or "")

    def rank_for(self, item_id: int | None) -> Any:
        """The rank rule an offer names, or None.

        The addon's offers say "requires <the previous wings>" and nothing
        about a rank; the item's own wiki page says "Only available if you are
        at least WvW rank 200".
        """
        if item_id is None:
            return None
        if self._ranks is None:
            from .sources.wiki_ranks import load as load_ranks

            try:
                self._ranks = load_ranks(self.reference_dir)
            except Exception:                            # noqa: BLE001
                self._ranks = {}
        return self._ranks.get(int(item_id))

    def counted_by(self, achievement_id: int | None) -> tuple[tuple[int, str], ...]:
        """The achievements an "all of them" achievement is counting."""
        if achievement_id is None:
            return ()
        if self._counted is None:
            from .sources.wiki_achievement_parts import load as load_parts

            try:
                self._counted = load_parts(self.reference_dir)
            except Exception:                            # noqa: BLE001
                self._counted = {}
        found = self._counted.get(int(achievement_id))
        return found.parts if found is not None else ()

    def chest_named(self, name: str) -> str:
        """ArenaNet's own slug for a daily map chest, by the chest's name."""
        from .gamelists import MAP_CHESTS

        wanted = _key(name)
        for slug, said in MAP_CHESTS.items():
            if _key(said) == wanted:
                return slug
        return ""

    def meta_window(self, meta: str, now: Any, map_name: str = "") -> Any:
        """When that meta next runs: the event schedule with Compass's own additions, by the meta's name or - where
        the wiki's name and the schedule's differ - by its map (block 12, section 6d).  The gw2.app timers feed was
        asked first until block 40 (section 5): the box timed a plan's meta from the feed and a pin from the
        schedule; one reader now.

        "Night and the Enemy" is in the schedule under that very name; the wiki's "Dragon's Stand (meta event)" is
        the schedule's "Advancing on the Blighting Towers", on Dragon's Stand.
        """
        from .metatimes import Window
        from .schedule import for_meta as in_the_schedule
        from .sources.estreya import minutes_of, next_window

        paired = in_the_schedule(self.schedule(), meta, map_name=map_name,
                                 names_by_id=self.map_names() if map_name else None)
        if paired is None:
            return None
        name, event = paired
        window = next_window(event, now)
        if window is None:
            return None
        return Window(meta=name, map=str(event.get("location") or map_name or ""), starts=window[0],
                      minutes=int((window[1] - window[0]).total_seconds() // 60),
                      every_minutes=minutes_of(event.get("repeat")),
                      waypoint=str(event.get("waypoint") or ""))

    def schedule(self) -> Mapping[str, Mapping[str, Any]]:
        """The event schedule (reference/estreya), read once."""
        if self._schedule is None:
            from .sources.estreya import load_events

            try:
                self._schedule = load_events(self.reference_dir)
            except Exception:                            # noqa: BLE001 - no schedule is an answer
                self._schedule = {}
        return self._schedule

    def map_names(self) -> Mapping[int, str]:
        """Every map's name, by its id, read once."""
        if self._map_names is None:
            try:
                from .maps.places import map_names

                self._map_names = map_names(str(self.reference_dir))
            except Exception:                            # noqa: BLE001
                self._map_names = {}
        return self._map_names

    def meta_of(self, chest_slug: str) -> Any:
        """The meta that pays a map's daily chest, and how it starts."""
        if self._metas is None:
            from .sources.wiki_metas import load as load_metas

            try:
                self._metas = load_metas(self.reference_dir)
            except Exception:                            # noqa: BLE001
                self._metas = {}
        return self._metas.get(str(chest_slug or ""))

    # -- ArenaNet's recipes --------------------------------------------------

    def api_recipes(self, item_id: int) -> list[Any]:
        reference = getattr(self.graph, "reference", None)
        by_output = getattr(reference, "recipes_by_output", None) if reference is not None else None
        if by_output is not None:
            return list(by_output.get(int(item_id)) or ())
        if self._api_recipes is None:
            from .forgewatch import api_recipes_by_output

            self._api_recipes = {k: list(v) for k, v in
                                 api_recipes_by_output(self.reference_dir).items()}
        return list(self._api_recipes.get(int(item_id)) or ())

    # -- the wallet ----------------------------------------------------------

    def currency(self, currency_id: int) -> Mapping[str, Any] | None:
        """The game's own record of a currency: its name, icon and description."""
        if self._currencies is None:
            self._currencies = {}
            path = self.reference_dir / "api-currencies" / "currencies.jsonl"
            if path.is_file():
                try:
                    for line in path.read_text(encoding="utf-8").splitlines():
                        row = json.loads(line)
                        row = row.get("data", row)
                        if row.get("id") is not None:
                            self._currencies[int(row["id"])] = row
                except (OSError, ValueError):
                    self._currencies = {}
        return self._currencies.get(int(currency_id))

    def currency_named(self, name: str) -> Mapping[str, Any] | None:
        self.currency(0)                                 # loads them
        for row in (self._currencies or {}).values():
            if _key(str(row.get("name") or "")) == _key(name):
                return row
        return None

    # ------------------------------------------------------------- the ask --

    def knows(self, *, item_id: int | None = None, name: str = "") -> bool:
        """Whether ANY source on disk can say how this thing is got."""
        return bool(self.ways(item_id=item_id, name=name))

    def ways(self, *, item_id: int | None = None, name: str = "") -> tuple[Way, ...]:
        """Every way on record of getting this, from every source, in one list.

        The order is the order a row would rather say: what makes it, then who
        sells it, then what it comes out of, then what is earned, then where it
        is.  Nothing here ranks them by price - that is the cost model's work -
        and nothing here invents anything: a way is in this list because a file
        on his disk says so.
        """
        key = (int(item_id or 0), _key(name))
        if key in self._asked:
            return self._asked[key]
        found: list[Way] = []
        if item_id:
            found += self._recipes_for(int(item_id))
            found += self._page_ways(int(item_id))
            found += self._vendor_ways(int(item_id))
            found += self._achievement_ways(int(item_id))
        if name:
            found += self._wiki_ways(name, int(item_id) if item_id else None)
            found += self._place_ways(name)
            found += self._currency_ways(name)
        # A way whose source is the thing itself is no way (block 14, section
        # 4b-iii; list item 60).  By the item's id, as the cost model leaves a
        # thing out of its own sources - never by its name: "Dragon's Stand:
        # Commander's Choice Chest" is two items, the Gizmo 104906 that comes out
        # of the Container 104894 of the same name, and that way is true.
        if item_id:
            found = [way for way in found if not (way.kind == OPEN and way.source_id == int(item_id))]
        said = tuple(_without_doubles(found))
        self._asked[key] = said
        return said

    def every_way(self, *, item_id: int | None = None, name: str = "") -> tuple[Way, ...]:
        """``ways`` - the wiki's item-keyed facts, gw2.app's item pages, the recipes, the vendors, the achievements, the
        places, the currencies - and what Get more reads besides (``Graph.cost``): the trading post where the item is
        sold there, the drop research's containers (its "open" ways) and the salvage research's sources (its "salvage"
        ways), a thing never its own source.  Whether anything but a parking spot gives an item asks this (block 57,
        section 4; his 425)."""
        found = list(self.ways(item_id=item_id, name=name))
        graph = self.graph
        if not item_id or graph is None:
            return tuple(found)
        item_id = int(item_id)
        item = graph.reference.items.get(item_id)
        try:
            if item is not None and graph.tradable(item)[0]:
                found.append(Way(kind=BUY, words="the trading post", source="the trading post", item_id=item_id))
        except Exception:                                # noqa: BLE001 - a market that cannot judge sells nothing here
            pass
        drops = getattr(graph, "drops", None)
        for dist, _expected in (drops.containers_for(item_id) if drops is not None else ()):
            if dist.container_id == item_id:
                continue
            opened = graph.reference.items.get(dist.container_id)
            said = str(getattr(opened, "name", "") or dist.container_id)
            found.append(Way(kind=OPEN, words=f"open {said}", source="the drop research", place=said,
                             item_id=item_id, source_id=dist.container_id))
        salvage = getattr(graph, "salvage", None)
        for source_id, _dist, _expected in (salvage.sources_for(item_id) if salvage is not None else ()):
            if source_id == item_id:
                continue
            salvaged = graph.reference.items.get(source_id)
            said = str(getattr(salvaged, "name", "") or source_id)
            found.append(Way(kind=SALVAGE, words=f"salvage {said}", source="the salvage research", place=said,
                             item_id=item_id, source_id=source_id))
        return tuple(found)

    # -- one source at a time ------------------------------------------------

    def named(self, ingredients: "tuple[Ingredient, ...]") -> "tuple[Ingredient, ...]":
        """The same ingredients, with the item data's own names on them.

        ArenaNet's recipes carry ids and no names, and a row that reads "1 of
        item 46746" names nothing (block 11, section 7).
        """
        out: list[Ingredient] = []
        for one in ingredients:
            if one.name or not one.item_id:
                out.append(one)
                continue
            item = self.item(int(one.item_id))
            said = str(getattr(item, "name", "") or "")
            out.append(Ingredient(item_id=one.item_id, quantity=one.quantity, name=said,
                                  currency_id=one.currency_id) if said else one)
        return tuple(out)

    def _recipes_for(self, item_id: int) -> list[Way]:
        """What makes it: his own recipes, ArenaNet's, and the addon's."""
        found: list[Way] = []
        book = self._recipes
        if book is not None:
            for recipe in book.for_output(item_id):
                inputs = self.named(_ingredients_of(recipe))
                found.append(Way(kind=FORGE if _is_forge(recipe) else CRAFT,
                                 words=_words_for(inputs), source="your own recipes",
                                 ingredients=inputs, item_id=item_id,
                                 gives=int(getattr(recipe, "output_count", 1) or 1)))
        for recipe in self.api_recipes(item_id):
            inputs = self.named(_ingredients_of(recipe))
            found.append(Way(kind=CRAFT, words=_words_for(inputs), source="api-recipes",
                             ingredients=inputs, item_id=item_id,
                             gives=int(getattr(recipe, "output_count", 1) or 1)))
        addon = self.curated
        if addon is not None:
            try:
                for recipe in addon.forge_recipes(item_id):
                    if recipe.random:
                        continue
                    found.append(Way(kind=FORGE, words=_recipe_words(recipe),
                                     source="the addon's forge recipes",
                                     ingredients=_ingredients_of(recipe), item_id=item_id,
                                     gives=int(recipe.output_count or 1)))
                for recipe in addon.other_recipes(item_id):
                    found.append(Way(kind=CRAFT, words=_recipe_words(recipe),
                                     source="the addon's recipes",
                                     ingredients=_ingredients_of(recipe), item_id=item_id,
                                     gives=int(recipe.output_count or 1)))
            except Exception:                            # noqa: BLE001 - a database that will not answer
                pass
        return found

    def _page_ways(self, item_id: int) -> list[Way]:
        """gw2.app's page for it, every kind of entry.

        ``customrecipe`` is the one nothing read before block 11: 168 entries
        over 153 pages, of four kinds - Interaction, Salvage, DoubleClick and
        Charge - and a Perfect Mist Core is one of them.
        """
        try:
            page = self.gw2app.page(item_id)
        except Exception:                                # noqa: BLE001 - no page is an answer
            return []
        if not page:
            return []
        found: list[Way] = []
        for entry in (page.get("data") or {}).get("acquisitionMethods") or ():
            if not isinstance(entry, Mapping):
                continue
            for kind, body in entry.items():
                if not isinstance(body, Mapping):
                    continue
                way = self._way_of(kind, body, item_id)
                if way is not None:
                    found.append(way)
        return found

    def _way_of(self, kind: str, body: Mapping[str, Any], item_id: int) -> Way | None:
        """One entry of a gw2.app page, in the words a row would say."""
        if kind == "customrecipe":
            return self._custom_recipe(body, item_id)
        if kind == "vendoritem":
            vendor = body.get("vendor") or {}
            who = str(vendor.get("name") or "").strip()
            where = ", ".join(str(l) for l in (vendor.get("locations") or ()))
            if not who:
                return None
            return Way(kind=BUY, words=", ".join(p for p in (who, where) if p),
                       source="gw2.app's page", place=where, item_id=item_id,
                       waypoint=str(((vendor.get("waypoint") or {}) or {}).get("chat_link") or ""),
                       ingredients=_page_ingredients(body))
        if kind == "containeritem":
            container = (body.get("container") or body.get("input_item")
                         or (body.get("ingredient_items") or [{}])[0] or {})
            said = str(container.get("name") or "").strip()
            if not said:
                return None
            chance = str(body.get("chance_kind") or "")
            opened = container.get("item_id") or body.get("container_item_id")
            own = str(getattr(self.item(item_id), "name", "") or "")
            words = self.source_words("open", said, row_name=own, item_id=item_id,
                                      source_id=int(opened) if str(opened or "").isdigit() else None)
            return Way(kind=OPEN, words=words, source="gw2.app's page",
                       # The container's own name, where a reader wants the
                       # thing rather than the sentence (block 11, section 6).
                       place=said,
                       item_id=item_id, chance="" if chance in ("", "Guaranteed") else chance.lower(),
                       gives=max(1, int(body.get("output_item_count") or 1)),
                       source_id=int(opened) if str(opened or "").isdigit() else None)
        if kind in ("recipe", "mysticforgerecipe"):
            inputs = _page_ingredients(body)
            if not inputs:
                return None
            made = COMBINE if kind == "recipe" and not body.get("disciplines") else (
                FORGE if kind == "mysticforgerecipe" else CRAFT)
            where = "Mystic Forge: " if kind == "mysticforgerecipe" else ""
            return Way(kind=made, words=where + _words_for(inputs), source="gw2.app's page",
                       ingredients=inputs, item_id=item_id,
                       gives=max(1, int(body.get("output_item_count") or 1)))
        if kind == "achievement":
            said = str((body.get("achievement") or {}).get("name") or body.get("name") or "")
            return Way(kind=EARN, words=f"a reward of {said}" if said else "",
                       source="gw2.app's page", item_id=item_id) if said else None
        if kind == "dailypsna":
            return Way(kind=BUY, words="a Pact Supply Network Agent, one a day",
                       source="gw2.app's page", item_id=item_id)
        if kind == "wvlisting":
            return Way(kind=BUY, words="the Wizard's Vault", source="gw2.app's page",
                       item_id=item_id)
        return None

    #: What each kind of hand-made recipe is called on a row, in his words.
    CUSTOM_WORDS = {"DoubleClick": ("combine", "double-click {inputs}"),
                    "Interaction": ("visit", "{inputs}"),
                    "Salvage": ("salvage", "salvage {inputs}"),
                    "Charge": ("combine", "charge it with {inputs}")}

    def _custom_recipe(self, body: Mapping[str, Any], item_id: int) -> Way | None:
        """A way the game has and no recipe table holds (block 11, section 1).

        The Perfect Mist Core is the case that found it: its page says
        ``{"customrecipe": {"kind": "DoubleClick", "ingredients": [4 Mist Core
        Fragments]}}`` and Compass read none of it, so the row said "no known
        way to obtain this".
        """
        inputs = _page_ingredients(body)
        said = str(body.get("kind") or "")
        kind, shape = self.CUSTOM_WORDS.get(said, (COMBINE, "{inputs}"))
        names = _and_then(f"{i.quantity:,} {_plural_name(i.name, i.quantity)}" if i.name
                          else f"{i.quantity:,} of item {i.item_id}" for i in inputs)
        if not names and not str(body.get("custom_id") or ""):
            return None
        words = shape.format(inputs=names or str(body.get("custom_id") or "").replace("-", " "))
        chance = str(body.get("chance_kind") or "")
        return Way(kind=kind, words=words, source="gw2.app's page (a hand-made recipe)",
                   ingredients=inputs, item_id=item_id,
                   chance="" if chance in ("", "Guaranteed") else chance.lower(),
                   gives=max(1, int(body.get("output_item_count") or 1)))

    def _vendor_ways(self, item_id: int) -> list[Way]:
        """The addon database's live offers: who sells it and what they ask."""
        addon = self.curated
        if addon is None:
            return []
        try:
            offers = addon.vendor_offers(item_id)
        except Exception:                                # noqa: BLE001
            return []
        found = []
        for offer in offers:
            where = ", ".join(offer.locations)
            found.append(Way(kind=BUY, words=", ".join(p for p in (offer.vendor_name, where) if p),
                             source="the addon's vendors", place=where, item_id=item_id,
                             ingredients=tuple(
                                 Ingredient(item_id=c.id if c.kind == "item" else 0,
                                            quantity=c.amount, currency_id=c.id if c.kind == "currency" else 0)
                                 for c in offer.costs)))
        return found

    def _achievement_ways(self, item_id: int) -> list[Way]:
        return [Way(kind=EARN, words=f"a reward of {name}", source="api-achievements",
                    item_id=item_id)
                for _id, name in self.rewarded_by(item_id) if name]

    #: The wiki's acquisition properties, and what a row calls each.
    WIKI_ROADS = {"Sells item": (BUY, "Has vendor", "sold by"),
                  "Contains item": (OPEN, "Contained in", "it comes out of"),
                  "Drops item": (EARN, "Dropped by", "dropped by"),
                  "Gathered item": (EARN, "Gathered from", "gather it from"),
                  "Rewards item": (EARN, "Rewarded by", "rewarded by")}

    def _wiki_ways(self, name: str, item_id: int | None = None) -> list[Way]:
        if self.data is None or not name:
            return []
        found = []
        try:
            facts = self.data.for_page(name, group="acquisition")
        except Exception:                                # noqa: BLE001
            return []
        for fact in facts:
            road = self.WIKI_ROADS.get(fact.property)
            if road is None:
                continue
            kind, field_name, verb = road
            where = ((fact.extra or {}).get(field_name) or [""])[0]
            if not where:
                continue
            found.append(Way(kind=kind, words=self.source_words(verb, where, row_name=name, item_id=item_id),
                             source="the wiki's facts",
                             place=where, source_id=self.game_id(where) if kind == OPEN else None))
        return found

    def game_id(self, page: str) -> int | None:
        """The item id the wiki's own "Has game id" gives a page, or None."""
        data = self.data
        for fact in (getattr(data, "by_page", None) or {}).get(str(page or ""), ()):
            if fact.property == "Has game id" and str(fact.value or "").isdigit():
                return int(fact.value)
        return None

    def comes_out_of_itself(self, source_page: str, item_id: int | None) -> bool:
        """Whether a road "it comes out of <page>" opens the very item it gives -
        by the page's game id, never by its name (block 14, section 4b-iii)."""
        if not item_id:
            return False
        return self.game_id(source_page) == int(item_id)

    #: What a source that shares the row's own name is called, by the verb the
    #: way says it with (block 15, section 1d; list item 91).
    SAME_NAMED = {"it comes out of": "container", "open": "container", "sold by": "vendor",
                  "dropped by": "thing", "gather it from": "place", "rewarded by": "reward"}
    #: ...and the sentence: "it comes out of the container of the same name (a
    #: different item, 104894)" - and, where the source is not an item at all
    #: (a place, a vendor, a creature, a reward), "gather it from the place of
    #: the same name (not the item itself)".
    OF_THE_SAME_NAME = "{verb} the {what} of the same name ({tail})"
    ANOTHER_ITEM = "a different item{which}"
    NOT_THE_ITEM = "not the item itself{which}"

    def source_words(self, verb: str, page: str, *, row_name: str = "", item_id: int | None = None,
                     source_id: int | None = None) -> str:
        """"it comes out of <page>" - or, where the page shares the row's own
        name, which is which.

        "Dragon's Stand: Commander's Choice Chest ... it comes out of Dragon's
        Stand: Commander's Choice Chest (container)" was true - the Gizmo 104906
        comes out of the Container 104894, two items with one name - and read as
        nonsense (block 15, section 1d).  A way whose source IS the row's item
        was left out before this is asked (block 14, 4b-iii), so a same-named
        source here is always another item; its id is said when the wiki's page
        or the gw2.app entry carries one.
        """
        page = str(page or "")
        if not row_name or _key(_plain_page(page)) != _key(row_name):
            return f"{verb} {page}"
        other = source_id if source_id is not None else self.game_id(page)
        which = f", {int(other)}" if other and int(other) != int(item_id or 0) else ""
        what = self.SAME_NAMED.get(verb, "thing")
        tail = (self.ANOTHER_ITEM if what == "container" else self.NOT_THE_ITEM).format(which=which)
        return self.OF_THE_SAME_NAME.format(verb=verb, what=what, tail=tail)

    def _place_ways(self, name: str) -> list[Way]:
        """A name that is somewhere on the map is somewhere he can go."""
        found = self.place(name)
        if found is None:
            return []
        map_name, one = found
        what = str(one.kind or "place").replace("_", " ")
        return [Way(kind=VISIT, words=f"the {what} {one.name} in {map_name}",
                    source="api-continents", place=map_name,
                    waypoint=str(getattr(one, "chat_link", "") or ""))]

    def _currency_ways(self, name: str) -> list[Way]:
        """A wallet currency, described the way the game describes it.

        List item 36: "PvP League Ticket - one of 3 containers: it comes out of
        Envelope of 5 League Tickets" is not how a player gets tickets.  The
        game's own description is: "Earned when crossing division thresholds
        during PvP league seasons."
        """
        row = self.currency_named(name)
        if row is None:
            return []
        said = str(row.get("description") or "").strip()
        if not said:
            return []
        return [Way(kind=EARN, words=said[0].lower() + said[1:] if said[:1].isupper() and
                    not said.startswith("Earned") else said, source="api-currencies")]


def _key(name: str) -> str:
    return re.sub(r"\s+", " ", str(name or "")).strip().lower()


def _plain_page(page: str) -> str:
    """A wiki page's name without the " (container)" the wiki tells two pages
    of one name apart by."""
    return re.sub(r"\s*\([^()]*\)\s*$", "", str(page or ""))


def _is_forge(recipe: Any) -> bool:
    return "forge" in str(getattr(recipe, "where", "") or "").lower()


def _ingredients_of(recipe: Any) -> tuple[Ingredient, ...]:
    """One recipe's ingredients, whichever kind of recipe it is.

    His own recorded recipes call them ``inputs``; the addon's call them
    ``ingredients``; ArenaNet's carry a kind so a currency is not read as an
    item.  One reader, because a row shows them all the same way.
    """
    found: list[Ingredient] = []
    for raw in (getattr(recipe, "inputs", None) or getattr(recipe, "ingredients", None) or ()):
        kind = str(getattr(raw, "kind", "") or "Item")
        ident = int(getattr(raw, "item_id", 0) or getattr(raw, "id", 0) or 0)
        many = int(getattr(raw, "quantity", 0) or getattr(raw, "count", 0) or 0)
        name = str(getattr(raw, "name", "") or "")
        if kind.lower() == "currency":
            found.append(Ingredient(item_id=0, quantity=many, name=name, currency_id=ident))
        elif ident:
            found.append(Ingredient(item_id=ident, quantity=many, name=name))
    return tuple(found)


def _page_ingredients(body: Mapping[str, Any]) -> tuple[Ingredient, ...]:
    """The ingredients of one gw2.app entry, items and currencies alike.

    An entry names what it wants by id; the names sit beside it in
    ``ingredient_items`` and ``ingredient_currencies``, in the same order the
    page lists them, so a row can read "double-click 4 Mist Core Fragments"
    rather than "4 of item 77531".
    """
    items = [row for row in body.get("ingredient_items") or () if isinstance(row, Mapping)]
    monies = [row for row in body.get("ingredient_currencies") or () if isinstance(row, Mapping)]
    by_id = {int(row["id"]): str(row.get("name") or "")
             for row in items + monies if str(row.get("id") or "").isdigit()}
    found: list[Ingredient] = []
    for raw in body.get("ingredients") or ():
        if not isinstance(raw, Mapping):
            continue
        try:
            ident, many = int(raw.get("id") or 0), int(raw.get("count") or 0)
        except (TypeError, ValueError):
            continue
        kind = str(raw.get("type") or "Item").lower()
        name = str((raw.get("item") or {}).get("name") or raw.get("name") or by_id.get(ident, ""))
        if kind == "currency":
            found.append(Ingredient(item_id=0, quantity=many, name=name, currency_id=ident))
        elif ident:
            found.append(Ingredient(item_id=ident, quantity=many, name=name))
    return tuple(found)


def _recipe_words(recipe: Any) -> str:
    """"250 Fine Rift Essence + 100 Masterwork Rift Essence + ..."."""
    return _words_for(_ingredients_of(recipe))


def _words_for(ingredients: "Sequence[Ingredient]") -> str:
    """What a recipe asks for, in words.

    An ingredient nobody has a name for is said as the id it is, and the row
    that carries it says so plainly rather than pretending to name it.
    """
    from .graph.model import ingredients_words

    # The one writer of a recipe's ingredients: the same thing in several slots
    # is summed and says so (block 14, section 4b-iv).
    return ingredients_words((i.name if i.name else f"of item {i.item_id}", i.quantity) for i in ingredients)


def _without_doubles(found: Sequence[Way]) -> list[Way]:
    """One way per kind and per seller: two sources saying the same thing are one.

    The wiki says "sold by Astral Ward Protector (Wizard's Ascent)" and gw2.app
    says "Astral Ward Protector (Wizard's Ascent), Wizard's Ascent - 250 Static
    Charge".  That is one seller, and the one that says what it costs is the
    one to keep; the sources are asked in that order, so keeping the first is
    keeping the fuller (his rule of block 10: each seller once).
    """
    out: list[Way] = []
    seen: set[tuple[str, str]] = set()
    for way in found:
        key = (way.kind, _key(_who(way.words)))
        if key in seen or not way.words:
            continue
        seen.add(key)
        out.append(way)
    return out


def _who(words: str) -> str:
    """The name at the front of a way's words, without the source's phrasing."""
    said = str(words or "").strip()
    for lead in ("sold by ", "it comes out of ", "open "):
        if said.lower().startswith(lead):
            said = said[len(lead):]
            break
    return said.split(",")[0].strip()


__all__ = ["KEEPER_HOLDS", "KEEPER_WAITING", "KEEPER_REFUSED", "KEEPER_NOT_YET", "KEEPER_FIRST_ROUND", "KEEPER_NONE_NAMED",
           "KEEPER_NONE_NAMED_CHECK", "Everywhere", "Way", "Ingredient", "SENTENCES", "NOT_KNOWN_ROW", "NOT_KNOWN_COST",
           "PartThatOpens",
           "NOT_KNOWN_UNLOCK", "CANNOT_TELL", "NO_TIME", "NO_TIMER", "no_time", "NO_STORE_PRICE",
           "NO_KILL_COUNTS", "NO_SPECIES_NAME", "NO_KILLS_OR_POSITIONS", "NO_POSITION_FOR_THE_MAP",
           "NOTHING_BEFORE_THE_RUN", "NO_KILL_OF_YOURS", "WHERE_LAST_SEEN", "NOT_SINCE_DAILY_RESET",
           "NOT_SINCE_WEEKLY_RESET", "READ_BEFORE_DAILY_RESET", "READ_BEFORE_WEEKLY_RESET", "NOT_COUNTED_YET",
           "NOT_SAID_WHERE_FROM", "DROPS_WARMING", "NO_PRICES_YET", "NO_PRICE_BEFORE", "NO_PRICES_BETWEEN", "DAILY_ONLY_HERE",
           "NAS_HISTORY_UNREAD", "BOUNTIES_NOT_ON_RECORD", "NOT_READ_YET", "NO_WVW_MATCH", "NOT_ON_DISK",
           "NO_KILL_COUNTED_YET", "PICK_A_BUILD",
           "NO_CAST_IN_THE_LOG", "BEFORE_THE_LOG", "NO_BENCHMARK_MATCH", "NO_ELITE_SPECIALISATION", "NO_WEAPONS",
           "NOT_IN_THE_CHARACTERS_RECORD", "ROTATION_NOT_READ_YET", "CANNOT_READ_THE_PAGE", "CANNOT_READ_THE_LOG",
           "LOOP_NOT_TIMED", "NONE_HELD",
           "HOLDINGS_NOT_READ", "NO_ROTATIONS_YET", "NO_ROTATION_COMPASS_CAN_READ", "USE_OFF_COOLDOWN",
           "CHOICE_SEPARATOR", "CHOICE_APM", "choice_words", "SITE_COUNTS_FIRST", "SITE_COUNTS", "SITE_NOT_READ_YET",
           "NO_ROUTES_HERE", "no_routes_for",
           "TARGET_OFF_THE_KNOWN_GROUND", "NO_STORE_DATES", "NO_DISCOUNT", "STORE_PRICE_SOURCES",
           "STORE_DATE_SOURCES", "store_price_unknown", "store_dates_unknown",
           "NO_BOX_CONTENTS", "BOX_CONTENT_SOURCES", "box_contents_unknown", "BoxContents", "Box", "BoxPart",
           "GUARANTEED", "CHOICE", "CHANCE",
           "CRAFT", "FORGE", "COMBINE", "BUY", "OPEN", "EARN", "VISIT", "SALVAGE", "GET"]
