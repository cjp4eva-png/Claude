"""The local server behind the Compass window.

Bound to 127.0.0.1 only.  Everything the screens read stays resident here -
the reference data, the latest prices and depth (indexed), holdings, the
trade ledger, the price series - so a screen answers from memory and never
reloads the world per request (scope spec §7.7).  A background thread
watches the recorder's archive and swaps in fresh data when a new snapshot
lands; a request never waits for that.

Routes (JSON unless said otherwise):

    GET  /                       the page shell (also /item/<id>)
    GET  /static/<file>          the page's own script and stylesheet
    GET  /api/status             loaded? which stage? how fresh?
    GET  /api/search?q=          items whose name contains q (never guesses)
    GET  /api/item/<id>?qty=     the item screen's data
    GET  /api/item/<id>/history?span=30d|1h..|all&from=&to=
    GET  /api/item/<id>/walk?qty=
    GET  /api/item/<id>/trades?span=&from=&to=
    GET  /api/item/<id>/getmore?qty=   the routes to obtain more (worked out in the background)
    POST /api/ledger             one hand-recorded trade (append-only)
    POST /api/holdback           units of an item the owner holds back from selling
    GET  /api/projects?open=      the Projects screen: tabs, summary, the plan, shared work
    GET  /api/projects/search?q=  everything that matches, for naming a new project
    POST /api/projects            add one; /remove /priority /pin /done /chose change one
"""

from __future__ import annotations

from .words import counted

from .everywhere import NO_KNOWN_WAY_LABEL  # the words live in the one lookup (block 14, 4d)

import collections
import datetime as _dt
import gzip
import hashlib
import hmac
import json
import math
import mimetypes
import queue as _queue
import threading
from contextlib import contextmanager
import time
import re
import sys
import urllib.parse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

from gw2api.clock import utc_now
from gw2api.client import GW2Client
from gw2api.observability import fields, get_logger
from gw2api.provenance import new_request_id
from gw2api.settings import Settings

from .account import (FAST_AREAS, ON_ITS_WAY, ON_ITS_WAY_NOTE, AccountState, fetch_account_rows,
                      fetch_characters)
from .command import API_KINDS, CADENCES, Mine, OWN_WORDS
from .recipes import (DISCIPLINES, MYSTIC_FORGE, Disagreements, Input as RecipeInput, RecipeBook,
                      SEEN_AND_CONFIRMED, YOU_TOLD_ME, forged_at)
from .screens import command as command_screen
from .screens.command import PARKING_KIND
from .sources.estreya import load_events
from .sources.wiki_events import load as load_event_facts
from .sources.wiki_spots import load as load_spots
from .archive import SnapshotWriter
from .graph.book import competitive_sell, cumulative, price_for_net, sell_now
from .graph.currencies import COIN_ID, GEM_ID
from .graph.factory import (build_graph, currencies_a_plan_pays_in, ensure_rates, note_the_checked,
                            price_what_the_plans_spend, prices_behind_the_rates, rates_path,
                            stale_currencies, state_path)
from .graph.loaders import Price, _latest_complete
from .graph.model import Book, Item, Step, Tier, format_gold, ingredients_words
from .graph.valuation import Graph, listing_fee, net_after_fees, net_of_a_sale
from .holdings import fetch_holdings
from .manifest import MANIFEST_FILENAME, parse_time
from .position import CostBasis, Sale, fifo
from . import gamelists, shared, tasks
from .projects import (EarnedTable, Index as ProjectIndex, Project, ProjectStore, RequirementData,
                       load_gw2app_sources, load_minis, load_wardrobe_sources, load_wiki_item_ids,
                       matches as project_matches, overlaps as project_overlaps, what_he_holds,
                       pin as pin_stack, plan_all)
from .refresh import update_words
from .screens import projects as projects_screen
from .screens.projects import (ACCOUNT_FLOOR, ACCOUNT_LINE, ACCOUNT_NEXT, ACCOUNT_NOT_READ, ACCOUNT_PUBLISHED,
                               NO_KEY_HERE)
from .series import SeriesStore
from .sources.wiki_acquisition import load_acquisition_text
from .sources.arenanet import read_rows
from .transactions import Ledger, MANUAL_KINDS, Transaction, add_manual
from gw2api.storage import write_json_atomically


def _maybe_int(value: Any) -> int | None:
    """An id from the page, or nothing.  An empty box is not a zero."""
    if value in (None, "", "null"):
        return None
    return int(value)


WEB_DIR = Path(__file__).parent / "web"
#: The addresses of the page's own tabs: each is served the one page, which
#: opens the tab the address names (block 13, section 1d).
PAGE_ADDRESSES = ("/item", "/projects", "/command", "/market", "/gem-store", "/drops", "/diminishing-returns",
                  "/settings")
SPANS: dict[str, _dt.timedelta | None] = {
    "1h": _dt.timedelta(hours=1), "6h": _dt.timedelta(hours=6), "12h": _dt.timedelta(hours=12), "1d": _dt.timedelta(days=1),
    "7d": _dt.timedelta(days=7), "30d": _dt.timedelta(days=30), "1y": _dt.timedelta(days=365), "all": None,
}
REFRESH_SECONDS = 30.0

#: Which part of the resident data each mark belongs to (step 6, block 6,
#: section 1).  A mark that moves reloads its own part and nothing else: on the
#: PC he plays on, every reload used to rebuild the item data, the books and the
#: plans for a change that touched one of them - 7 to 30 seconds, most minutes.
PART_OF_MARK: dict[str, str] = {
    "prices": "prices", "exchange": "exchange",
    "listings": "listings", "listings-watch": "listings",
    "holdings": "account", "account": "account",
    "transactions": "trades", "manual": "trades",
    "recipes": "recipes", "disagreements": "recipes",
    "projects": "projects",
    "reference": "reference",
}
#: The order the parts are reloaded in, and the words the log uses for each.
#: The reference data is first because everything else rests on it: when it has
#: moved, the whole world is read again and the rest of this list is moot.
PART_ORDER: tuple[str, ...] = ("reference", "prices", "listings", "exchange", "account",
                               "trades", "recipes", "projects")
#: The marks a plan is built from.  A health file and a series bucket are in
#: neither this nor PART_OF_MARK: they reload nothing, and no plan rests on
#: them.  A newer order book is not here either - a plan keeps the money it was
#: worked out with, and its own price age says when that was - so a watch-lane
#: sweep every five minutes cannot throw away a build he waited half a minute for.
PLAN_MARKS: tuple[str, ...] = ("reference", "prices", "holdings", "account",
                               "recipes", "disagreements", "projects")

#: The route kinds, in the game's own words.
ROUTE_LABELS = {"tp_buy": "Buy", "craft": "Craft", "forge": "Mystic Forge", "vendor_buy": "Vendor",
                "open": "Open", "salvage": "Salvage", "currency": "Redeem", "owned": "Already have it",
                "recovered": "Comes back", "unknown": NO_KNOWN_WAY_LABEL}
CONFIDENCE_SOURCE = {"confirmed": "confirmed, from ArenaNet's own data",
                     "curated": "curated, from the wiki vendor and forge database",
                     "estimated": "estimated, from community research",
                     "unknown": "not enough is known about this route"}
WAYPOINT = re.compile(r"\[&[A-Za-z0-9+/=]+\]")
SAMPLES = re.compile(r"([\d,]+) recorded (salvages|openings|forges|attempts)")


#: What the page says when the check at open could not run at all.  It is not
#: the same thing as "the game has not updated", and saying nothing let two days
#: of never checking pass unnoticed.
BUILD_CHECK_FAILED = ("Compass could not check whether the game has updated: {why}. "
                      "The data on screen is whatever was last loaded.")


def _utc(stamp: _dt.datetime | None) -> str | None:
    return stamp.astimezone(_dt.timezone.utc).isoformat() if stamp else None


#: A date as the boxes send one.  Anything else came from a hand-made address.
_A_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _from_and_waiting(row: Mapping[str, Any]) -> tuple[str, str]:
    """A Drops tab row's "from" words and its waiting words: what "Where you got it"
    says of the same drop (block 23, section 4; block 24, section 8)."""
    return str(row.get("from") or ""), str(row.get("waiting") or "")


def _whole(raw: Any) -> int:
    """A number off the query string, or nought.  Never a failure: a box he is
    halfway through typing in is not an error."""
    try:
        return max(0, int(str(raw).strip() or 0))
    except (TypeError, ValueError):
        return 0


#: What a depth read he asked for himself is called, where a screen says which
#: sweep a book came from.
BY_HAND = "check now"


def _a_price(item_id: int, row: Mapping[str, Any], at: str) -> Price:
    """One ``commerce/prices`` answer, as the recorder's own sweep row."""
    buys, sells = row.get("buys") or {}, row.get("sells") or {}
    return Price(item_id=int(item_id),
                 buy_price=int(buys["unit_price"]) if buys.get("quantity") else None,
                 buy_quantity=int(buys.get("quantity") or 0),
                 sell_price=int(sells["unit_price"]) if sells.get("quantity") else None,
                 sell_quantity=int(sells.get("quantity") or 0),
                 observed_at=at)


def _a_book(item_id: int, row: Mapping[str, Any], at: str) -> Book:
    """One ``commerce/listings`` answer, as the recorder's own sweep row."""
    def side(raw: Any, best_first: bool) -> tuple[Tier, ...]:
        found = [Tier(int(t["unit_price"]), int(t["quantity"])) for t in (raw or ())
                 if t.get("unit_price") is not None]
        found.sort(key=lambda t: -t.unit_price if best_first else t.unit_price)
        return tuple(found)

    return Book(item_id=int(item_id), buys=side(row.get("buys"), True),
                sells=side(row.get("sells"), False), observed_at=at, snapshot=BY_HAND)


def _clock(stamp: Any) -> str:
    """"22:55", off a stamp, for a sentence that names a read he can see."""
    from .screens.ages import clock

    return clock(stamp)


def _a_number(raw: Any) -> float:
    """A margin off a form, or nought.  Same rule as _whole, one decimal place."""
    try:
        return max(0.0, float(str(raw).strip() or 0))
    except (TypeError, ValueError):
        return 0.0


# ------------------------------------------------------------------ state --

class AppState:
    """What the screens read: built once, refreshed in the background when the
    recorder writes something new, swapped whole under a lock."""

    #: What a viewer adds, as a producing PC's window has it - so a stand-in built
    #: without the constructor (the tests make them) is that window, as before.
    viewer = False
    reads_copy = False
    copy_keeper: Any = None
    _listener: Any = None
    #: This window's own DRF listener, on the PC he plays on (block 17, section 4).
    drf: Any = None
    #: Opened by the logon task of "Start Compass when Windows starts": the
    #: Command Center's "since you last looked" mark waits for his first click or
    #: key in the window (block 16, section 7).  A window he opens himself does not wait.
    waiting_for_him = False
    _logon: Any = None
    #: Where the judged drop days are kept (block 43, section 4): None for beside this window's state
    #: (``judged.folder_of``); the door sets its own folder, kept between its starts (``mcp.door.judged_folder``).
    judged_folder: Any = None

    def __init__(self, settings: Settings, *, logger: Any = None) -> None:
        from .viewer import is_viewer, state_for_reading

        self.settings = settings
        self.log = logger or get_logger("window")
        self.lock = threading.RLock()
        self.graph: Graph | None = None
        self.ledger: Ledger | None = None
        #: A window on a PC that only views: it reads DEDICATED-PC's mirror on the
        #: NAS and writes nothing of DEDICATED-PC's (see compass.viewer).
        self.viewer = is_viewer(settings)
        #: ...and one that reads its own copy of the mirror, kept once a minute (block 2).
        from . import records
        from .local_copy import reads_copy

        records.use(settings)
        self.reads_copy = reads_copy(settings)
        self.copy_keeper: Any = None
        self.opened_at = utc_now()
        self.series = SeriesStore(state_for_reading(settings, "market", "series"))
        # The fold's points, beside the price points (block 15, section 2).
        from .moves import MovesStore

        self.moves = MovesStore(state_for_reading(settings, "market", "series"))
        #: On a viewer: its own ear on the position feed, when no recorder here holds it.
        self._listener: Any = None
        #: And on the PC where the game runs, the game's own MumbleLink, read here
        #: rather than waited for over the network (block 4, section 2).  Built on
        #: first use; on a PC with no game there is simply no block to read.
        self._mumble: Any = None
        #: On a viewer: each screen's last answer, for when the NAS stops answering.
        self._payloads: dict[str, Any] = {}
        self.material_ids: set[int] = set()
        self.stage = "starting"
        self.loaded_at: _dt.datetime | None = None
        self.load_seconds: float | None = None
        self.error: str | None = None
        self._marks: dict[str, str] | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._jobs: dict[tuple[int, int], dict[str, Any]] = {}
        #: Drops heard at once (block 17, section 6): today's lines as they were
        #: heard, their verdicts, the burst the next one belongs to, the alerts
        #: that sounded, and a counter the page waits on.
        self._heard_cond = threading.Condition()
        #: Each line heard today, by its key, as the words it came in (block 29, section 2):
        #: its rows and verdicts are the kept day's, never a second copy.  Only the newest
        #: HEARD_KEPT_WHOLE keep their words (None for the rest): an older one is in the
        #: record's file, read from there.
        self._heard: dict[str, str | None] = {}
        self._heard_whole: collections.deque[str] = collections.deque()
        self._heard_day = ""
        self._heard_seq = 0
        self._heard_sounded: list[Any] = []
        self._burst: Any = None
        #: Drops heard before the reference is in (block 25, section 1): written to
        #: the record at once, judged the moment the window's data is loaded.
        self._heard_waiting: list[dict[str, Any]] = []
        #: The drops heard, judged in order on a thread of their own (block 29, section
        #: 1): the hearing - this PC's DRF listener, or the follower of the record on
        #: DEDICATED-PC - puts each line on the queue and goes back to hearing; the
        #: judging lock is held by whatever changes today's kept rows, one at a time.
        self._judging_queue: Any = None
        self._judging_lock = threading.RLock()
        self._judging_waiting = [0, 0]
        self._judging_said = 0.0
        #: Today's Drops rows, kept assembled (block 23, section 1): judged when the
        #: day is first read, added to as each drop is heard - with the verdict it
        #: was given the moment it landed - and judged again only behind the screen
        #: when a read lands.  ``_today_seq`` moves with every change of them, the
        #: stamp the page's return visit looks at.
        self._today: dict[str, Any] | None = None
        self._today_done = threading.Condition(threading.RLock())
        self._today_building = False
        self._today_again = False
        self._today_seq = 0
        self._today_builds = 0
        #: Every past day the Drops tab read, in order (block 26, section 2): what a
        #: question read, for a test or a truth to count.
        self.days_read: list[str] = []
        #: The page's token (block 26, section 8): made when this window starts, read by
        #: its own page from /api/status and sent back with every POST.
        import secrets

        self.page_token = secrets.token_urlsafe(24)
        self._jobs_running: set[tuple[int, int]] = set()
        self._jobs_lock = threading.Lock()
        self._engine_lock = threading.Lock()
        #: A plan build waiting for the engine, and that build finished: what the
        #: currency pricing walk looks at between currencies to step aside.
        self._plans_waiting = 0
        self._plan_done = threading.Event()
        self._plans: dict[str, Any] | None = None
        self._plans_mark: tuple[Any, ...] | None = None
        #: How many times data a plan rests on has landed, and at which of those the
        #: kept plans were worked out, and when (block 22, section 3).
        self._plans_wanted = 0
        self._plans_for = 0
        self._plans_at: str | None = None
        #: The last claims worked out, kept past a rebuild (section 4).
        self._last_reservations: Any = None
        #: The last plans worked out, kept past a rebuild and past a dropped plan: what the Appointments box and the
        #: overlay's "Next" read while the plans are worked out again (block 41, section 1b).
        self._last_plans: dict[str, Any] | None = None
        self._account_lock = threading.Lock()        # one on-demand read at a time
        self._client: GW2Client | None = None
        #: Datasets the manifest names that this disk has not got yet (section 2).
        self._waiting_for: list[str] = []

    # -- projects -----------------------------------------------------------

    @property
    def projects_path(self) -> Path:
        return ProjectStore.path(self.settings.storage.state_directory)

    def project_store(self) -> ProjectStore:
        return ProjectStore.load(self.settings.storage.state_directory)

    def save_projects(self, store: ProjectStore) -> None:
        store.save(self.settings.storage.state_directory)
        self.plans_are_stale()                       # worked out again behind the screen

    def achievements(self) -> dict[int, dict[str, Any]]:
        """Collections and achievements, for naming a goal.  Read once."""
        with self.lock:
            if getattr(self, "_achievements", None) is not None:
                return self._achievements               # type: ignore[return-value]
        path = Path(self.settings.reference.directory) / "api-achievements" / "achievements.jsonl"
        found: dict[int, dict[str, Any]] = {}
        if path.is_file():
            for row in read_rows(path):
                if row.get("id") is not None:
                    found[int(row["id"])] = row
        with self.lock:
            self._achievements = found
        return found

    def requirements(self) -> Any:
        """The wiki's requirement facts, read once and kept.

        Three hundred and seventy thousand facts take a moment to read, and
        every plan needs them, so they are read on the first plan and held.
        """
        with self.lock:
            if getattr(self, "_requirements", None) is not None:
                return self._requirements
        data = RequirementData.load(self.settings.reference.directory)
        with self.lock:
            self._requirements = data
        return data

    def masteries(self) -> dict[int, dict[str, Any]]:
        with self.lock:
            if getattr(self, "_masteries", None) is not None:
                return self._masteries                  # type: ignore[return-value]
        path = Path(self.settings.reference.directory) / "api-masteries" / "masteries.jsonl"
        found = ({int(r["id"]): r for r in read_rows(path) if r.get("id") is not None}
                 if path.is_file() else {})
        with self.lock:
            self._masteries = found
        return found

    def acquisition_text(self) -> dict[str, str]:
        with self.lock:
            if getattr(self, "_acquisition_text", None) is not None:
                return self._acquisition_text           # type: ignore[return-value]
        found = load_acquisition_text(self.settings.reference.directory)
        with self.lock:
            self._acquisition_text = found
        return found

    def project_index(self, earned: Any) -> Any:
        """The cross-references a walk needs, built once."""
        with self.lock:
            if getattr(self, "_project_index", None) is not None:
                return self._project_index
        graph, _ = self.snapshot()
        data = self.requirements()
        reference = self.settings.reference.directory
        # The gw2.app pages from their one-file summary, kept by the puller; read one by one
        # only where there is none, and then the summary is written for the next start -
        # never on a PC that only views, whose reference is the NAS's (block 27, section 2).
        index = ProjectIndex(graph, minis=load_minis(reference), requirements=data,
                             wardrobe=load_wardrobe_sources(reference),
                             gw2app=load_gw2app_sources(reference, keep=not self.viewer),
                             earned=earned, wiki_ids=load_wiki_item_ids(data))
        with self.lock:
            self._project_index = index
        return index

    def map_payload(self, query: Mapping[str, Any] | None = None,
                    now: _dt.datetime | None = None) -> dict[str, Any]:
        """The live map, for the panel and for the window alike.

        One payload, so the two places cannot drift: whatever the panel draws,
        the window draws, at the same moment and from the same read.
        """
        from .maps import last_drop, maps_on_disk, which_map
        from .maps.tiles import Tiles
        from .screens import map as screen

        now = now or _dt.datetime.now(tz=_dt.timezone.utc)
        query = query or {}
        asked = (query.get("map") or [None])[0]
        chosen = int(asked) if asked and str(asked).isdigit() else None

        maps = maps_on_disk(str(self.settings.reference.directory))
        pin = self.map_pin()
        position = self.position()
        chosen = self._still_asked_for(chosen, position)
        # A map he asked for - the window's control, or the pin's "show" - holds
        # the screen until he walks onto a different map, and then his position
        # wins it back.
        found, why, note = which_map(maps, position=None if chosen else position, pin=pin,
                                     chosen=chosen, drop=self._last_drop(), now=now)
        payload: dict[str, Any] = {
            "title": screen.TITLE, "subline": screen.SUBLINE, "button": screen.BUTTON,
            "window_title": screen.WINDOW_TITLE,
            "this_map": screen.this_map(found, why, note),
            "cards": list(screen.CARDS),
            "pin": screen.pin_card(pin, found),
            "position": self._said_where_from(screen.position_card(position, found, now,
                                                                   on_map=_name_of(maps, position),
                                                                   problem=self.position_problem()),
                                              position),
            "timed": screen.timed_card(self.timed_on(found, now)),
            "wvw": screen.wvw_card(self.wvw_on(found, now)),
            "places": screen.places_card(found),
            "follow": screen.follow_card(self._away_from_him(found, position, maps)),
            "trails": self.trails_card(found),
            # "every waypoint here is yours" for the map shown (block 44, section 3): one click marks it.
            "unlocked": screen.unlocked_row(found, self._marked_maps()),
            # The in-game overlay's way, where the game runs on this PC (block 44, section 4).
            "way": screen.way_line(self._the_feeds_way()),
            "at": now.isoformat(),
        }
        if found is None:
            payload["map"] = None
            payload["tiles"] = None
            return payload
        payload["map"] = found.payload()
        if payload["position"]["dot"]:
            payload["map"]["you"] = payload["position"]["dot"]
        if pin and pin.get("map_id") == found.id:
            payload["map"]["pin"] = {"x": pin.get("x"), "y": pin.get("y"),
                                     "name": pin.get("name")}
        # A map the tile service has no picture of is never asked for tiles again
        # (block 4, section 3.7): the wiki's own picture is laid over its
        # rectangle, or it says there is none and draws its places on the ground.
        without = self.maps_without_tiles()
        ground = without.ground(found.id)
        if ground is not None:
            # A map whose tiles are only the world-map art (block 34, section 6: Eternity's Garden): the
            # wiki's own picture is its GROUND, placed through the measured fit, and everything draws on
            # top as on a tiled map.  The tile service is never asked for its tiles, and Compass's own
            # area names are off: the picture carries the game's.
            payload["tiles"] = None
            payload["picture"] = self.map_ground_payload(found, ground)
            payload["this_map"] = {**payload["this_map"], "source": screen.THIS_MAP_SOURCE_WIKI}
            payload["map"]["places"] = [place for place in payload["map"].get("places") or []
                                        if place.get("kind") != "sector"]
            return payload
        if found.id in without:
            payload["tiles"] = None
            payload["picture"] = self.map_picture_payload(found, without)
            # ...and its card says whose picture it is (block 35, section 7b): never the tile service's.
            if payload["picture"].get("url"):
                payload["this_map"] = {**payload["this_map"], "source": screen.THIS_MAP_SOURCE_WIKI_UNFITTED}
            return payload
        cache = self.tiles()
        # The closest zoom is probed behind the read, never in it (block 26, section 1):
        # with the internet slow or away every ask of the map waited on the probe,
        # and the page's asks held its connections to this window for minutes.
        zoom = cache.zoom_or_start(found.continent, found.floor,
                                   probe=_probe_tiles_for(found), highest=self._highest_zoom(found))
        payload["picture"] = None
        if zoom is None:
            payload["tiles"] = None
            payload["this_map"] = {**payload["this_map"], "note": screen.PICTURE_ON_ITS_WAY}
            return payload
        payload["tiles"] = Tiles(found.continent, found.floor,
                                 [list(found.continent_rect[0]), list(found.continent_rect[1])],
                                 zoom, zoom).payload()
        return payload

    #: The light read's pace: four times a second where the game runs on this PC,
    #: once a second for a packet (a packet arrives once a second, and asking
    #: faster would only repeat it).  Four is his: "10 times a second is too much
    #: and honestly is not needed", and then "lets make it 4 times a second" (21
    #: September, 00:02).
    PACE_FROM_THE_GAME_MS = 250
    PACE_FROM_A_PACKET_MS = 1000
    #: What the light read answers, and nothing else - with the map's stamp, which is
    #: how the page knows to read the whole map again (block 26, section 3).
    YOU_KEYS = ("map_id", "x", "y", "angle", "stale", "name", "from", "pace_ms", "stamp",
                # ...and the fan: the game's field of view, how wide across the screen,
                # and "aspect assumed 16:9" where the game's window was not found (26, 6).
                "fov", "fan", "fan_note",
                # ...and the way line of the Command Center's map box (block 44, section 4): it moves with him,
                # and the whole map is too heavy to read again each time it does.
                "way")

    def where_you_are(self, now: _dt.datetime | None = None) -> dict[str, Any]:
        """Where he is and which way he faces, for the map to move his mark alone.

        Block 12, section 2: "is there a way for the map to update my position and
        way im looking faster than it does now?"  The whole map payload is 33 KB
        and 0.15 to 0.27 s a read on a warm window - too heavy to ask four times a
        second - so this is a read of its own: the position, and the map it is
        on, both already held.  The dot's x and y are exactly the ones the map
        payload gives (the same ``position_card``).  It builds no plan and no
        places, writes nothing, and marks nothing as looked at: no asked-for map
        is remembered or forgotten here.
        """
        from .maps import maps_on_disk
        from .maps.mumble import FROM_THIS_PC
        from .screens import map as screen

        now = now or _dt.datetime.now(tz=_dt.timezone.utc)
        position = self.position()
        found = None
        if position is not None and position.map_id is not None:
            try:
                found = maps_on_disk(str(self.settings.reference.directory)).get(int(position.map_id))
            except Exception as exc:  # noqa: BLE001 - a position is never a crash
                self.log.debug("could not read the maps for the light read: %s", exc)
        dot = screen.position_card(position, found, now)["dot"] or {}
        from_here = position is not None and getattr(position, "source", "") == FROM_THIS_PC
        return {
            "map_id": position.map_id if position is not None else None,
            "x": dot.get("x"),
            "y": dot.get("y"),
            "angle": dot.get("angle"),
            "stale": bool(dot.get("stale")) if dot else True,
            "name": dot.get("name") or (getattr(position, "character", "") if position else ""),
            "from": ((getattr(position, "source", "") or getattr(position, "machine", "") or "")
                     if position is not None else ""),
            "pace_ms": self.PACE_FROM_THE_GAME_MS if from_here else self.PACE_FROM_A_PACKET_MS,
            "stamp": self.map_stamp(position),
            "fov": dot.get("fov"), "fan": dot.get("fan"), "fan_note": dot.get("fan_note") or "",
            "way": screen.way_line(self._the_feeds_way()),
        }

    #: The map's own frames (block 31, section 2): a shown page that has drawn nothing for
    #: this long has stopped drawing, and a page not heard from for the second number is
    #: left out (its map was closed, or its panel hidden).
    MAP_STILL_SECONDS = 10.0
    MAP_PAGE_HEARD_SECONDS = 5.0
    MAP_STOPPED_LINE = "the map has not drawn for 10 s (since {since})"
    MAP_AGAIN_LINE = "the map is drawing again after {seconds} s"

    def map_drawing(self, drew_ms: Any, shown: Any, page: str = "", now: _dt.datetime | None = None) -> str | None:
        """What a light read says of its page's frames: ``drew_ms`` since its last drawn
        frame, and whether it was shown for all of that time.

        A stuck web engine goes on asking and draws nothing, so this is the only place
        a frozen map shows (the helper's look, 28 September: 98 questions in 29 s through
        a frozen gpu-process, not one frame).  ONE line when every shown page has drawn
        nothing for 10 s, ONE when one draws again - a pair per stop, never a line per
        question; a hidden page says nothing either way.  The map panel and the map's
        own window are pages of their own: the map has stopped only when both have.
        Returns the line written, if any."""
        now = now or _dt.datetime.now(tz=_dt.timezone.utc)
        try:
            drew = max(0.0, float(drew_ms) / 1000.0)
        except (TypeError, ValueError):
            return None
        lock = self.__dict__.setdefault("_map_frames_lock", threading.Lock())
        line = ""
        with lock:
            pages = self.__dict__.setdefault("_map_pages", {})
            pages[str(page or "")] = (now, drew, str(shown) in ("1", "True", "true"))
            for key, (at, _, _) in list(pages.items()):
                if (now - at).total_seconds() > self.MAP_PAGE_HEARD_SECONDS:
                    del pages[key]
            looking = [(at, seconds) for at, seconds, seen in pages.values() if seen]
            if not looking:
                return None
            newest = max(at - _dt.timedelta(seconds=seconds) for at, seconds in looking)
            still = all(seconds >= self.MAP_STILL_SECONDS for _, seconds in looking)
            stopped = self.__dict__.get("_map_stopped_since")
            if still and stopped is None:
                self._map_stopped_since = newest
                line = self.MAP_STOPPED_LINE.format(since=newest.astimezone().strftime("%H:%M:%S"))
            elif not still and stopped is not None:
                self._map_stopped_since = None
                line = self.MAP_AGAIN_LINE.format(seconds=max(0, round((newest - stopped).total_seconds())))
        if not line:
            return None
        (self.log.warning if line.startswith("the map has not") else self.log.info)(line)
        return line

    def map_stamp(self, position: Any = None, now: _dt.datetime | None = None) -> str:
        """What the whole map payload rests on, in one line (block 26, section 3): his
        trails, the pin, the map he is on, the map he asked for, the closest zooms the
        tile probe has found - and the minute, so the timed things listed under the map
        are never older than a minute.  The page reads the whole map again only when
        this has moved; its light read carries it."""
        from .maps.pin import path_of as pin_path

        state = Path(self.settings.storage.state_directory)

        def mtime(path: Path) -> str:
            try:
                return str(path.stat().st_mtime_ns)
            except OSError:
                return "-"

        if position is None:
            position = self.position()
        now = now or _dt.datetime.now(tz=_dt.timezone.utc)
        with self.lock:
            chosen = str(getattr(self, "_chosen", "") or "")
            tiles = getattr(self, "_tiles", None)
        return "|".join((mtime(state / "trails" / "trails.json"), mtime(pin_path(state)),
                         str(getattr(position, "map_id", "") or ""), chosen,
                         str(getattr(tiles, "learned", 0)), now.strftime("%Y%m%d%H%M")))

    # ------------------------------------------------------------- his trails --

    def trails(self) -> Any:
        """His trails, read fresh: a small file that his own clicks change, and
        that the other PC's merge changes under him."""
        from .trails import Trails

        return Trails(self.settings.storage.state_directory)

    def trails_card(self, found: Any) -> dict[str, Any]:
        """The Trails card for the map on screen: his trails of it, and the words."""
        from .screens import map as screen
        from .trails import COLOURS, units_per_pixel

        rows: list[dict[str, Any]] = []
        per_pixel = 0.0
        if found is not None:
            per_pixel = units_per_pixel(found.map_rect, found.continent_rect)
            try:
                rows = [self._trail_row(trail, found, per_pixel)
                        for trail in self.trails().on_map(found.id)]
            except Exception as exc:  # noqa: BLE001 - a trail is never a dead map
                self.log.warning("could not read your trails: %s", exc, exc_info=True)
        return screen.trails_card(rows, colours=COLOURS, units_per_pixel=per_pixel,
                                  playing_here=self.from_the_game() is not None)

    def _trail_row(self, trail: Any, found: Any, per_pixel: float) -> dict[str, Any]:
        from .screens import map as screen

        return screen.with_its_length(screen.trail_row(trail), trail, per_pixel,
                                      self._waypoint_nearest(found, trail.first_point()))

    @staticmethod
    def _waypoint_nearest(found: Any, point: Any) -> Any:
        """The waypoint of this map nearest where the trail starts, or nothing.

        A map with no waypoint - a fractal, an instance - says nothing there
        rather than naming one on another map.
        """
        from .maps.places import WAYPOINT

        if found is None or not point:
            return None
        best, howNear = None, None
        for place in found.of(WAYPOINT):
            away = math.dist((place.x, place.y), (point[0], point[1]))
            if howNear is None or away < howNear:
                best, howNear = place, away
        return best

    def trails_post(self, path: str, body: Mapping[str, Any]) -> dict[str, Any]:
        """Everything he does to a trail, from the map window: one door in.

        Every one of them writes through the record file, so a trail he saves
        here is a trail the other PC gets - and nothing else writes this file.
        """
        from .trails import CLICKED, DEFAULT_COLOUR, MADE_BY, Stop, Trail

        store = self.trails()
        what = path.rsplit("/", 1)[-1]
        if what == "trails":                       # save: a new trail, or one drawn again
            made = str(body.get("made_by") or CLICKED)
            try:
                trail = Trail(
                    map_id=int(body.get("map_id") or 0),
                    name=str(body.get("name") or "").strip(),
                    points=[[float(p[0]), float(p[1])] for p in body.get("points") or ()],
                    stops=[Stop.read(s) for s in body.get("stops") or ()],
                    colour=str(body.get("colour") or "").strip() or DEFAULT_COLOUR,
                    loop=bool(body.get("loop")), numbers=bool(body.get("numbers", True)),
                    shown=bool(body.get("shown", True)),
                    made_by=made if made in MADE_BY else CLICKED,
                )
            except (IndexError, KeyError, TypeError, ValueError) as exc:
                return {"error": f"that is not a trail: {exc}"}
            if not trail.name:
                trail.name = store.a_name_for(trail.map_id, self._map_name(trail.map_id))
            asked = str(body.get("id") or "")
            try:
                saved = (store.replace(asked, trail) if asked and store.find(asked)
                         else store.add(trail))
            except ValueError as exc:
                return {"error": str(exc)}
            self.log.info("trail saved %s", fields(name=saved.name, map=saved.map_id,
                                                   points=len(saved.points),
                                                   stops=len(saved.stops), made_by=saved.made_by))
            return {"ok": True, "id": saved.id, "name": saved.name}
        found = str(body.get("id") or "")
        try:
            if what == "rename":
                said = store.rename(found, str(body.get("name") or ""))
                return {"ok": True, "id": said.id, "name": said.name}
            if what == "show":
                said = store.show(found, bool(body.get("shown", True)))
                return {"ok": True, "id": said.id, "shown": said.shown}
            if what == "delete":
                said = store.remove(found)
                self.log.info("trail deleted %s", fields(name=said.name, map=said.map_id))
                return {"ok": True, "id": said.id, "name": said.name}
        except ValueError as exc:
            return {"error": str(exc)}
        return {"error": f"there is no such thing to do with a trail as {what!r}"}

    def _map_name(self, map_id: Any) -> str:
        from .maps import maps_on_disk

        try:
            found = maps_on_disk(str(self.settings.reference.directory)).get(int(map_id))
        except Exception:  # noqa: BLE001 - a name is never a crash
            return ""
        return getattr(found, "name", "") or ""

    def maps_without_tiles(self) -> Any:
        """The list of maps the tile service answers nothing for, read once and kept."""
        from .sources.maps_without_tiles import WithoutTiles
        from .viewer import read_root

        with self.lock:
            found = getattr(self, "_without_tiles", None)
        if found is None:
            try:
                found = WithoutTiles.load(read_root(self.settings) / "reference"
                                          if self.viewer else self.settings.reference.directory)
            except Exception as exc:  # noqa: BLE001 - a map is never a crash
                self.log.debug("could not read the maps without tiles: %s", exc)
                found = WithoutTiles()
            with self.lock:
                self._without_tiles = found
        return found

    def map_picture_payload(self, found: Any, without: Any) -> dict[str, Any]:
        """What to draw instead of tiles: the wiki's picture, or the sentence."""
        from .sources.maps_without_tiles import NO_PICTURE, NOT_TO_THE_GRID

        row = without.row(found.id) or {}
        (left, top), (right, bottom) = found.continent_rect
        rect = {"left": left, "top": top, "right": right, "bottom": bottom}
        # The picture itself is on its own line in the dataset, because several maps
        # of one name share one; the map's line only names it.
        if not (row.get("picture_file") and without.picture(found.id)):
            # No picture anywhere: the places are drawn on a plain ground, where the
            # map data puts them, and the sentence says why there is no map under them.
            return {"url": "", "words": NO_PICTURE, "file": "", "places": True, "rect": rect}
        return {"url": f"/map-picture/{int(found.id)}", "words": NOT_TO_THE_GRID,
                "file": str(row.get("picture_file") or ""),
                "places": False, "rect": rect}

    @staticmethod
    def map_ground_payload(found: Any, row: Mapping[str, Any]) -> dict[str, Any]:
        """A world-art map's picture as its ground (block 34, section 6): where it goes, through the fit -
        picture pixel = scale * continent pixel + offset, per axis - and its size.  The address carries
        the picture's version, so a new picture on the wiki is a new address and the old one stays cached."""
        fitted = row.get("fit") or {}
        (left, top), (right, bottom) = found.continent_rect
        return {"url": f"/map-picture/{int(found.id)}?v={str(row.get('picture_sha256') or '')[:12]}",
                "ground": "wiki", "words": "", "file": str(row.get("picture_file") or ""), "places": True,
                "rect": {"left": left, "top": top, "right": right, "bottom": bottom},
                "fit": {key: fitted.get(key) for key in ("scale_x", "scale_y", "offset_x", "offset_y")},
                "size": {"width": fitted.get("width"), "height": fitted.get("height")},
                "worst_px": fitted.get("worst")}

    def map_picture(self, map_id: Any) -> tuple[bytes, str]:
        """One map picture's bytes and its type, or nothing at all."""
        without = self.maps_without_tiles()
        return without.picture(map_id), without.picture_type(map_id)

    @staticmethod
    def _away_from_him(found: Any, position: Any, maps: Mapping[int, Any]) -> bool:
        """Is the screen showing a map that is not the one he is standing on?

        Three things have to be true for "follow me" to mean anything: a
        position has arrived, the map it names is one this PC knows, and it is
        not the map being looked at.
        """
        here = getattr(position, "map_id", None)
        if position is None or here not in maps:
            return False
        return found is not None and found.id != here

    def follow_him(self) -> dict[str, Any]:
        """Put the screen back on his own position, and keep it there.

        The one thing holding it elsewhere is a map he asked for - the window's
        list, or the pin's "show" - and it is remembered here rather than in the
        two pages, so forgetting it here returns both of them at once.
        """
        self._chosen = self._chosen_over = None
        return {"ok": True}

    def _still_asked_for(self, chosen: int | None, position: Any) -> int | None:
        """A map asked for by hand, until his position changes map.

        Remembered here rather than in the two pages, so the panel and the
        window cannot disagree about which map is on the screen.
        """
        here = getattr(position, "map_id", None)
        if chosen is not None and getattr(self, "_chosen", None) != chosen:
            self._chosen, self._chosen_over = chosen, here
        # Asking for nothing is having no opinion, not taking the choice away:
        # the panel reads without naming a map every few seconds and must not
        # undo what the window - or the pin's "show" - just asked for.
        if getattr(self, "_chosen", None) is not None and here != getattr(
                self, "_chosen_over", None):
            self._chosen = self._chosen_over = None
        return getattr(self, "_chosen", None)

    def map_list(self) -> dict[str, Any]:
        """Every map this PC knows, by name, for choosing one by hand."""
        from .maps import maps_on_disk

        found = maps_on_disk(str(self.settings.reference.directory))
        rows = sorted(({"id": m.id, "name": m.name, "region": m.region}
                       for m in found.values() if m.name),
                      key=lambda r: (r["region"], r["name"]))
        return {"maps": rows, "label": "show this map"}

    def continent_rows(self) -> list[dict[str, Any]]:
        """The continent records, read once with the reference and kept with it: they
        change only when the reference does, and the reference's reload forgets them
        (REFERENCE_CACHES).  The map read decoded all 186 lines, 7.76 MB, on every ask
        for these two numbers - 124 ms of the 204 ms each ask cost, once a second
        (the measurement of item 148; block 26, section 3)."""
        with self.lock:
            kept = getattr(self, "_continents", None)
        if kept is not None:
            return kept
        found = _continent_rows(self.settings)
        with self.lock:
            self._continents = found
        return found

    def _highest_zoom(self, found: Any) -> int | None:
        """What the API claims for this continent, as the probe's starting point."""
        for row in self.continent_rows():
            if int(row.get("id") or -1) == int(found.continent):
                try:
                    return int(row.get("max_zoom"))
                except (TypeError, ValueError):
                    return None
        return None

    def _last_drop(self) -> Any:
        """Black Box's newest recorded map, read once and kept for the session.

        Read-only, and a NAS that is not there is simply nothing to say.
        """
        with self.lock:
            found = getattr(self, "_drop", "unset")
        if found == "unset":
            from .health import archive_path
            from .maps import last_drop

            try:
                found = last_drop(archive_path(self.settings))
            except Exception as exc:  # noqa: BLE001 - a map is never a crash
                self.log.debug("could not read the last recorded map: %s", exc)
                found = None
            with self.lock:
                self._drop = found
        # ...or Compass's own record, when it holds a newer drop with a map (block 17).
        from .maps.showing import LastDrop

        ours = None
        line = self._record_newest_map()
        if line is not None:
            ours = LastDrop(map_id=int(line["map_id"]), at=str(line.get("at") or ""),
                            character=str(line.get("character") or ""), machine=str(line.get("machine") or ""))
        if ours is not None and (found is None or str(ours.at) > str(found.at)):
            return ours
        return found

    def position(self) -> Any:
        """Where he is: the game's own word for it on the PC where the game runs,
        and the newest packet Black Box sent otherwise.

        Read every time rather than kept, because the recorder writes the packet
        once a second and the game moves every frame: this is what "live" means
        here.  Mumble wins while it ticks - it is the game itself, with no network
        between - and the moment it stops the packets answer again, so a PC where
        he is not playing shows the PC where he is.
        """
        from .maps import position

        here = self.from_the_game()
        if here is not None:
            return here
        try:
            return position.read_latest(self._position_state())
        except Exception as exc:  # noqa: BLE001 - a position is never a crash
            self.log.debug("could not read the position: %s", exc)
            return None

    def game_runs_here(self) -> bool:
        """Whether the game runs on THIS PC, for a watch's sound (block 35, section 5): this window's
        own game session open - the test the drop alerts use (``_game_runs_here``; block 36, section
        2).  The session opens when the game's block ticks here and closes when the game's process is
        gone or the block has not ticked for 30 s, kept every second by the sender - never the window's
        own reader, asked only when a screen asks, whose first look after a close took the closed game's
        frozen block for a live one (the check of cef1e4f, Finding 2: a watch sounded 7 min 48 s after
        the game closed).  DEDICATED-PC, where the game never runs, has no session: "elsewhere"."""
        return self._game_runs_here()

    def from_the_game(self) -> Any:
        """The game's own position on this PC, or None when it is not running here."""
        from .maps import mumble

        try:
            if self._mumble is None:
                self._mumble = mumble.Reader()
            return self._mumble.look()
        except Exception as exc:  # noqa: BLE001 - a position is never a crash
            self.log.debug("could not read the game's own position: %s", exc)
            return None

    def account_skipped_for_want_of_a_key(self) -> bool:
        """Whether the recorder's last account read was skipped because no key is set."""
        from .market import read_health

        try:
            jobs = (read_health(self.settings) or {}).get("jobs") or {}
            last = (jobs.get("account") or {}).get("last") or {}
        except Exception:  # noqa: BLE001 - a clause is never a crash
            return False
        return "no API key" in str(last.get("error") or "")

    def position_problem(self) -> str:
        """"the position file was unreadable; last good 01:34", or ""."""
        from .maps import position

        try:
            return position.read_latest_said(self._position_state())[1]
        except Exception:  # noqa: BLE001 - a sentence is never a crash
            return ""

    def _position_state(self) -> str | Path:
        """Whose position file: this PC's own, or on a viewer whose port a recorder
        here holds, the one DEDICATED-PC published."""
        if not self.viewer or (self._listener is not None and self._listener.listening):
            return self.settings.storage.state_directory
        from .viewer import read_root

        return read_root(self.settings) / "state"

    def map_icons(self) -> Any:
        """The game's own map icons on this machine, read once and kept."""
        from .sources.map_icons import Icons
        from .viewer import read_root

        with self.lock:
            found = getattr(self, "_icons", None)
        if found is None:
            try:
                found = Icons.load(read_root(self.settings) / "reference"
                                   if self.viewer else self.settings.reference.directory)
            except Exception as exc:  # noqa: BLE001 - an icon is never a crash
                self.log.debug("could not read the map icons: %s", exc)
                found = Icons()
            with self.lock:
                self._icons = found
        return found

    def map_icon(self, key: str) -> bytes:
        """One icon's bytes, or empty when this machine has not loaded them."""
        from .sources.map_icons import bytes_of

        row = self.map_icons().rows.get(str(key or ""))
        return bytes_of(row) if row else b""

    def position_source_words(self) -> str:
        """On a viewer, which position it is showing."""
        if self._listener is not None and self._listener.listening:
            return "heard on this PC: this window listens for Black Box itself"
        from .viewer import published_at, source_machine

        last = published_at(self.settings)
        return (f"as {source_machine(self.settings)} published it" + (f" at {last}" if last else "")
                + "; the position feed's port on this PC is held by a recorder")

    def start_listening(self) -> None:
        """A viewer with no recorder on its PC listens for the position itself, so on
        the PC he plays on the map follows him with no network hop."""
        from .maps.position import Listener

        listener = Listener(self.settings.storage.state_directory, logger=self.log, share_port=False)
        if listener.start():
            self._listener = listener
            self.log.info("viewer listening for the position on udp/%d", listener.port)
        else:
            listener.stop()                  # a recorder on this PC has it; read what it published
            self.log.info("viewer reads the published position: udp/%d is held here", listener.port)

    def position_payload(self, found: Any, now: _dt.datetime) -> dict[str, Any]:
        from .screens import map as screen

        from .maps import maps_on_disk

        position = self.position()
        maps = maps_on_disk(str(self.settings.reference.directory))
        card = screen.position_card(position, found, now, on_map=_name_of(maps, position),
                                    problem=self.position_problem())
        return self._said_where_from(self._nothing_live(card, position, now), position)

    def _nothing_live(self, card: dict[str, Any], position: Any, now: _dt.datetime) -> dict[str, Any]:
        """On the PC he plays on, with the game shut and the packets stopped, the card
        says exactly that rather than "last seen at 21:04" (block 4, section 2)."""
        from .screens import map as screen
        from .maps.position import GONE_SECONDS

        if position is not None and getattr(position, "source", ""):
            return card                                  # the game is talking to us
        if self._mumble is None:
            return card                                  # nothing has ever looked for a game here
        old = position is None
        if position is not None:
            seconds = position.seconds_since(now)
            old = seconds is not None and seconds >= GONE_SECONDS
        if old:
            card["line"] = screen.nothing_live(getattr(position, "arrived_at", "") if position else "")
        return card

    def _said_where_from(self, card: dict[str, Any], position: Any = None) -> dict[str, Any]:
        """The note under the position line: where that line came from.

        A line the game gave us says so (block 5, section 4): the note used to go
        on saying the window was listening for Black Box's packets even while the
        line above it read "from this PC's game".  Otherwise it is the packets, and
        on a viewer it says whether they were heard here or published.
        """
        from .screens.map import FROM_THE_GAME_SOURCE

        if position is not None and getattr(position, "source", ""):
            card["source"] = FROM_THE_GAME_SOURCE
            return card
        if self.viewer:
            card["source"] = self.position_source_words()
        return card

    def timed_on(self, found: Any, now: _dt.datetime) -> list[dict[str, Any]]:
        """The timed things that start on this map, soonest first."""
        from .maps.timed import timed_on

        try:
            return timed_on(self.settings.reference.directory, found, now)
        except Exception as exc:  # noqa: BLE001 - a card is never a crash
            self.log.debug("could not read the schedule for the map: %s", exc)
            return []

    def wvw(self) -> Any:
        """The WvW feed, made once and shared by the panel and the window."""
        with self.lock:
            made = getattr(self, "_wvw", None)
            if made is None:
                from .maps.timed import WvwFeed

                made = WvwFeed(self.settings, logger=self.log)
                self._wvw = made
        return made

    def my_world(self) -> int | None:
        """His world id, off the account record the recorder keeps."""
        graph, _ = self.snapshot()
        account = getattr(graph, "account", None) if graph is not None else None
        record = getattr(account, "account_record", None) or {}
        try:
            return int(record.get("world")) if record.get("world") is not None else None
        except (TypeError, ValueError):
            return None

    def wvw_on(self, found: Any, now: _dt.datetime) -> list[dict[str, Any]] | None:
        """The WvW objectives, or None on a map that is not one of theirs.

        Nothing is asked of the match feed unless a WvW map is on the screen.
        """
        from .maps.timed import is_wvw

        if found is None or not is_wvw(found.id):
            return None
        try:
            return self.wvw().rows_for(found, self.my_world(), now)
        except Exception as exc:  # noqa: BLE001
            self.log.debug("could not read the WvW match: %s", exc)
            return []

    def map_pin(self) -> dict[str, Any] | None:
        """The one pin, kept so the panel and the window agree."""
        from .maps import pin

        try:
            return pin.read(self.settings.storage.state_directory)
        except Exception as exc:  # noqa: BLE001 - a pin is never a crash
            self.log.debug("could not read the pin: %s", exc)
            return None

    def set_map_pin(self, body: Mapping[str, Any]) -> dict[str, Any]:
        """Put the pin on the waypoint a chip names, or take it away.

        One at a time: writing a new one is what moves it, and there is no
        second place for it to be.
        """
        from .maps import maps_on_disk, pin

        if body.get("clear"):
            pin.write(self.settings.storage.state_directory, None)
            return {"ok": True, "pin": None}
        code = str(body.get("chat_link") or "").strip()
        made = pin.make(maps_on_disk(str(self.settings.reference.directory)), code,
                        came_from=str(body.get("from") or ""))
        if made is None:
            # A chip whose code is on no map this PC knows: the pin is left
            # exactly where it was, and the answer says why.
            return {"ok": False, "problem": f"no waypoint on record carries {code}"}
        pin.write(self.settings.storage.state_directory, made)
        return {"ok": True, "pin": made}

    def tiles(self) -> Any:
        """The map tiles kept on this PC, made once and shared.

        One cache for the whole window: the panel and the map window draw the
        same picture, and a tile fetched for one is on disk for the other.
        """
        with self.lock:
            made = getattr(self, "_tiles", None)
            if made is None:
                from .maps.tiles import TileCache

                made = TileCache(self.settings, logger=self.log)
                self._tiles = made
        return made

    def reservations(self) -> Any:
        """Who is holding what, for the Item screen's committed-and-free.

        Only if the plans are already worked out: opening an item must not wait
        on a cost walk of every project.  When they are not, the screen says so
        rather than showing a zero that would make a sale look safe.
        """
        with self.lock:
            built = self._plans if self._plans_fresh() else None
        return (built or {}).get("reservations")

    def reservations_or_the_last(self) -> tuple[Any, bool]:
        """What his projects have claimed: the plans in hand, or - while they are
        being worked out again - the last claims worked out, and whether these are
        those older ones.

        A rebuild takes about half a minute after a prices or account reload, and
        for that half minute nothing had claimed anything, so a safe-to-sell count
        was everything he holds: 1,727 Globs of Ectoplasm where 1,204 were free,
        at 06:23 on 18 September.  A count with that name must never be the
        unreserved one (block 7, section 4).
        """
        with self.lock:
            built, last = (self._plans if self._plans_fresh() else None), self._last_reservations
        found = (built or {}).get("reservations")
        if found is not None:
            return found, False
        return last, last is not None

    def plans_ready(self) -> dict[str, Any] | None:
        """The plans, if they are already built; never the minute of building them.

        What the Command Center asks before it draws: the panels that do not
        need a plan go out at once, and the one that does says it is reading.
        """
        graph, _ = self.snapshot()
        store = self.project_store()
        with self.lock:
            if self._plans_fresh(self._mark_of(graph, store)):
                return {**self._plans, "store": store}
        return None

    def plans_for_the_box(self) -> dict[str, Any] | None:
        """The plans the Appointments box and the overlay's "Next" are drawn from: the ones in hand, or - while they
        are worked out again after a prices or account reload, or after a read that dropped them - the last ones
        worked out, swapped for the new ones in one step when those land.  None only before the first work-out
        after a start: then the box says its "Plans being read" words.

        His 191 (1 Oct 20:47, block 41 section 1b): the viewing window reloads prices every five minutes and works
        the plans out again after each; for those seconds the box had no plan rows, its first row became his pin,
        and the overlay's "Next" flipped to another activity on another map - "when i go to the point it tells me
        to go it switches to another activity on another map"."""
        fresh = self.plans_ready()
        if fresh is not None:
            return fresh
        store = self.project_store()
        with self.lock:
            last = self._last_plans
        return None if last is None else {**last, "store": store}

    def _mark_of(self, graph: Graph, store: Any) -> tuple[Any, ...]:
        """What a plan is built from: the projects file, the item data, the prices,
        what he holds and his own recipes.  When none of those has moved, neither
        has any plan, and walking every cost tree again costs a minute he watches.

        Never the time of the window's last reload (step 6, block 6, section 1):
        the window reloads a part at a time now, and keying on the reload threw
        every plan away when a health file or a series bucket had landed - which
        nothing on a plan rests on.
        """
        try:
            stamp = self.projects_path.stat().st_mtime_ns
        except OSError:
            stamp = 0
        account_at = getattr(getattr(graph, "account", None), "account_at", "") or ""
        # ...and what he holds, by its read's own time: this PC's own read is in no mark of the archive's (block 53,
        # section 3).
        holdings_at = getattr(getattr(graph, "account", None), "holdings_at", "") or ""
        return (stamp, self.plan_data_mark(), len(store), account_at, holdings_at)

    def everywhere(self, graph: Any = None) -> Any:
        """The one lookup over every source on disk (block 11, section 1).

        Built once per read of the reference and kept until the reference is read
        again (forget_what_the_reference_data_fed) or his own recipes change: it
        asks only the reference, its places and curated tables - which a prices or
        account reload hands the new graph unchanged - and his recipes.  Until block
        22 (section 2b) it went with every graph, so each prices sweep, every five
        minutes, sent the next plan back to the item pages it had read.
        """
        from .everywhere import Everywhere

        if graph is None:
            graph, _ = self.snapshot()

        def kept() -> Any:
            with self.lock:
                found = getattr(self, "_everywhere", None)
                reference = getattr(graph, "reference", None)
                if found is not None and (found.graph is graph or (
                        reference is not None and getattr(found.graph, "reference", None) is reference)):
                    return found
            return None

        found = kept()
        if found is not None:
            return found
        # One build at a time (block 58, section 5): the door's warm-up works the parking spots' own items out beside
        # the plans' build, and both ask for the one lookup - the second waits for the first's, never builds its own.
        with self.__dict__.setdefault("_everywhere_building", threading.Lock()):
            found = kept()
            if found is not None:
                return found
            made = Everywhere(reference_dir=self.settings.reference.directory,
                              state_dir=self.settings.storage.state_directory, graph=graph,
                              data=self.requirements(), achievements=self.achievements(),
                              curated=getattr(graph, "curated", None),
                              recipes=getattr(graph, "yours", None),
                              account=getattr(graph, "account", None))
            with self.lock:
                self._everywhere = made
        return made

    def plan_data_mark(self) -> str:
        """The marks of the parts a plan is built from, as one word."""
        with self.lock:
            held = dict(self._marks or {})
        return "|".join(str(held.get(kind) or "") for kind in PLAN_MARKS)

    #: How long the last plan build actually took, so the screen can say it
    #: rather than guess.  Kept on disk as well as in memory: the first look
    #: after the window opens is the slow one, and that is exactly when he wants
    #: to know how long it will be.
    def plan_seconds(self) -> float | None:
        with self.lock:
            found = getattr(self, "_plan_seconds", None)
        if found is not None:
            return float(found)
        try:
            raw = json.loads(state_path(self.settings, "window", "plan-seconds.json")
                             .read_text(encoding="utf-8"))
            return float(raw.get("seconds")) if raw.get("seconds") else None
        except (OSError, ValueError, TypeError):
            return None

    def _remember_plan_seconds(self, seconds: float) -> None:
        with self.lock:
            self._plan_seconds = float(seconds)
        try:
            path = state_path(self.settings, "window", "plan-seconds.json")
            path.parent.mkdir(parents=True, exist_ok=True)
            measured = _dt.datetime.now(tz=_dt.timezone.utc).isoformat()
            path.write_text(json.dumps({"seconds": round(float(seconds), 1),
                                        "measured_at": measured}), encoding="utf-8")
        except OSError:                              # a remembered figure is a courtesy
            pass

    def building_plans(self) -> tuple[bool, str]:
        """Whether a plan build is running, and which project it is on."""
        with self.lock:
            return bool(getattr(self, "_building_plans", False)), str(getattr(self, "_building_now", ""))

    def build_plans_later(self, *, again: bool = False) -> None:
        """Start working the plans out behind the screen, once at a time.

        ``again``: data a plan rests on has landed.  While a build runs, exactly one
        more follows it, however many sweeps land meanwhile - never a second build
        beside it (block 22, section 3a)."""
        with self.lock:
            if getattr(self, "_building_plans", False):
                if again:
                    self._plans_again = True
                return
            self._building_plans = True
            self._plans_again = False
        threading.Thread(target=self._run_plan_build, name="compass-plans", daemon=True).start()

    def _run_plan_build(self) -> None:
        def reading(name: str) -> None:
            with self.lock:
                self._building_now = str(name)

        try:
            while not self._stop.is_set():
                started = time.monotonic()
                try:
                    _, built = self._build_plans(on_project=reading)
                    if built:
                        self._remember_plan_seconds(time.monotonic() - started)
                        # Said, so a build is counted (block 26, section 4): they ran after
                        # every prices sweep and nothing in the log said so.
                        self.log.info("the plans worked out again in %.1f s", time.monotonic() - started)
                except Exception as exc:                 # noqa: BLE001 - the screen says it, not a crash
                    self.log.warning("the plans could not be worked out: %s", exc, exc_info=True)
                    return
                with self.lock:
                    if not getattr(self, "_plans_again", False):
                        # Under the lock a landing asks for one more under: none is lost.
                        self._building_plans = False
                        return
                    self._plans_again = False
        finally:
            with self.lock:
                self._building_plans = False
                self._building_now = ""

    def _plans_fresh(self, mark: tuple[Any, ...] | None = None) -> bool:
        """Under ``self.lock``: the kept plans were worked out on this mark and on
        everything that has landed since (block 22, section 3)."""
        return (self._plans is not None and (mark is None or self._plans_mark == mark)
                and int(getattr(self, "_plans_for", 0)) == int(getattr(self, "_plans_wanted", 0)))

    def plans_are_stale(self) -> None:
        """Data a plan rests on landed - prices, what he holds, a recipe, his projects,
        rates worked out (block 22, section 3a).  The kept plans are not thrown away:
        they are served with their time until the new ones land, and one build starts
        behind the screen, or one more after the one running."""
        with self.lock:
            self._plans_wanted = int(getattr(self, "_plans_wanted", 0)) + 1
            wanted = self._plans is not None or bool(getattr(self, "_building_plans", False))
        if wanted:
            self.build_plans_later(again=True)

    def plans(self, on_project: Any = None) -> dict[str, Any]:
        """Every project's plan, worked out once and kept until something changes.

        A plan walks the cost tree, which takes seconds, so it is not rebuilt for
        every request.  When something a plan rests on lands, the kept plans are
        not thrown away (block 22, section 3): they are answered at once, with
        "again" saying when they were worked out, while one build behind the screen
        works them out again.  Only with none kept - or a project they do not hold,
        which would read "not one of your projects" - is the plan built at the ask.
        """
        graph, _ = self.snapshot()
        store = self.project_store()
        mark = self._mark_of(graph, store)
        with self.lock:
            kept = self._plans
            if self._plans_fresh(mark):
                return {**kept, "store": store}
            at = getattr(self, "_plans_at", None)
        if kept is not None and all(p.name in (kept.get("plans") or {}) for p in store.active):
            self.build_plans_later()
            return {**kept, "store": store, "again": at}
        return self._build_plans(on_project)[0]

    def _build_plans(self, on_project: Any = None) -> tuple[dict[str, Any], bool]:
        """Work the plans out, and whether this call did: an ask that waited on the
        engine for a build in progress takes that build's plans instead of starting
        its own (block 22, section 3c; two tabs, or a tab and a retry, each built)."""
        # Say a plan build is waiting before asking for the engine, so a currency
        # pricing walk that holds it steps aside at its next currency.  On 16
        # September a fresh window's Projects tab waited 200 and 300 seconds
        # behind that walk against 26 to 46 otherwise.
        with self._engine_for_a_plan():
            graph, _ = self.snapshot()
            store = self.project_store()
            mark = self._mark_of(graph, store)
            with self.lock:
                wanted = int(getattr(self, "_plans_wanted", 0))
                if self._plans_fresh(mark):
                    return {**self._plans, "store": store}, False
            earned = EarnedTable.load(self.settings.storage.state_directory)
            already_done = {p.name for p in store.finished}
            from .graph.loaders import prices_read, spent_prices

            # Which prices the plans spend, kept with them: a new sweep rebuilds them
            # only when one of these moved (block 26, section 4).
            with prices_read() as read:
                plans, reservations = plan_all(store, graph=graph, earned=earned,
                                               everywhere=self.everywhere(graph),
                                               forged=forged_at(self.settings.storage.state_directory),
                                               data=self.requirements(), achievements=self.achievements(),
                                               index=self.project_index(earned),
                                               acquisition_text=self.acquisition_text(),
                                               masteries=self.masteries(), events=self.events(),
                                               event_facts=self.event_facts(), seen=self.seen_today(),
                                               on_project=on_project)
            with self.lock:
                self._plans_spent = spent_prices(graph.market.prices, read)
                self._plans_built_at = time.monotonic()
        shared = project_overlaps(plans, reservations, owned=what_he_holds(self.graph))
        # A goal that turned out to be in the account is finished, and plan_all
        # has just said so; the file has to hear about it too - but only when
        # something actually became finished.  Saving every time changed the
        # file's timestamp, which is what the cache is keyed on, so the mark was
        # stale the moment it was written and every tab switch rebuilt the lot.
        if {p.name for p in store.finished} - already_done:
            store.save(self.settings.storage.state_directory)
            try:
                stamp = self.projects_path.stat().st_mtime_ns
            except OSError:
                pass
            mark = (stamp, mark[1], mark[2], mark[3])
            # ...and the window's own mark of the file, or the next refresh would
            # read this save as his projects having changed and drop the plans
            # again (step 6, block 6, section 1).
            with self.lock:
                if self._marks is not None:
                    self._marks["projects"] = self.marks()["projects"]
        built = {"plans": plans, "reservations": reservations, "overlaps": shared}
        with self.lock:
            self._plans, self._plans_mark = built, mark
            # What they were worked out on, and when: a landing since makes them stale.
            self._plans_for, self._plans_at = wanted, utc_now().isoformat()
            self._plans_built = int(getattr(self, "_plans_built", 0)) + 1
            # Kept past the next drop: while the plans are being worked out again,
            # these are what his projects had claimed, and a safe-to-sell count
            # stands on them rather than on nothing (section 4).
            self._last_reservations = reservations
            # ...and the plans themselves, for the Appointments box (block 41, section 1b).
            self._last_plans = built
        # What these routes pay in, worked out behind the screen.  Never in front
        # of it: the plan is shown with the rates it has and their age, and when
        # fresher ones land the cache is dropped so the next ask rebuilds on them.
        self._price_the_plans_later(graph, list(plans.values()))
        return {**built, "store": store}, True

    def prices_behind_the_plans(self, graph: Graph, plans: Mapping[str, Any]) -> str:
        """When the oldest price behind these plans' money was taken.

        Gold prices and currency rates together: a figure is only as fresh as
        the oldest thing under it, and that is the age the screens show.
        """
        try:
            return prices_behind_the_rates(graph, currencies_a_plan_pays_in(plans.values(), graph))
        except Exception:                            # noqa: BLE001 - an age is never a failure
            return graph.market.prices_at or ""

    def pricing_now(self) -> bool:
        """Whether a currency the plans spend is being worked out this minute."""
        with self.lock:
            return bool(getattr(self, "_pricing_plans", False))

    def _price_the_plans_later(self, graph: Graph, plans: list[Any], *, now_asked: bool = False) -> None:
        """Work out what these plans pay in, in the background, once at a time - only
        the currencies whose spent prices MOVED, at most once an hour, at once when he
        opens the Projects screen (``now_asked``; block 26, section 4).

        Every rate it checks and finds unmoved is written down as checked against the
        prices in hand (block 53, section 1(a)), so "prices from" names the newest prices
        the plans' figures agree with - on the phone, which never opens the screen, as in
        the window - with no walk.  Saved with the rates at once: a compare, no walk."""
        rates = graph.currency_rates
        first_run = rates is None or not rates.rates
        wanted = currencies_a_plan_pays_in(plans, graph)
        if not first_run and note_the_checked(graph, wanted):
            try:
                rates.save(rates_path(self.settings))
            except Exception as exc:                 # noqa: BLE001 - the stamp in memory stands
                self.log.warning("the rates checked against the prices could not be saved: %s", exc)
        if not first_run and not stale_currencies(graph, wanted, now_asked=now_asked):
            return
        with self.lock:
            if getattr(self, "_pricing_plans", False):
                return
            self._pricing_plans = True
        threading.Thread(target=self._run_plan_pricing, args=(graph, plans, now_asked),
                         name="compass-plan-rates", daemon=True).start()

    #: The plans are built again for a new sweep at most this often behind the screen:
    #: when a price they spend moved; at once when he opens the Projects screen.
    PLANS_AGAIN_SECONDS = 3600.0

    def plans_prices_moved(self, *, now_asked: bool = False) -> bool:
        """A new prices sweep landed: the plans are built again only when a price they
        spent moved - and, behind the screen, when their last build was an hour ago or
        more (block 26, section 4).  They were built again after every sweep, twelve
        times an hour, on no screen.  True when a build was started."""
        from .graph.loaders import prices_moved

        with self.lock:
            graph, spent = self.graph, getattr(self, "_plans_spent", None)
            built_at = getattr(self, "_plans_built_at", None)
            kept = self._plans is not None or bool(getattr(self, "_building_plans", False))
        if graph is None or not kept:
            return False
        if spent is not None and not prices_moved(spent, graph.market.prices):
            return False
        if not now_asked and built_at is not None and time.monotonic() - built_at < self.PLANS_AGAIN_SECONDS:
            return False
        self.plans_are_stale()
        return True

    def check_the_plans_now(self) -> None:
        """He opened the Projects screen (block 26, section 4): the prices the plans and
        their currencies spend are looked at now, with no hour between."""
        if not self.plans_prices_moved(now_asked=True):
            with self.lock:
                built = self._plans
                graph = self.graph
            if built and graph is not None:
                self._price_the_plans_later(graph, list(built["plans"].values()), now_asked=True)

    @contextmanager
    def _engine_for_a_plan(self) -> Any:
        """The engine, for a plan build that goes ahead of a pricing walk behind the screen."""
        with self.lock:
            self._plans_waiting += 1
        try:
            self._engine_lock.acquire()
        finally:
            with self.lock:
                self._plans_waiting -= 1
        try:
            yield
        finally:
            self._engine_lock.release()
            self._plan_done.set()

    def _step_aside_for_a_plan(self) -> None:
        """Called by the pricing walk between two currencies, holding the engine.

        When a plan build is waiting, the engine is handed over and taken back
        once that build has finished: the tab he is looking at goes first, and
        the walk behind the screen carries on after it.
        """
        with self.lock:
            if not self._plans_waiting:
                return
        self._plan_done.clear()
        self._engine_lock.release()
        try:
            self._plan_done.wait(timeout=600)
        finally:
            self._engine_lock.acquire()

    def _run_plan_pricing(self, graph: Graph, plans: list[Any], now_asked: bool = False) -> None:
        started = time.monotonic()

        def figures() -> dict[int, Any]:
            rates = graph.currency_rates
            return {cid: [(r.amount, r.spent, r.value) for r in rate.rungs]
                    for cid, rate in ((rates.rates if rates is not None else {}) or {}).items()}

        try:
            before = figures()
            # Under the same lock as every other walk: pricing a currency walks
            # a value route, which goes through the same one SQLite connection.
            with self._engine_lock:
                worked, did = price_what_the_plans_spend(self.settings, graph, plans,
                                                         between=self._step_aside_for_a_plan,
                                                         now_asked=now_asked)
            if did:
                names = ", ".join(sorted(graph.reference.currencies.get(c, str(c)) for c in worked))
                changed = sorted(cid for cid in worked if figures().get(cid) != before.get(cid))
                self.log.info("plan currency rates worked out currencies=%d (%s) seconds=%.1f changed=%d",
                              len(worked), names[:300], time.monotonic() - started, len(changed))
                # The plans were built on the old rates: worked out again on the new
                # ones behind the screen, the kept ones served meanwhile - only when a
                # rate changed (block 26, section 4).  And today's wallet-currency rows on
                # the Drops tab are worth the new rates at once (block 33, section 3b).
                if changed:
                    self.plans_are_stale()
                    self.reprice_today_if_the_values_moved()
        except Exception as exc:                     # noqa: BLE001 - an old rate beats none
            self.log.warning("plan currency rates could not be worked out: %s", exc)
        finally:
            with self.lock:
                self._pricing_plans = False

    # -- reading the account on demand --------------------------------------

    def account_read(self, now: _dt.datetime) -> dict[str, Any]:
        """How old the account read is, and the Projects screen's account line beside the Refresh control: which PC
        read what the plans stand on and when, the game's own delay, and the next read when one is due (block 53,
        sections 3 and 5) - "your account as read on CHINO-DESKTOP at 22:41; the game's API is up to about five
        minutes behind the game, and the bank and material storage can take longer; next read at 22:51" (block 55,
        section 2)."""
        graph = self.graph
        account = getattr(graph, "account", None) if graph is not None else None
        if account is None or not account.holdings_at:
            return {"age": "not recorded", "read_at": None, "note": ACCOUNT_FLOOR, "read_on": "",
                    "line": f"{ACCOUNT_NOT_READ}; {ACCOUNT_FLOOR}"}
        ages = account.ages(now)
        minutes = [m for m in (ages.get("holdings_minutes"), ages.get("account_minutes")) if m is not None]
        read_on, published = self.who_read_the_account(account)
        line = ACCOUNT_LINE.format(pc=read_on, clock=_hhmm(account.holdings_at))
        if published:
            line += ACCOUNT_PUBLISHED.format(clock=published)
        line += f"; {ACCOUNT_FLOOR}"
        coming = self.next_account_read(account, now)
        if coming is not None:
            line += f"; {ACCOUNT_NEXT.format(clock=_hhmm(coming.isoformat()))}"
        # The older of the two, so the age never says fresher than it is.
        return {"age": _age_text(max(minutes) if minutes else None),
                "read_at": account.holdings_at, "note": ACCOUNT_FLOOR, "read_on": read_on, "line": line,
                "own": bool(account.holdings_own), "next_at": coming.isoformat() if coming is not None else None}

    def who_read_the_account(self, account: Any) -> tuple[str, str]:
        """(the PC that took the read of what he holds the plans stand on, "HH:MM" it was published or "") - this PC
        for its own read and on the recording PC; the recording PC, with the time the archive was last published, for
        a read a viewer took from the mirror (block 53, section 3)."""
        from .processes import machine_name

        if account.holdings_own or not self.viewer:
            return (account.holdings_read_on or machine_name()).upper(), ""
        from .viewer import _clock, published, source_machine

        pc = (account.holdings_read_on or source_machine(self.settings)).upper()
        part = ((published(self.settings).get("parts") or {}).get("archive") or {})
        at = str(part.get("published_at") or "")
        read = str(account.holdings_at or "")
        return pc, (_clock(at) if at and _parsed(at) is not None and _parsed(read) is not None
                    and _parsed(at) >= _parsed(read) else "")

    def next_account_read(self, account: Any, now: _dt.datetime) -> _dt.datetime | None:
        """When the next read of what he holds is due, or None when none is: this PC's own next read while a cycle
        of its own runs, the recording PC's next ten-minute read when that is still to come - the earlier of the two
        (block 53, section 5)."""
        coming: list[_dt.datetime] = []
        reads = getattr(self, "own_reads", None)
        if reads is not None:
            try:
                mine = reads.next_at(now)
            except Exception:                        # noqa: BLE001 - a time on a line is never a failure
                mine = None
            if mine is not None:
                coming.append(mine)
        every = float(getattr(getattr(self.settings, "market", None), "holdings_interval_minutes", 10.0) or 10.0)
        last = self.published_read()[0] if self.viewer else _parsed(str(account.holdings_at or ""))
        if last is not None and last + _dt.timedelta(minutes=every) > now:
            coming.append(last + _dt.timedelta(minutes=every))
        return min(coming) if coming else None

    def published_read(self) -> tuple[_dt.datetime | None, bool]:
        """When the newest read of what he holds in the archive this PC reads was taken (the recorder's, published,
        on a viewer), by its file's own name, and whether the NAS answers (block 53, section 4)."""
        from .account import snapshot_time
        from .viewer import mirror_answers

        answering = mirror_answers(self.settings)
        if self.viewer and not self.reads_copy and not answering:
            return None, False
        latest = _latest_complete(Path(self.settings.storage.directory) / "market" / "holdings")
        return (snapshot_time(latest) if latest is not None else None), answering

    def client(self) -> GW2Client:
        """The one API client the window uses, built when something first asks."""
        with self.lock:
            if getattr(self, "_client", None) is None:
                self._client = GW2Client.from_settings(self.settings)
            return self._client                      # type: ignore[return-value]

    def read_account_now(self) -> dict[str, Any]:
        """Read the account from the game now, on THIS PC, rather than waiting for the next read.

        Every holdings area and the wallet: the same fast cycle the recorder
        runs every ten minutes, in the same shape, so nothing downstream can
        tell who asked.  The game's API updates bags and the bank about every
        five minutes, so this is as fresh as the game will say - pressing it
        twice in a minute reads the same answer twice.

        On any PC whose settings hold a key (block 53, section 2; his "I HAVE THE
        API ENTERED INTO COMPASS ALREADY ON EVERY PC" of 7 October): on the
        recording PC into the archive, as before; on a PC that only views into
        its own store (state/own-reads/<PC>, through this PC's own reader, so it
        never reads beside its own cycle), and the plans are built again from it
        at once.  A viewer's press answered "this PC has no API key; the account
        is read on DEDICATED-PC" before it looked at the key.

        One at a time: two presses do not fetch twice.
        """
        client = self.client()
        if not (client.has_key or (getattr(self.settings, "api_key", None) or "").strip()):
            return {"ok": False, "problem": NO_KEY_HERE}
        if self.viewer:
            return self._read_own_account_now()
        with self._account_lock:
            started = time.monotonic()
            now = utc_now()
            run_id = new_request_id()
            archive = Path(self.settings.storage.directory) / "market"
            problems: list[str] = []
            try:
                characters = fetch_characters(client)
            except Exception as exc:  # noqa: BLE001 - each area is recorded as read or not
                characters, _ = None, problems.append(f"characters: {exc}")
            rows, trouble = fetch_holdings(client, characters=characters)
            problems.extend(trouble)
            account_rows, more = fetch_account_rows(client, characters=characters, areas=FAST_AREAS)
            problems.extend(more)
            from .processes import machine_name

            header = {"tool": "compass", "kind": "holdings", "scope": "holdings", "request_id": run_id,
                      "started_at": now.isoformat(), "asked_by": "the Refresh control on the Projects screen",
                      # Which PC read it (block 53, section 3): the account line names it.
                      "machine": machine_name()}
            for kind, written in (("holdings", rows), ("account", account_rows)):
                writer = SnapshotWriter.start(archive, kind, run_id, now,
                                              compress=self.settings.market.compress)
                writer.write_header({**header, "kind": kind})
                writer.write_rows(written)
                writer.finish({"records": len(written), "problems": problems,
                               "finished_at": _dt.datetime.now(tz=_dt.timezone.utc).isoformat()})
            account = AccountState.for_this_pc(self.settings)
            with self._engine_lock:                  # never while a plan is being walked
                with self.lock:
                    if self.graph is not None:
                        self.graph.account_changed(account)
                    self._plans = None
                    if self._marks is not None:
                        fresh = self.marks()
                        for kind in ("holdings", "account"):
                            self._marks[kind] = fresh[kind]
            seconds = time.monotonic() - started
            self.log.info("account read on demand seconds=%.1f rows=%d problems=%d",
                          seconds, len(rows) + len(account_rows), len(problems))
            answer = self.account_read(_dt.datetime.now(tz=_dt.timezone.utc))
            answer.update({"ok": True, "seconds": round(seconds, 1), "problems": problems})
            return answer

    def _read_own_account_now(self) -> dict[str, Any]:
        """The Refresh control on a PC that only views (block 53, section 2): this PC's own reader reads every
        holdings area and the wallet into this PC's own store, in the recorder's shape; the plans are built again
        from it as it lands (``_own_read_landed``)."""
        from .own_reads import PRESSED

        reader = self.own_reader()
        with self._account_lock:
            started = time.monotonic()
            said = reader.read_now(PRESSED)
            seconds = time.monotonic() - started
            if not said.get("ok"):
                self.log.info("this PC's own account read on demand failed seconds=%.1f: %s", seconds,
                              said.get("reason"))
                return {"ok": False, "problem": str(said.get("reason") or "the account could not be read")}
            self.log.info("this PC's own account read on demand seconds=%.1f", seconds)
            answer = self.account_read(_dt.datetime.now(tz=_dt.timezone.utc))
            reason = str(said.get("reason") or "")
            answer.update({"ok": True, "seconds": round(seconds, 1), "problems": [reason] if reason else []})
            return answer

    # -- what changed -------------------------------------------------------

    @property
    def manual_path(self) -> Path:
        return state_path(self.settings, "ledger", "manual.jsonl")

    @property
    def holdbacks_path(self) -> Path:
        return state_path(self.settings, "ledger", "holdbacks.json")

    def holdbacks(self) -> dict[str, dict[str, Any]]:
        from . import records

        path = self.holdbacks_path
        if not path.is_file():
            return {}
        data = records.read_payload(path, "holdbacks")
        records.note_loaded(path, data, "holdbacks")
        return {key: row for key, row in data.items()
                if isinstance(row, dict) and key not in ("what", "written_at", records.REMOVED)}

    def set_holdback(self, item_id: int, units: int, note: str) -> dict[str, Any]:
        from . import records

        data = self.holdbacks()
        before = set(data)
        if units <= 0:
            data.pop(str(int(item_id)), None)
        else:
            data[str(int(item_id))] = {"units": int(units), "note": note, "set_at": _dt.datetime.now(tz=_dt.timezone.utc).isoformat()}
        records.save_merged(self.holdbacks_path, data, kind="holdbacks", settings=self.settings, log=self.log,
                            before=before)
        return data.get(str(int(item_id)), {"units": 0, "note": ""})

    # -- working out a route, off the request thread --------------------------

    def getmore(self, item_id: int, quantity: int) -> dict[str, Any]:
        """The Get more tab.  The cost engine walks a deep tree and takes seconds to
        minutes, so the answer is worked out on one worker thread and the page is told
        "working" until the first one lands.  One walk at a time: it keeps a running
        ledger on the graph and two at once would tread on each other.

        An answer outlives the data it was worked out from.  The resident data reloads
        whenever the recorder writes a snapshot, about every 5 minutes, and a walk can
        take longer than that - measured at 136 s for an item whose roads pay in a
        currency.  Keyed to the data version, such an answer would be stale the moment
        it landed and the tab would never show anything.  The last answer is served
        with how old it is while a fresh one is worked out behind it.
        """
        key = (int(item_id), int(quantity))
        version = self.loaded_at.isoformat() if self.loaded_at else ""
        with self._jobs_lock:
            done = self._jobs.get(key)
            running = key in self._jobs_running
            if done is not None and (done.get("version") == version or done.get("error")):
                return done
            if not running:
                self._jobs_running.add(key)
        if not running:
            threading.Thread(target=self._run_getmore, args=(key, version), name="compass-getmore", daemon=True).start()
        if done is not None:
            answer = dict(done)
            answer["working_on_newer"] = True        # shown as an age, never as a blank
            return answer
        return {"working": True, "quantity": int(quantity)}

    def _price_currencies(self, graph: Graph, only: set[int]) -> None:
        """What these currencies are worth, worked out from the prices this graph
        holds - on demand, when a route walk has shown it pays in them, never on a
        timer, and never the whole wallet when the road spends one thing.  Each
        figure is kept until a newer prices snapshot lands.  A failure here leaves
        the last saved figure in place with its age; it never stops the walk."""
        if not only:
            return
        started = time.monotonic()
        try:
            rates, worked_out = ensure_rates(self.settings, graph, only=only)
            if worked_out:
                names = ", ".join(sorted(graph.reference.currencies.get(cid, str(cid)) for cid in only))
                self.log.info("currency rates worked out on demand currencies=%d (%s) seconds=%.1f",
                              len(only), names, time.monotonic() - started)
        except Exception as exc:  # noqa: BLE001 - an old rate with its age beats no answer
            self.log.warning("currency rates could not be worked out: %s", exc)

    def _run_getmore(self, key: tuple[int, int], version: str) -> None:
        item_id, quantity = key
        started = time.monotonic()
        try:
            graph, _ = self.snapshot()
            item = graph.reference.items.get(item_id)
            if item is None:
                payload: dict[str, Any] = {"error": f"no item with id {item_id}"}
            else:
                with self._engine_lock:
                    payload = getmore_payload(graph, item, quantity, reference_dir=self.settings.reference.directory)
                    # Working out what a currency is worth walks a value route for it,
                    # so pricing all 79 costs a couple of minutes.  Only the ones this
                    # answer actually pays in are worked out, and only when their own
                    # figure is older than the prices in hand - on demand, by whoever
                    # needed it, and no further.
                    stale = stale_currencies(graph, currencies_paid_in(payload, graph))
                    if stale:
                        self._price_currencies(graph, stale)
                        payload = getmore_payload(graph, item, quantity,
                                                  reference_dir=self.settings.reference.directory)
                payload["seconds"] = round(time.monotonic() - started, 1)
                self.log.info("get more worked out item=%s qty=%s seconds=%.1f", item.name, quantity, time.monotonic() - started)
        except Exception as exc:  # noqa: BLE001 - the tab shows the message rather than spinning for ever
            self.log.warning("get more failed item=%s qty=%s error=%s", item_id, quantity, exc, exc_info=True)
            payload = {"error": str(exc)}
        payload["version"] = self.loaded_at.isoformat() if self.loaded_at else version
        payload["worked_out_at"] = _dt.datetime.now(tz=_dt.timezone.utc).isoformat()
        with self._jobs_lock:
            self._jobs[key] = payload
            self._jobs_running.discard(key)

    def _load_materials(self) -> set[int]:
        path = Path(self.settings.reference.directory) / "api-materials" / "materials.jsonl"
        if not path.is_file():
            return set()
        ids: set[int] = set()
        for row in read_rows(path):
            for raw in row.get("items") or ():
                try:
                    ids.add(int(raw))
                except (TypeError, ValueError):
                    continue
        return ids

    def marks(self) -> dict[str, str]:
        archive = Path(self.settings.storage.directory) / "market"
        out = {}
        for kind in ("prices", "listings", "listings-watch", "holdings", "account", "transactions", "exchange"):
            latest = _latest_complete(archive / kind)
            out[kind] = latest.name if latest else ""
        try:
            out["manual"] = str(self.manual_path.stat().st_mtime_ns) if self.manual_path.is_file() else ""
        except OSError:
            out["manual"] = ""
        # His own recipes, and anybody's disagreement with one.  A recipe saved
        # anywhere - here, or by the recorder when he confirms a forge it saw -
        # has to reach every plan, so it is one of the things that says "the data
        # you are holding is out of date".
        for name, path in (("recipes", RecipeBook.file(self.settings.storage.state_directory)),
                           ("disagreements", Disagreements.file(self.settings.storage.state_directory))):
            out[name] = self.owner_file_mark(path)
        # His projects, which a merge from the other PC lands in this file while
        # this is running (block 3).  What it reloads is the plans: the file
        # itself is read afresh on every request.
        out["projects"] = self.owner_file_mark(self.projects_path)
        # And the reference data, which the refresh job adopts while this is
        # running.  The manifest is rewritten on every adoption, so it is the one
        # thing that says "the item data you are holding is out of date" - without
        # it nothing here would notice until somebody restarted it.
        out["reference"] = self.reference_mark()
        return out

    def owner_file_mark(self, path: Path) -> str:
        """What one of his files says, never when it was written.

        Judged by content, the way the manifest is (block 6, section 1): every
        one of these files carries a ``written_at`` that moves on every save, and
        a program that saves one without changing a record used to read as "his
        projects have changed".  CHINO-DESKTOP logged "reloaded projects in 0.0 s"
        every minute of 18 September and rebuilt every plan behind it - 2.4
        seconds a time - while nothing of his had changed since 17 September
        18:18 (block 7, section 6).
        """
        try:
            if not path.is_file():
                return ""
            raw = shared.read_bytes(path)
        except OSError:
            return ""
        try:
            said = json.loads(raw)
        except ValueError:
            return hashlib.sha256(raw).hexdigest()   # a line file: its bytes are what it says
        if isinstance(said, dict):
            said.pop("written_at", None)
        return hashlib.sha256(json.dumps(said, sort_keys=True, separators=(",", ":"),
                                         default=str).encode("utf-8")).hexdigest()

    def reference_mark(self) -> str:
        """Which datasets the manifest names, and which copy of each.

        Read from the manifest's own words, never from its timestamp.  The
        refresh job rewrites the file whenever it has merely looked at a source
        ("last_checked"), and on the PC he plays on the copy of it is brought
        over with a new timestamp of its own; both used to read as "the item data
        has changed" and rebuilt the whole world for nothing.  A dataset actually
        adopted changes its file, its hash, its version or its adopted time, and
        any of those changes this (step 6, block 6, section 1).
        """
        manifest = Path(self.settings.reference.directory) / MANIFEST_FILENAME
        if not manifest.is_file():
            return ""
        try:
            said = json.loads(manifest.read_text(encoding="utf-8"))
            sources = said.get("sources") or {}
            named = "\n".join(
                "|".join(str((sources.get(name) or {}).get(field) or "")
                         for field in ("file", "content_hash", "upstream_version", "adopted_at", "bytes"))
                for name in sorted(sources))
        except (OSError, ValueError, AttributeError, TypeError):
            try:
                return str(manifest.stat().st_mtime_ns)   # unreadable: its time is all there is
            except OSError:
                return ""
        return hashlib.sha256(named.encode("utf-8")).hexdigest()

    @property
    def loaded(self) -> bool:
        return self.graph is not None and self.ledger is not None

    # -- loading ------------------------------------------------------------

    def load(self) -> None:
        started = time.monotonic()
        if self.viewer:
            from .viewer import published

            published(self.settings)                 # when it was published, kept for when the NAS stops
        marks = self.marks()
        self.stage = "reading item data and prices"
        graph = build_graph(self.settings)
        self._follow_the_exchange(graph)
        # The order books are not read here at all: the index of a snapshot is made
        # on the first lookup that walks it (block 7, section 2), so a window that
        # opens on the Command Center never pays for a book nobody asked about.
        self.stage = "reading your trades"
        ledger = Ledger.load(self.settings.storage.directory, self.manual_path, again=self.ledger)
        material_ids = self._load_materials()
        waiting = self.datasets_not_here_yet()
        with self.lock:
            self.graph, self.ledger = graph, ledger
            self.material_ids = material_ids
            self._marks = marks
            self.forget_what_the_reference_data_fed()
            self._waiting_for = waiting
            self.loaded_at = _dt.datetime.now(tz=_dt.timezone.utc)
            self.load_seconds = time.monotonic() - started
            self.stage = "ready"
            self.error = None
        self.log.info("window data loaded seconds=%.1f", self.load_seconds)
        with self._today_done:
            again = self._today is not None
        if again:
            # The reference read again (a game update): what each thing is, its name, its
            # recipes - the inputs of every verdict of today moved (block 29, section 3d).
            self.drops_today_stale("the reference read again")
        # The drops heard while the reference was not in, judged now, before any heard
        # after them: none is lost to the moment it lands (block 25, 1; block 29, 1).
        self._judge_what_was_heard_waiting()
        if waiting:
            self.log.info("waiting for %d dataset(s) the manifest names: %s",
                          len(waiting), ", ".join(waiting))
        if self.warms_up:
            self.warm_up()

    # -- the warm-up (block 22, section 2) ------------------------------------

    #: Set by the running window (start_background): every load - its first, and a
    #: reference reload - is followed by the warm-up.  A stand-in the tests build
    #: loads without one unless it asks.
    warms_up = False

    def warm_up(self) -> None:
        """Work out behind the screen, once the data is ready, what each tab's first
        visit used to pay at the click (list item 117): 34 s for Projects, 17 s for
        the Gem store, 7.5 s for the Command Center, 5 s for Drops on 24 September.
        One thread, one part after another, each under the lock it takes today and
        none holding a request: a click that comes first is answered as it always
        was.  A load while it runs warms again once it has finished - a reference
        reload drops what the reference fed."""
        with self.lock:
            self._warm_ups = int(getattr(self, "_warm_ups", 0)) + 1
            if getattr(self, "_warming", ""):
                self._warm_again = True
                return
            self._warming = "starting"
        threading.Thread(target=self._warm, name="compass-warm-up", daemon=True).start()

    def warming(self) -> str:
        """The part the warm-up is on, or "" when it is done."""
        with self.lock:
            return str(getattr(self, "_warming", "") or "")

    def _warm(self) -> None:
        parts = (("the first reads", self._warm_the_first_reads),
                 ("the plans' reference data", self._warm_the_plan_loaders),
                 ("the plans", self._warm_the_plans),
                 ("the gem store", lambda: self.gemstore_screen()),
                 ("the Drops tab", lambda: self.drops_screen()),
                 # The Diminishing returns tab: its records read once, behind the screen (block DR1).
                 ("the Diminishing returns tab", lambda: self.returns_screen()),
                 ("the flips", self._warm_the_flips))
        try:
            while True:
                for name, work in parts:
                    if self._stop.is_set():
                        return
                    with self.lock:
                        self._warming = name
                    started = time.monotonic()
                    try:
                        said = work()
                    except Exception as exc:  # noqa: BLE001 - a part not warmed is paid at its click, as before
                        self.log.warning("could not warm %s: %s", name, exc, exc_info=True)
                        continue
                    self.log.info("warmed %s in %.1f s%s", name, time.monotonic() - started,
                                  f" ({said})" if isinstance(said, str) and said else "")
                with self.lock:
                    again, self._warm_again = bool(getattr(self, "_warm_again", False)), False
                if not again:
                    return
        finally:
            with self.lock:
                self._warming = ""

    def _warm_the_first_reads(self) -> str:
        """What the page's first three reads stalled on at boot (block 22, 2a): the
        position (the MumbleLink reader, built on first use), the band and the
        heard poll (both judge today's drops), and the Command Center's stamps (its
        quiet line counts the gem store's changes, which works out the store's
        states).  The quiet line itself is not asked: asking it marks "looked"."""
        said = []
        for name, work in (("position", self.position), ("today's alerts", self.judge_today),
                           ("the gem store's states", self.store_view)):
            started = time.monotonic()
            work()
            said.append(f"{name} {time.monotonic() - started:.1f} s")
        return ", ".join(said)

    #: A part of the plans' reference data named in the warm-up's line when it took this
    #: long or more (block 27, section 2).
    WARM_PART_SECONDS = 1.0

    def _warm_the_plan_loaders(self) -> str:
        """Everything plans() reads before it plans, each kept once read - and the parts
        that took a second or more named in the warm-up's line, with what they waited on
        (block 27, section 2: the step took 588 to 747 s on DEDICATED-PC's windows and its
        line said only the total; the time was the 74,180 gw2.app item pages opened one
        by one, cold, while their one-file summary sat unread beside them)."""
        from .projects.walk import gw2app_summary_there

        graph, _ = self.snapshot()
        one_by_one = not gw2app_summary_there(self.settings.reference.directory)
        parts = (("the wiki's facts", self.requirements), ("the achievements", self.achievements),
                 ("the masteries", self.masteries), ("the acquisition words", self.acquisition_text),
                 ("the events", self.events), ("the events' facts", self.event_facts),
                 ("the projects' index" + (" (the gw2.app item pages read one by one: no summary of them on "
                                          "disk" + ("" if self.viewer else ", written now for the next start") + ")"
                                          if one_by_one else ""),
                  lambda: self.project_index(EarnedTable.load(self.settings.storage.state_directory))),
                 ("the one lookup", lambda: self.everywhere(graph)),
                 # What each parking spot alone gives, from the one lookup (block 57, section 4).
                 ("the parking spots' own items", self.spots_own), ("today's drops seen", self.seen_today))
        said = []
        for name, work in parts:
            started = time.monotonic()
            work()
            took = time.monotonic() - started
            if took >= self.WARM_PART_SECONDS:
                said.append(f"{name} {took:.1f} s")
        return ", ".join(said)

    def _warm_the_plans(self) -> str:
        """The plans, built by the one build behind the screen (build_plans_later),
        and the currencies they pay in priced after them: rates worked out for the
        first time drop the plans built on the old ones, so they are built once more."""
        if self.plans_ready() is not None:
            return "already worked out"
        builds = 0
        while builds < 2 and not self._stop.is_set():
            self.build_plans_later()
            builds += 1
            while (self.building_plans()[0] or self.pricing_now()) and not self._stop.wait(0.2):
                pass
            if self.plans_ready() is not None:
                break
        return "built twice: the currency rates landed after the first" if builds > 1 else ""

    def _warm_the_flips(self) -> str:
        """The Market's flips list and its slow option, on the thread its first visit
        would start, waited for here."""
        key = self.flips_key()
        with self.lock:
            fast, slow = getattr(self, "_flips_fast", None), getattr(self, "_flips_slow", None)
        if fast is not None and slow is not None and fast[0] == slow[0] == key:
            return "already worked out"
        self._start_flips(key)
        while bool(getattr(self, "_flips_running", False)) and not self._stop.wait(0.2):
            pass
        return ""

    #: Everything that is read once off the reference store and kept beside the
    #: resident data.  All of it is dropped when the reference data is read
    #: again: a dataset adopted while the window was open was invisible to it
    #: until somebody restarted it - maps-without-tiles reached the PC he plays
    #: on at 23:43:58 on 17 September and its map still answered "picture: None"
    #: at 23:48:25 (step 6, block 6, section 2).
    REFERENCE_CACHES: tuple[str, ...] = ("_achievements", "_requirements", "_masteries",
                                         "_acquisition_text", "_project_index", "_without_tiles",
                                         "_icons", "_events", "_skin_names", "_spots",
                                         "_event_facts",
                                         # The one lookup over every source on disk (block 11,
                                         # section 1): it reads the reference store, so it goes
                                         # when the store is read again.
                                         "_everywhere",
                                         # The items each parking spot alone gives (block 57, section 4): measured
                                         # by the one lookup, so it goes with it.
                                         "_spots_own",
                                         # The gem store's states and the tab's payload (block 13).
                                         "_store_view", "_store_payload",
                                         # The crafting and Mystic Forge recipes the Drops tab
                                         # reads a message's words by (block 20, section 2).
                                         "_makers_kept",
                                         # What each thing is, for the drops (block 29, 2).
                                         "_types_kept",
                                         # The continents' two max_zoom numbers the map read asked
                                         # for once a second by decoding 7.76 MB (block 26, 3).
                                         "_continents")

    def forget_what_the_reference_data_fed(self) -> None:
        """Drop every answer that was read off the reference store, so the next
        ask reads the datasets the manifest now names - the new ones included."""
        with self.lock:
            for name in self.REFERENCE_CACHES:
                setattr(self, name, None)

    def datasets_not_here_yet(self) -> list[str]:
        """Datasets the manifest names whose file is not on this disk yet.

        The manifest is published and copied after the datasets beside it, but a
        dataset of eight megabytes can still land a second later: on 17 September
        the copy's manifest named maps-without-tiles at 23:43:57 and the file
        itself arrived at 23:43:58.  A reader that read the manifest in between
        would hold "there is no such dataset" for as long as it ran, so what is
        not here yet is waited for and read when it lands - never skipped for good.
        """
        reference = Path(self.settings.reference.directory)
        try:
            said = json.loads((reference / MANIFEST_FILENAME).read_text(encoding="utf-8"))
            sources = said.get("sources") or {}
        except (OSError, ValueError, AttributeError, TypeError):
            return []
        return [name for name in sorted(sources)
                if str((sources.get(name) or {}).get("file") or "")
                and not (reference / str(sources[name]["file"])).is_file()]

    def take_what_landed_since(self) -> bool:
        """A dataset the manifest named and this disk did not have, now here.

        The manifest has not changed, so no mark has moved; what changed is that
        the file it named has arrived.  The reference data is read again for it.
        """
        with self.lock:
            waiting = list(getattr(self, "_waiting_for", ()) or ())
        if not waiting:
            return False
        still = set(self.datasets_not_here_yet())
        landed = [name for name in waiting if name not in still]
        if not landed:
            return False
        self.log.info("%s landed; reading the reference data again", ", ".join(landed))
        self.load()
        self.log.info("reloaded reference in %.1f s", self.load_seconds)
        return True

    # -- the Command Center -------------------------------------------------

    def events(self) -> dict[str, dict[str, Any]]:
        """The Estreya schedule, read once and kept with the resident data."""
        with self.lock:
            found = getattr(self, "_events", None)
        if found is None:
            found = load_events(self.settings.reference.directory)
            with self.lock:
                self._events = found
        return found

    def reader(self):
        """The window's own reader of Black Box's archive, started once.

        Two files where Black Box is running here: its live archive on this PC
        and the combined copy every computer backs up into (block 10, section
        9).  Where the live one is not there, the combined copy is the whole
        feed, as it always was.
        """
        from .blackbox import Reader

        with self.lock:
            found = getattr(self, "_reader", None)
            if found is None:
                found = Reader(self.settings.drops.archive_path,
                               live_path=self.settings.drops.live_archive_path)
                self._reader = found
        return found

    def seen_today(self) -> dict[int, Any]:
        """What the feed has seen drop today, kept for as long as the reader's
        own clock says, so a tab switch does not go back to the NAS."""
        from .drops import seen_today, where_you_got_it

        with self.lock:
            found, at = getattr(self, "_seen", (None, None))
        if found is not None and not self.reader().due():
            return found
        try:
            found = seen_today(self.reader().archive, self.settings.storage.directory)
        except Exception:                            # noqa: BLE001 - a courtesy, never a failure
            found = {}
        with self.lock:
            self._seen = (found, None)
        self.reader().look()
        return found

    # -- no day is built before the data it is judged by (block 25, section 1) ----

    def reference_in(self) -> bool:
        """Whether the data a day of drops is judged and priced by is in: the items
        (their names, types and whether they can be sold), the recipes read off them
        and the prices - the window's load.  The one rule for every day the window
        builds: before it, a day read would be nameless ("item 67966"), unpriced and
        misjudged (a crafted thing read as dropped), and a kept day stayed so until a
        read landed - 14 of 6,408 rows named, 3,978 drops for 3,933, on a window asked
        in its first 12 s (the check of block 24, Finding 4)."""
        return getattr(self, "graph", None) is not None

    @staticmethod
    def _not_judged_yet(day: str) -> dict[str, Any]:
        """A day asked for before the reference is in: nothing read, nothing kept, and
        the plans' own words on the screen until it is."""
        return {"day": day, "verdicts": [], "rows": [], "keys": frozenset(), "record_keys": frozenset(),
                "counted": None, "read_at": None, "built": 0, "seq": 0, "folded": 0, "waiting": True}

    # -- today's rows, kept (block 23, section 1) --------------------------------

    def today_kept(self) -> dict[str, Any]:
        """Today's rows as the Drops tab reads them whole: the kept day's rows and verdicts,
        newest first, copied under the judging lock (block 23, section 1; block 29, 2).

        Judged once and kept: a drop heard here lands in it, judged the moment it lands
        by the same function the whole day is, and the day is judged whole again only
        behind the screen (``drops_today_stale``) - never on a visit.  Only with nothing
        kept for today (the window's first ask, the first after midnight) is the day
        judged at the ask; an ask while that build runs waits for it and takes its rows.
        Before the reference is in, nothing is built and nothing kept (block 25, section
        1): the day answers "waiting", and the first ask after the load builds it."""
        from .blackbox import today as _today

        day = _today()
        if not self.reference_in():
            return self._not_judged_yet(day)
        kept = self.kept_today()
        if kept is None:
            return self._today_empty(day)
        with self.judging_lock():
            return self._as_said(kept)

    def kept_today(self, *, waits: bool = True) -> Any:
        """Today's kept day (``keptday.KeptDay``), built at this ask when none is kept yet;
        None before the reference is in.

        ``waits`` false: a build of today running in another thread is not waited for -
        None at once.  The judging asks so, holding the judging lock: that build lands the
        lines heard since it began under the same lock, so a wait for it there was a wait
        for ever (block 37, section 2; the overlay-1 check's Finding 2)."""
        from .blackbox import today as _today

        day = _today()
        if not self.reference_in():
            return None
        with self._today_done:
            while True:
                kept = self._today
                if kept is not None and kept.day == day:
                    return kept
                if not self._today_building:
                    self._today_building, self._today_again = True, False
                    break
                if not waits:
                    return None
                self._today_done.wait(0.5)
        self._run_today_build(once=True)
        with self._today_done:
            kept = self._today
            return kept if kept is not None and kept.day == day else None

    @staticmethod
    def _as_said(kept: Any) -> dict[str, Any]:
        """The kept day as the whole tab reads a day: its rows and verdicts newest first
        and the numbers its heading is made of."""
        return {"day": kept.day, "verdicts": kept.verdicts(), "rows": kept.row_list(), "counted": kept.counted,
                "read_at": kept.read_at, "built": kept.built, "seq": kept.seq, "folded": kept.folded,
                **kept.marks}

    @staticmethod
    def _today_empty(day: str) -> dict[str, Any]:
        return {"day": day, "verdicts": [], "rows": [], "keys": frozenset(), "record_keys": frozenset(),
                "counted": None, "read_at": None, "built": 0, "seq": 0, "folded": 0}

    def drops_today_stale(self, why: str = "") -> None:
        """Something moved that every verdict of today's is judged by (block 23, section 1;
        block 29, section 3d): a new day, the reference read again (a game update), a row
        in Black Box's archive - the day built whole behind the screen.  A read of what he
        holds, of the ledger or this PC's own read, and a drop heard elsewhere, never come
        here: they judge again only the rows waiting for them (``judge_the_waiting``,
        ``judge_later``).  The kept rows are served while the build runs; one asked for
        during a build queues exactly one more after it, never a second beside it."""
        with self._today_done:
            if self._today is None and not self._today_building:
                return                               # nothing kept: the first ask judges the day
            if self._today_building:
                self._today_again = True
                return
            self._today_building, self._today_again = True, False
        if why:
            self.log.info("today's drops are judged again behind the screen: %s", why)
        threading.Thread(target=self._run_today_build, name="compass-drops-today", daemon=True).start()

    def _run_today_build(self, once: bool = False) -> None:
        """One build of today's rows, and the one more a landing asked for meanwhile.
        ``once``: the ask that found nothing kept builds in its own thread and hands
        any build asked for meanwhile to one behind the screen."""
        cleared = False
        try:
            while not self._stop.is_set():
                try:
                    self._build_today()
                except Exception as exc:  # noqa: BLE001 - the kept rows stay; the next landing tries again
                    self.log.warning("today's drops could not be judged: %s", exc, exc_info=True)
                with self._today_done:
                    self._today_done.notify_all()
                    if not self._today_again:
                        # Under the lock a landing asks for one more under: none is lost.
                        self._today_building, cleared = False, True
                        return
                    self._today_again = False
                    if once:
                        # The one more goes behind the screen; the flag passes to it.
                        cleared = True
                        threading.Thread(target=self._run_today_build, name="compass-drops-today",
                                         daemon=True).start()
                        return
        finally:
            if not cleared:
                with self._today_done:
                    self._today_building = False
                    self._today_done.notify_all()

    def _build_today(self) -> None:
        """Today judged whole - Black Box's rows, the record's and the reads, exactly as a
        past day is - into a new kept day (block 29, section 2): the lines heard while it
        was read land in it as they landed in the old one, under the judging lock, and it
        takes the old one's place.  Its alerts are decided as it is built; the log is told
        what it did not hold yet."""
        from .blackbox import today as _today
        from .keptday import KeptDay
        from .screens import drops as screen

        day = _today()
        if not self.reference_in():
            return                                   # never kept without the reference (block 25, 1)
        reader = self.reader()
        mark = self._heard_mark(day)
        lines, record = self._record_day(day)
        own_seq = getattr(self, "_own_reads_seq", 0)
        asked = self.trades_asked_at()
        with self.judging_lock():
            held = self._today if self._today is not None and self._today.day == day else None
        if not reader.archive.present and reader.archive.unreachable and not record and held is not None:
            return                                   # the NAS is not answering: the rows read before it stay
        inputs = self._day_inputs(day, asked)
        bases: dict[str, Any] = {}
        said = self._read_the_day(day, record=record, elsewhere=len(record), own_seq=own_seq, asked=asked,
                                  inputs=inputs, bases=bases)
        # The plans' currency values, taken ONCE before the rows and pinned: every row of
        # this build is worth by exactly this object, and the day's mark is its mark (block
        # 33, section 3b).  A build of thousands of rows takes seconds while the plan-pricing
        # thread and the exchange follower move the ladders in memory; a mark taken after the
        # rows could be newer than the values they were worth by, and the refresh would then
        # find nothing to re-price for ever.  Older than the rows it can be, at worst: the
        # next check re-prices and finds them equal.
        values = self.currency_values(fresh=True)
        kept = KeptDay.built_from(day, said["verdicts"], inputs, row_of=lambda e, v: screen.row_of(e, v, values),
                                  lines=lines, bases=bases, counted=said.get("counted"), read_at=said.get("read_at"),
                                  marks={**{name: said.get(name) for name in ("archive_counted", "trades_asked",
                                                                             "own_reads", "record")},
                                         "currency_values": values.mark})
        kept.row_of = self.drops_row_of          # the rows landing from here on: the values as they stand
        with self.judging_lock():
            graph = self.graph
            for line in self._heard_after(day, mark):
                kept.land(line, lambda drop: self._events_of(drop, graph))
            with self._today_done:
                self._today_builds += 1
                self._today_seq += 1
                kept.built = self._today_builds
                self._today = kept
            fired = kept.decisions()
        self._write_the_alerts_log(fired)
        # The page's held question wakes for it (block 28, section 6): a re-judge that
        # no landing follows reaches the Drops tab too - once, the page names the
        # judging it has heard of with its next question.
        with self._heard_cond:
            self._heard_cond.notify_all()

    def check_today(self) -> None:
        """With every refresh (REFRESH_SECONDS): what landed that no read announces
        (block 23, section 1; block 29, section 3) - and each is taken the way it can change
        the day, never the whole day again for it:

        * a new read of the ledger, or this PC's own read of the account: the rows
          waiting for such a read judged again (``judge_the_waiting``);
        * a line another PC heard, in the record this PC reads (a viewer's copy of the
          published record): landed as a drop heard here lands - on DEDICATED-PC the
          window follows the record, the other PC's lines with its own;
        * midnight, and a row in Black Box's archive: the day built whole - a new day has
          no rows yet, and the archive answers only a whole day (its rows join by key and
          are judged with their second's rows);
        * the plans' currency values moved: the wallet-currency rows worth again by them,
          their verdicts untouched (``reprice_today_if_the_values_moved``, block 33, 3b)."""
        from .blackbox import today as _today

        with self._today_done:
            kept = self._today
        if kept is None:
            return
        day = _today()
        if kept.day != day:
            self.drops_today_stale("a new day")
            return
        self.reprice_today_if_the_values_moved()
        taken = 0
        for line in self._lines_from_elsewhere(day):
            self.judge_later(line)
            taken += 1
        if taken:
            self.end_of_the_pass()
        try:
            counted = self.reader().archive.count(day)
        except Exception:                            # noqa: BLE001 - a day that will not count
            counted = kept.marks.get("archive_counted")
        if counted != kept.marks.get("archive_counted"):
            self.drops_today_stale("Black Box's archive moved")
        if self.trades_asked_at() != kept.marks.get("trades_asked"):
            self.judge_the_waiting("a new read of the ledger", ledger=True)
        if getattr(self, "_own_reads_seq", 0) != (kept.marks.get("own_reads") or 0):
            self.judge_the_waiting("this PC's own read of the account", ledger=True)

    def reprice_today_if_the_values_moved(self, values: Any = None) -> int:
        """Today's wallet-currency rows are worth the plans' values as they stand (block 33,
        section 3b): when the mark of the values (``CurrencyValues.mark``) differs from the
        one the kept day was priced by, every currency row whose worth, words or basis would
        differ is set again - its verdict, its event and its alert untouched - under the
        judging lock, and the page is told as a read judged again tells it
        (``_judge_waiting_part``: the day's number moves, the held question wakes).  The
        day's judging (``kept.built``) does not move: a re-price is not a judging, and the
        page takes exactly the changed rows by key.  Called every refresh, before the Drops
        tab is built, and the moment a ladder moves in this window's memory.  How many rows
        moved.  ``values``: the values already in hand (the tab's), else read fresh."""
        from .blackbox import today as _today

        values = values if values is not None else self.currency_values(fresh=True)
        moved = 0
        with self.judging_lock():
            with self._today_done:
                kept = self._today
            if kept is None or kept.day != _today():
                return 0
            if kept.marks.get("currency_values") == values.mark:
                return 0
            # The rows are set through drops_row_of -> currency_values(): it must hand back
            # THESE values, not older ones kept, or the mark says new over rows worth old.
            with self.lock:
                self._currency_values_kept = (time.monotonic(), values)
            moved = kept.reprice_the_currencies()
            kept.marks["currency_values"] = values.mark
            if moved:
                with self._today_done:
                    self._today_seq += 1             # the "drops" stamp moves: a page on the stamps poll asks /since
        if moved:
            with self._heard_cond:
                self._heard_seq += 1                 # the page's held question asks /since at once
                self._heard_cond.notify_all()
            self.log.info("today's wallet-currency rows are worth the plans' new values: %s priced again",
                          counted(moved, "row"))
        return moved

    def _lines_from_elsewhere(self, day: str) -> list[dict[str, Any]]:
        """The lines of the record this PC reads that another PC heard, new since the last
        look and not in today's kept day yet (block 29, section 3c): on a viewer, the copy of
        the published record.  Counted from where the last look ended (kept per file), never
        the whole day folded again."""
        from .droprecord import lines_on

        published = self.published_record_path()
        if published is None:
            return []
        kept = self._grown(published, "_published_record_kept")     # the file read as it grows
        with self.lock:
            looked = getattr(self, "_published_looked", None)
        lines, days = kept[1], kept[4]
        # Every growth makes a new list of the same lines, so where the last look ended is
        # known by its last line: still there (the file grew) - on from it; gone (the file
        # was written again and read from its start) - the whole file looked at again.
        start = 0
        if looked is not None:
            seen, last = looked
            if 0 < seen <= len(lines) and lines[seen - 1] is last:
                start = seen
        with self.lock:
            self._published_looked = (len(lines), lines[-1] if lines else None)
        with self._today_done:
            today = self._today
        out = []
        for raw, on in zip(lines[start:], days[start:]):
            if on != day:
                continue
            line = json.loads(raw)
            if today is not None and today.heard(str(line.get("key"))):
                continue
            if self._judged_already(line) or not lines_on([line], day):
                continue
            out.append(line)
        return out

    @staticmethod
    def _count_for_the_view(view: Mapping[str, Any] | None, rows: Sequence[Mapping[str, Any]], *, day: str,
                            search: str, present: bool, built: Mapping[str, Any]) -> str:
        """The line above the days for the view the page shows (block 26, section 7): the
        rows and drops it had, and what landed - on one day, several, or a search across
        every recorded day - by the one function the whole tab's line comes from.  A page
        that does not say its view gets the landed day's own line, as before."""
        from .screens import drops as screen

        view = view or {}
        try:
            shown, drops = int(view.get("shown") or ""), int(view.get("drops") or 0)
        except ValueError:
            shown = None
        if shown is None:
            return screen.count_words(rows=built.get("shown", 0), drops=built.get("drops", 0), since=day,
                                      until=day, now=utc_now(), present=present, search=search)
        return screen.count_words(rows=shown + len(rows),
                                  drops=drops + sum(1 for row in rows if row.get("kind") == screen.KIND_DROP),
                                  since=str(view.get("from") or day), until=str(view.get("to") or day),
                                  now=utc_now(), present=present, search=search,
                                  every_day=bool(view.get("every")))

    def _today_payload_for_since(self, day: str, after: str, which: str, search: str,
                                 at_least: int, view: Mapping[str, Any] | None = None,
                                 have: bool = True, changed: int | None = None,
                                 built: int | None = None) -> dict[str, Any]:
        """/api/drops/since for today (block 29, section 4): the rows added or changed since
        the page's view of today (``changed``: the kept day's number it holds, ``built``: the
        judging of today it holds) and the keys of rows gone since, with the day's heading
        and the line above the days from the day's running counts - by the same functions and
        words as the whole tab - never the whole day filtered or built again for a question.
        A page that names no number gets the rows newer than ``after``.  A page that does not
        have today yet (``have`` false) gets today whole; one that holds an older judging of
        it is told so (``today_judged``) and asks the whole tab."""
        from .screens import drops as screen

        reader = self.reader()
        kept = self.kept_today()
        if kept is None:
            return self._since_waiting(day, after)
        if not have:
            return self._today_whole_for_since(day, which, search, at_least, view)

        def shows(one: Any) -> bool:
            return one is not None and screen.matches({"kind": one[0], "name": one[1], "worth": one[2],
                                                       "from": one[3]}, which=which, search=search, at_least=at_least)

        with self.judging_lock():
            slept = (changed is not None and built == kept.built and changed <= kept.seq
                     and not kept.told_since(changed))
        if slept:
            # A page whose number is older than the changes kept takes today whole.
            return self._today_whole_for_since(day, which, search, at_least, view)
        with self.judging_lock():
            numbered = changed is not None and built == kept.built and kept.told_since(changed)
            if numbered:
                entries, gone = kept.changed_since(changed)
                moved = kept.delta_since(changed, shows)
            else:
                entries, gone = kept.newer_than(after), []
                moved = None
            rows = []
            for entry in entries:
                row = entry.row
                if row is None:
                    continue
                if screen.matches(row, which=which, search=search, at_least=at_least):
                    rows.append(row)
                elif numbered:
                    gone.append(entry.base.dedup_key)
            if not numbered:
                moved = (len(rows), sum(1 for row in rows if row.get("kind") == screen.KIND_DROP))
            shown, drops = kept.view_counts((which, search.lower(), int(at_least or 0)), shows)
            counted, folded, every, folds = kept.counted, kept.folded, kept.rows, set(kept.folds)
            newest = kept.asc[-1].at if kept.asc else after
            seq, built_now = kept.seq, kept.built
        mine = [row for row in self._trade_rows() if str(row.get("day") or "") == day
                and not (row.get("fill") and row["fill"] in folds)]
        shown += sum(1 for row in mine if screen.matches(row, which=which, search=search, at_least=at_least))
        recorded = (int(counted) if counted is not None else every + folded) - folded + len(mine)
        read_at = _clock(kept.read_at) if kept.read_at else ""
        heading = screen.day_heading(day, shown=shown, read=every + len(mine), recorded=recorded, drops=drops,
                                     read_at=read_at, now=utc_now())
        view = view or {}
        try:
            page_shown, page_drops = int(view.get("shown") or ""), int(view.get("drops") or 0)
        except ValueError:
            page_shown = page_drops = None
        if page_shown is None:
            total_shown, total_drops, since, until, every_day = shown, drops, day, day, False
        else:
            total_shown, total_drops = page_shown + moved[0], page_drops + moved[1]
            since, until, every_day = str(view.get("from") or day), str(view.get("to") or day), bool(view.get("every"))
        count = screen.count_words(rows=total_shown, drops=total_drops, since=since, until=until, now=utc_now(),
                                   present=reader.archive.present, search=search, every_day=every_day)
        said = {"day": day, "rows": rows, "live": reader.live_here, "whole_day": None, "newest": newest,
                "counted": counted, "recorded": recorded, "read_at": read_at, "heading": heading, "count": count,
                "today_judged": built_now}
        if numbered:
            said.update({"seq": seq, "gone": list(dict.fromkeys(gone)), "shown": total_shown, "drops": total_drops,
                         "day_counts": {"shown": shown, "read": every + len(mine), "recorded": recorded,
                                        "drops": drops}})
        return said

    def _today_whole_for_since(self, day: str, which: str, search: str, at_least: int,
                               view: Mapping[str, Any] | None) -> dict[str, Any]:
        """/api/drops/since for a page that does not have today on its view yet (block 27,
        section 1): today whole, its heading and counts from the whole tab's own build."""
        from .screens import drops as screen

        reader = self.reader()
        kept = self.today_kept()
        read_at = _clock(kept["read_at"]) if kept.get("read_at") else ""
        mark = ("kept", kept["built"], kept["seq"])
        built = screen.build([(day, kept["verdicts"])], since=day, until=day, which=which, search=search,
                             at_least=at_least, trades=self._trade_rows(),
                             assembled={day: (mark, kept["rows"])}, built_from={day: mark},
                             recorded_by_day={day: kept["counted"]} if kept.get("counted") is not None else {},
                             read_at_by_day={day: read_at} if read_at else {})
        one = (built.get("days") or [{}])[0]
        whole = whole_day(one)
        rows = list(one["rows"]) if whole is not None else []
        return {"day": day, "rows": rows, "live": reader.live_here, "whole_day": whole,
                "newest": max((str(r.get("at") or "") for r in kept["rows"]), default=""),
                "counted": kept.get("counted"), "recorded": one.get("recorded"), "read_at": read_at,
                "heading": one.get("heading", ""),
                "count": self._count_for_the_view(view, rows, day=day, search=search,
                                                  present=reader.archive.present, built=built),
                "today_judged": kept["built"], "seq": kept["seq"]}

    def _since_waiting(self, day: str, after: str) -> dict[str, Any]:
        """/api/drops/since before the reference is in: nothing landed that can be
        shown, and the words the tab is showing (block 25, section 1)."""
        return {"day": day, "rows": [], "live": self.reader().live_here, "newest": after,
                "working": True, "none": BEING_WORKED_OUT, "today_judged": 0}

    def drops_since(self, *, day: str = "", after: str = "", which: str = "",
                    search: str = "", at_least: int = 0,
                    view: Mapping[str, Any] | None = None, have: bool = True,
                    changed: int | None = None, built: int | None = None) -> dict[str, Any]:
        """The rows of one day that landed after ``after``, for the page's own poll.

        Block 10, section 9.  While the Drops tab is showing and the source is
        live, the page asks for this every couple of seconds; nearly every ask
        is one small indexed query that answers nothing.  When something has
        landed, the day is read again properly - the same classification the
        whole tab is built from, never a shortcut - and only the rows newer than
        what the page holds come back, through the filters it has set.

        Today is the kept day (block 23, section 1): what landed is already in it,
        judged the moment it was heard, so nothing is read here at all.

        ``have`` false: the page does not have this day on the view yet (block 27,
        section 1).  What landed is then the day whole - its rows through the page's
        filters, and ``whole_day``, its heading and counts from the same build - and the
        page puts the day at its place; nothing asks the whole tab again.  The first
        landing of a new day used to ask it again, once per landing, each question
        calling off the one before: 248 landings of his, none shown.
        """
        from .blackbox import today as _today
        from .screens import drops as screen

        reader = self.reader()
        day = day or _today()
        which = which or screen.ALL
        if day == _today():
            return self._today_payload_for_since(day, after, which, search, at_least, view, have, changed, built)
        # Rows at or after the page's newest that the day's read does not hold: the
        # newest row itself comes back on every ask ("at or after"), and was taken for
        # a landing - on a PC with Black Box's live file (DEDICATED-PC keeps its old one)
        # a past day on the tab was read again whole every 2 s (8.8 s for 17 September),
        # and a row the tab folds away went to the page under a heading of its own sum,
        # "8,086 recorded" where the tab said 7,470 (block 25, section 4).
        #
        # A landing is a row NEWER than the newest the page has, by the row's own stamp
        # (block 26, section 2): with the kept day lost to a race (Finding 2 of the
        # block-25 check) the poll took the page's own newest row for a landing and read
        # the day again - 16 to 23 s beside a search, rows the page had handed back.
        # An ask for a past day answered "nothing landed" is answered so again at once
        # while nothing it reads has been written since (block 26, section 2): the
        # question to the archive waited behind a search's reads of it, up to 0.25 s a
        # poll, for a day that could not have moved.
        marks = self._poll_marks()
        with self.lock:
            quiet = self.__dict__.setdefault("_quiet_polls", {})
            if quiet.get((day, after)) == marks:
                return {"day": day, "rows": [], "live": reader.live_here, "newest": after,
                        "read_at": _clock(_utc(utc_now()))}
            held = getattr(self, "_drops_days", {}).get(day)
        known = {event.dedup_key for event, _ in (held or {}).get("verdicts") or ()}
        found = [event for event in (reader.newer_than(after, day=day) if after else [])
                 if event.dedup_key not in known and str(event.occurred_at) > str(after)]
        if not found:
            with self.lock:
                if len(quiet) > 64:
                    quiet.clear()
                quiet[(day, after)] = marks
            return {"day": day, "rows": [], "live": reader.live_here, "newest": after,
                    "read_at": _clock(_utc(utc_now()))}
        fresh = self._day_verdicts(day, landed=bool(found))
        if fresh.get("waiting"):
            return self._since_waiting(day, after)
        verdicts = list(fresh["verdicts"])
        counted = self._counted_with_what_was_heard(fresh, verdicts)
        read_at = _clock(_utc(fresh.get("read_at"))) if fresh.get("read_at") else ""
        # The day's rows, heading and count line out of the one build the whole tab uses
        # (screens.drops.build and its recorded_on): never a second sum.
        built = screen.build([(day, verdicts)], since=day, until=day, which=which, search=search,
                             at_least=at_least, trades=self._trade_rows(),
                             recorded_by_day={day: counted} if counted is not None else {},
                             read_at_by_day={day: read_at} if read_at else {},
                             present=reader.archive.present, now=utc_now(), values=self.currency_values())
        one = (built.get("days") or [{}])[0]
        whole = None if have else whole_day(one)
        rows = (list(one["rows"]) if whole is not None else
                [row for row in one.get("rows") or [] if str(row.get("at") or "") >= str(after)])
        return {"day": day, "rows": rows, "whole_day": whole,
                "live": reader.live_here,
                "newest": max((str(event.occurred_at or "") for event, _ in verdicts), default=after),
                "counted": fresh.get("counted"), "recorded": one.get("recorded"), "read_at": read_at,
                "heading": one.get("heading", ""),
                "count": self._count_for_the_view(view, rows, day=day, search=search,
                                                  present=reader.archive.present, built=built)}

    @staticmethod
    def _counted_with_what_was_heard(said: Mapping[str, Any], verdicts: Sequence[Any]) -> int | None:
        """What a day's "recorded" number starts from (``screens.drops.recorded_on``): the
        archive's count of the day taken with its read, and the drops heard here on it since
        (the record's rows the read did not hold); None where the day could not be counted."""
        counted = said.get("counted")
        return None if counted is None else int(counted) + max(0, len(verdicts) - len(said.get("verdicts") or ()))

    #: How far back the Drops tab will list days.  The recorder started on
    #: 2026-09-10; this is generous enough that a search across "every recorded
    #: day" means it for a long time yet.
    DAYS_BACK = 120

    # --------------------------------------------------------- the Market --

    def market_screen(self) -> dict[str, Any]:
        """The Market screen: what is worth flipping now.  "What changed in the
        gem store" went when the store got a tab of its own (block 13, section
        6h), and his watch list went to the Item tab (block 34, section 5).

        The two reads it rests on are not one read: prices come off the
        5-minute sweep and depth off the listings sweep, which the API serves on
        a schedule of its own.  Both stamps are handed to the screen, which says
        so when they differ.
        """
        from .screens import market as screen

        graph, ledger = self.snapshot()
        now = utc_now()
        graph.market.ages(now)                       # reads the depth headers alone
        # "The full book" is the hourly sweep of all 27,987 items, which is what
        # the flips list rests on.  The fast lane reads 669 of them every five
        # minutes; naming its time here said the book was newer than it was, and
        # the rows underneath carried the right one.  The fast lane's time stays
        # where it belongs: on the rows that use it.
        book_at = graph.market.listings_at or ""
        return screen.build(prices_at=graph.market.prices_at or "", book_at=book_at, now=now,
                            flips=self.flips_box(graph, now))

    def skin_names(self) -> dict[str, int]:
        """Skin ids by name, for the names that belong to exactly one skin.

        Read once and kept: the file is ten thousand rows and the answer does
        not change between game updates.
        """
        with self.lock:
            found = getattr(self, "_skin_names", None)
        if found is not None:
            return found
        rows: dict[int, dict[str, Any]] = {}
        path = Path(self.settings.reference.directory) / "api-skins" / "skins.jsonl"
        try:
            for line in path.read_text(encoding="utf-8").splitlines():
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if row.get("id") is not None and row.get("name"):
                    rows[int(row["id"])] = row
        except OSError:
            rows = {}
        # Only the names that belong to exactly one skin: two skins sharing a
        # name is nobody, and picking one would be a guess.
        named: dict[str, list[int]] = {}
        for skin_id, row in rows.items():
            named.setdefault(str(row.get("name") or "").strip(), []).append(skin_id)
        found = {name: ids[0] for name, ids in named.items() if name and len(ids) == 1}
        with self.lock:
            self._skin_names = found
        return found

    def _gem_rate_words(self, exchange: Any) -> str:
        """"100 gems = 40g 00s 00c", off the exchange ladder the recorder saved."""
        from .graph.model import format_gold

        coins = exchange.coins_to_buy_gems(100) if exchange is not None else None
        return f"100 gems = {format_gold(coins)}" if coins else ""

    # ------------------------------------------------------------ check now --

    #: What a row says when the API would not answer.  It keeps the figures it
    #: had, because an old read with its age on it beats a blank.
    DID_NOT_ANSWER = "the API did not answer; showing the {clock} read"

    def checked(self, item_id: int) -> Any:
        """The one-item read he asked for by hand, while it is still the newest.

        Kept by the window for its own screens and written nowhere: the
        recorder's archive is a record of the recorder's own sweeps, and a row
        he pressed a button on is not one of them.  It is dropped the moment a
        sweep lands that is newer than it.
        """
        with self.lock:
            found = (getattr(self, "_checked", None) or {}).get(int(item_id))
        if found is None:
            return None
        graph = self.graph
        landed = str(getattr(getattr(graph, "market", None), "prices_at", "") or "")
        if landed and landed >= found.get("at", ""):
            # A sweep has overtaken it.  Dropped for good: what he pressed the
            # button for was a newer read than the sweep, and this is not one.
            with self.lock:
                (getattr(self, "_checked", None) or {}).pop(int(item_id), None)
            return None
        return found

    def check_now(self, body: Mapping[str, Any]) -> dict[str, Any]:
        """Read one item's prices and book from the game, this second.

        Two requests at interactive priority, and nothing else: not the whole
        market, not the account, and nothing written to the archive or the
        mirror.  The window keeps the answer for its own screens until the
        recorder's next sweep overtakes it.

        On every PC (block 10, section 8).  ``commerce/prices`` and
        ``commerce/listings`` are public - they need no key at all - and this
        used to answer "this PC has no API key; prices are read on DEDICATED-PC
        and published at 03:21" on the machine he plays on.  His words: "i
        shouldnt have to wait until dedicated pc reads the prices ... if im
        manually trying to update it should."  The account is a different
        question and still says where it is read.
        """
        from gw2api.client import Priority

        try:
            item_id = int(body.get("item_id") or 0)
        except (TypeError, ValueError):
            item_id = 0
        graph, _ = self.snapshot()
        item = graph.reference.items.get(item_id)
        if item is None:
            return {"error": f"no item with id {item_id}"}
        client = self.client()
        before = int(getattr(client, "requests_made", 0) or 0)
        now = utc_now()
        rows: dict[str, Any] = {}
        for endpoint in ("commerce/prices", "commerce/listings"):
            try:
                result = client.get_ids(endpoint, [item_id], priority=Priority.INTERACTIVE,
                                        use_cache=False, raise_on_error=True)
            except Exception as exc:                 # noqa: BLE001 - it says so in place
                said = self.DID_NOT_ANSWER.format(
                    clock=_clock(getattr(graph.market, "prices_at", "")) or "last")
                self.log.info("check now failed %s", fields(item=item.name, error=str(exc)))
                return {"ok": False, "item_id": item_id, "problem": said, "why": str(exc),
                        "requests": int(getattr(client, "requests_made", 0) or 0) - before}
            found = [dict(r.payload) for r in result.records]
            if not found:
                return {"ok": False, "item_id": item_id,
                        "problem": f"the game has no {endpoint.split('/')[-1]} for {item.name}",
                        "requests": int(getattr(client, "requests_made", 0) or 0) - before}
            rows[endpoint] = {**found[0], "observed_at": now.isoformat()}
        spent = int(getattr(client, "requests_made", 0) or 0) - before
        # The same two shapes every screen already reads, built from what the
        # API answered and nothing left out.  A look-alike that carried only the
        # two prices broke the Item screen it was meant to refresh, and stayed
        # broken until a sweep overtook it.
        read = {"at": now.isoformat(),
                "price": _a_price(item_id, rows["commerce/prices"], now.isoformat()),
                "book": _a_book(item_id, rows["commerce/listings"], now.isoformat()),
                "requests": spent}
        with self.lock:
            if getattr(self, "_checked", None) is None:
                self._checked = {}
            self._checked[item_id] = read
            self._checked_version = int(getattr(self, "_checked_version", 0)) + 1
        self.log.info("check now %s", fields(item=item.name, requests=spent))
        return {"ok": True, "item_id": item_id, "at": read["at"], "requests": spent,
                "name": item.name}

    # ------------------------------------------------- what is worth flipping --

    def flips_key(self) -> str:
        """Which two sweeps a list would rest on, so a stale one can be told."""
        from .flips import latest_snapshot

        archive = Path(self.settings.storage.directory) / "market"
        # ...and the fold's newest pair: a list worked out while the fold was
        # still catching up is worked out again when it has.
        newest = ""
        try:
            newest = str(self.moves.folded().get("newest") or "") + "|" + str(self.moves.counting_words() or "")
        except Exception:                        # noqa: BLE001 - a key, never the screen
            pass
        return "|".join(str(latest_snapshot(archive, kind) or "") for kind in ("prices", "listings")) + "|" + newest

    def flips_box(self, graph: Any, now: _dt.datetime) -> dict[str, Any]:
        """The flips list for the sweeps in hand, worked out behind the screen.

        The gate reads every priced item, a day of the recorder's own snapshots
        and the whole 20 MB order book, which is a few seconds - too long to sit
        on when he opens the screen, and pointless to repeat until a new sweep
        lands.  So: worked out once per pair of sweeps, on a thread, and the
        screen says what it is doing while it happens.

        The fast list is stored the moment it is done, apart from the slow walk
        that follows it (block 23, section 2), and a sweep landing starts both
        behind the screen: while they are worked out again the kept list is
        served with its time, "as of 14:05, being worked out again"; the box is
        "working" only when no list has been worked out at all.
        """
        from .screens import market as screen

        key = self.flips_key()
        with self.lock:
            kept = getattr(self, "_flips_fast", None)
        if kept is not None and kept[0] == key:
            return screen.flips_box([self._flip_row(f, now) for f in kept[1]], kept[2])
        self._start_flips(key)
        if kept is not None:
            return screen.flips_box([self._flip_row(f, now) for f in kept[1]], kept[2], again=_clock(kept[3]))
        return screen.flips_box([], {}, working=True)

    def slow_box(self, now: _dt.datetime) -> dict[str, Any]:
        """The slow option's rows for the same table (block 15, section 3), on
        demand: about 12,000 rows, asked for only when he chooses "slow flips",
        worked out on the same thread as the fast list right after it - and
        stored on its own when its walk is done (block 23, section 2)."""
        from .screens import market as screen

        key = self.flips_key()
        with self.lock:
            kept = getattr(self, "_flips_slow", None)
        if kept is not None and kept[0] == key:
            return screen.slow_box([self._flip_row(f, now) for f in kept[1]], kept[2])
        self._start_flips(key)
        if kept is not None:
            return screen.slow_box([self._flip_row(f, now) for f in kept[1]], kept[2], again=_clock(kept[3]))
        return screen.slow_box([], {}, working=True)

    def flips_are_stale(self) -> None:
        """A sweep landed (block 23, section 2): the fast list and then the slow walk
        are worked out again behind the screen at once, so the next Market visit
        finds both ready; the kept ones are served meanwhile."""
        self._start_flips(self.flips_key())

    def _start_flips(self, key: str, now: _dt.datetime | None = None) -> None:
        """One walk at a time: a newer pair of sweeps asked for while one runs is
        worked out right after it, exactly once, however many landed meanwhile."""
        with self.lock:
            if getattr(self, "_flips_running", False):
                if key != getattr(self, "_flips_running_key", None):
                    self._flips_again = True
                return
            self._flips_running, self._flips_running_key, self._flips_again = True, key, False
        threading.Thread(target=self._run_flips, args=(key,), name="compass-flips", daemon=True).start()

    def _flip_row(self, flip: Any, now: _dt.datetime) -> dict[str, Any]:
        """One row, worked out again if he pressed check now on it - a slow row
        as a fast one (block 15, section 3d)."""
        from .flips import again
        from .screens import market as screen

        as_row = screen.slow_row if getattr(flip, "slow", False) else screen.flip_row
        fresh = self.checked(int(flip.item_id))
        if fresh is None:
            return as_row(flip, now)
        row = as_row(again(flip, fresh["price"], fresh["book"]), now)
        row["checked"] = True
        return row

    def _run_flips(self, key: str) -> None:
        """The fast list, stored the moment it is done, then the slow walk, stored
        when it is; then once more if a newer pair of sweeps landed meanwhile.  The
        flag is cleared under the lock a landing sets it under: none is lost."""
        cleared = False
        try:
            while not self._stop.is_set():
                self._work_the_flips_out(key)
                with self.lock:
                    fresh = self.flips_key() if getattr(self, "_flips_again", False) else key
                    if fresh == key:
                        self._flips_running, cleared = False, True
                        return
                    key, self._flips_running_key, self._flips_again = fresh, fresh, False
        finally:
            if not cleared:
                with self.lock:
                    self._flips_running = False

    def _work_the_flips_out(self, key: str) -> None:
        from .flips import find, find_slow

        now = utc_now()
        started = time.monotonic()
        rows: list[Any] = []
        looked: dict[str, Any] = {}
        graph = None
        archive = Path(self.settings.storage.directory) / "market"
        try:
            graph, _ = self.snapshot()
            rows, looked = find(archive_dir=archive, moves=self.moves,
                                reference_dir=self.settings.reference.directory,
                                items=graph.reference.items, now=now)
            self.log.info("worth flipping %s", fields(
                passed=looked.get("passed"), priced=looked.get("priced"),
                seconds=round(time.monotonic() - started, 1)))
        except Exception as exc:                 # noqa: BLE001 - one box, never the screen
            self.log.warning("could not work out what is worth flipping: %s", exc, exc_info=True)
        with self.lock:
            # Stored at once: the flips box waits for this list alone, never for the walk.
            self._flips_fast = (key, rows, looked, utc_now())
        slow_rows: list[Any] = []
        slow_looked: dict[str, Any] = {}
        try:
            if graph is not None:
                # The slow option: what the fast list leaves out, over the week.
                at = time.monotonic()
                slow_rows, slow_looked = find_slow(archive_dir=archive, moves=self.moves,
                                                   reference_dir=self.settings.reference.directory,
                                                   items=graph.reference.items, now=now,
                                                   fast_ids=[f.item_id for f in rows])
                self.log.info("slow flips %s", fields(
                    slow=slow_looked.get("slow"), with_gain=slow_looked.get("with_gain"),
                    priced=slow_looked.get("priced"), seconds=round(time.monotonic() - at, 1)))
        except Exception as exc:                 # noqa: BLE001 - one box, never the screen
            self.log.warning("could not work out the slow flips: %s", exc, exc_info=True)
        with self.lock:
            self._flips_slow = (key, slow_rows, slow_looked, utc_now())

    # ------------------------------------------------------- his watch list --

    def watches(self) -> Any:
        """His list, read fresh: it is a small file and his own clicks change it."""
        from .conditions import WatchList

        return WatchList(self.settings.storage.state_directory)

    def _average_cost(self, ledger: Any, item_id: int) -> int | None:
        """What he paid a unit, the way the Item screen works it out."""
        rows = ledger.transactions(item_id)
        return fifo(rows).average if rows else None

    def watch_decisions(self, graph: Any, ledger: Any, watches: Iterable[Any]) -> list[tuple[Any, Any, bool]]:
        """(watch, decision, from a read he asked for) for each of these, against the reads in
        hand - the one judging of his list, for the rows and for the sound (block 34, 4)."""
        from .conditions import DEPTH, OVER_COST, decide

        watches = list(watches)
        wanted = [w.item_id for w in watches if w.kind == DEPTH]
        if wanted:
            graph.market.ensure_books(wanted)        # one pass for all of them
        out = []
        for watch in watches:
            # A read he asked for by hand beats the sweep, until the sweep
            # overtakes it: that is the whole point of pressing the button.
            fresh = self.checked(int(watch.item_id))
            decision = decide(
                watch,
                price=(fresh["price"] if fresh else graph.market.prices.get(int(watch.item_id))),
                book=((fresh["book"] if fresh else graph.market.book(int(watch.item_id)))
                      if watch.kind == DEPTH else None),
                average_cost=(self._average_cost(ledger, int(watch.item_id))
                              if watch.kind == OVER_COST else None))
            out.append((watch, decision, bool(fresh)))
        return out

    def watch_list_screen(self) -> dict[str, Any]:
        """His watch list as the Item tab shows it (block 34, section 5; sheets A1 and A2): every
        row decided against the reads in hand, met rows first."""
        from .screens import watches as screen

        graph, ledger = self.snapshot()
        now = utc_now()
        rows = [screen.list_row(watch, decision, item=graph.reference.items.get(int(watch.item_id)),
                                now=now, checked=fresh)
                for watch, decision, fresh in self.watch_decisions(graph, ledger, self.watches().watches)]
        return screen.list_payload(rows)

    def watch_sound(self) -> dict[str, Any] | None:
        """A watch that has just turned from not met to met, for the page to sound ONCE with
        the alerts' own player (block 34, section 4: "a met watch sounds like a drop alert").

        Asked with the band, every minute and whenever a drop lands: each watch that is on
        is judged against the reads in hand, and this PC's own note (conditions.Sounded)
        says which have just turned met - so a watch sounds once as it turns, not again
        until it has turned not met and met again, and not at every start of the window.
        A watch whose reading says nothing (no price, no book) leaves its note alone.  Two
        turning at once sound once, the last of them - one sound per burst, as the drop
        alerts.  The turn is logged whether the watch has a sound or not.

        The sound plays only on the window of the PC the game runs on (block 35, section 5;
        the check of 5583e8a, Finding 6: DEDICATED-PC's window sounded at the same second as
        the playing PC's): this window's own game session open (``game_runs_here``; block 36,
        section 2) - never on DEDICATED-PC's window while the game runs elsewhere, and nowhere
        after the game has closed.  Every window still writes the turn down in its own note,
        which its quiet line counts."""
        from .conditions import Sounded

        try:
            watches = self.watches().watches
            graph, ledger = self.snapshot()
        except NotReady:
            return None
        except Exception as exc:                 # noqa: BLE001 - a sound is never a crash
            self.log.warning("could not judge the watches for their sounds: %s", exc)
            return None
        on = [w for w in watches if w.on]
        turned: list[str] = []
        decided: list[tuple[Any, Any, bool]] = []
        if on:
            try:
                decided = self.watch_decisions(graph, ledger, on)
                met = {w.id: bool(d.met) for w, d, _ in decided if d.known}
                with self.__dict__.setdefault("_watch_sound_lock", threading.Lock()):
                    turned = Sounded(self.settings.storage.state_directory).turned_met(
                        met, keep=[w.id for w in watches])
            except Exception as exc:             # noqa: BLE001
                self.log.warning("could not judge the watches for their sounds: %s", exc)
                return None
        said = None
        here = self.game_runs_here() if turned else False
        for watch, decision, _ in decided:
            if watch.id not in turned:
                continue
            if not here:
                self.log.info("watch met %s", fields(item=watch.name, condition=watch.words(),
                                                     decided=decision.decides,
                                                     heard_here="no: the game is not running on this PC, "
                                                                "so it sounds nothing here"))
                continue
            self.log.info("watch met %s", fields(item=watch.name, condition=watch.words(),
                                                 decided=decision.decides,
                                                 sound=watch.sound or "off, no sound imported"))
            if watch.sound:
                said = {"key": f"{watch.id}|{utc_now().isoformat()}", "sound": watch.sound,
                        "name": watch.name, "condition": watch.words()}
        with self.lock:
            if said is not None:
                self._watch_sound_waiting = said
            said, self._watch_sound_waiting = getattr(self, "_watch_sound_waiting", None), None
        return said

    def watch_switch(self, body: Mapping[str, Any]) -> dict[str, Any]:
        """On or off, from the Settings tab: the row stays either way (block 34, section 4)."""
        found = self.watches().switch(str(body.get("id") or ""), bool(body.get("on")))
        if found is None:
            return {"error": "that row is not on your list any more"}
        self.log.info("watch %s %s", "on" if found.on else "off",
                      fields(item=found.name, condition=found.words()))
        return {"ok": True, "id": found.id, "on": found.on}

    def watch_add(self, body: Mapping[str, Any]) -> dict[str, Any]:
        """One row, from one of his two doors.  Refusals come back as a sentence."""
        from .conditions import KINDS, NOT_A_KIND, Watch

        graph, _ = self.snapshot()
        try:
            item_id = int(body.get("item_id") or 0)
        except (TypeError, ValueError):
            item_id = 0
        item = graph.reference.items.get(item_id)
        if item is None:
            return {"error": f"no item with id {item_id}"}
        kind = str(body.get("kind") or "")
        if kind not in KINDS:
            return {"error": NOT_A_KIND.format(kind=kind or "that")}
        watch = Watch(item_id=item.id, name=item.name, kind=kind,
                      price=_whole(body.get("price")), margin=_a_number(body.get("margin")),
                      units=_whole(body.get("units")),
                      price_from=str(body.get("price_from") or ""))
        watches = self.watches()
        try:
            added = watches.add(watch)
        except ValueError as exc:
            return {"error": str(exc)}
        self.log.info("watching %s", fields(item=item.name, condition=added.words()))
        return {"ok": True, "id": added.id, "condition": added.words()}

    def watch_remove(self, body: Mapping[str, Any]) -> dict[str, Any]:
        watches = self.watches()
        gone = watches.remove(str(body.get("id") or ""))
        if gone is None:
            return {"error": "that row is not on your list any more"}
        return {"ok": True, "id": gone.id}

    def drops_screen(self, *, since: str = "", until: str = "", which: str = "",
                     search: str = "", at_least: int = 0,
                     dates_set: bool = False, still_asked: Callable[[], bool] | None = None,
                     ready_only: bool = False) -> dict[str, Any]:
        """The Drops tab for a range of days and the four controls.

        Each day is read once and kept for the reader's own interval, so
        changing a filter, a search or the floor costs nothing and does not go
        back to the NAS for rows it already has.

        ``ready_only`` (block 43, section 4: the door while it warms the drops record): only the days ready - read
        already, or kept ready - and today once it is kept; a day that would have to be judged now is left out,
        and named in ``not_ready``.
        """
        from .blackbox import today as _today
        from .screens import drops as screen

        which = which or screen.ALL
        reader = self.reader()
        has_rows = self.recorded_drop_days(reader)
        # A date the boxes cannot produce, but a hand-made address can: it used
        # to be printed back as though it were a date ("today to banana").
        bad_date = ""
        for raw in (since, until):
            if raw and not _A_DAY.match(raw):
                bad_date = raw
        if bad_date:
            since = until = ""
        since = since or _today()
        until = until or since
        swapped = since > until
        if swapped:
            since, until = until, since
        if not self.reference_in():
            # No day is built before the data it is judged by (block 25, section 1):
            # the controls as ever, the plans' waiting words where the count and the
            # rows go, and the page asks again in a moment.
            said = screen.waiting(BEING_WORKED_OUT, since=since, until=until, which=which, search=search,
                                  at_least=at_least, archive_path=self.settings.drops.archive_path,
                                  live=reader.live_here)
            said["subline"] = str(said.get("subline") or "") + self.own_reads_words()
            said["today_judged"] = 0
            return said
        # A search with the dates untouched looks across every recorded day,
        # because "when did I last see one of those" is the question it asks.
        searched_every_day = bool(search) and not dates_set and bool(has_rows)
        if searched_every_day:
            since, until = min(has_rows), max(has_rows)
        wanted = sorted((d for d in has_rows if since <= d <= until), reverse=True)
        if not wanted and since == until:
            wanted = [since]                         # today, even before anything is recorded
        # Counted the local way, the way the rows themselves were read: the
        # archive's own day list groups by the UTC date, and an evening's play
        # would be split across two headings if that were the number shown.
        # This count is the question "has the day moved since the rows were
        # read"; what the screen shows is the count taken with the rows.
        # Today is the kept day (block 23, section 1): nothing of it is read or
        # counted here - a visit never judges, and never waits on the NAS for today.
        today = _today()
        # The days read are the range asked and nothing else, one at a time, and only
        # while the page still wants the answer (block 26, section 2): "from" moved
        # first asked for every day from there to today, and the page, asking again a
        # second later with "to", threw that answer away - two minutes of reading
        # beside the question it did draw.  The page calls a question off now, and a
        # question called off reads no further day (CalledOff).
        now_counted: dict[str, int] = {}
        days: dict[str, Any] = {}
        # The plans' currency values the rows are worth by (block 32, section 1; block 33,
        # section 3): today's kept rows are worth by them first, here - the same place a
        # past day is assembled again when they move - so the kept day handed back below
        # holds rows already re-priced, keyed by the number that re-pricing gave it.
        values = self.currency_values()
        self.reprice_today_if_the_values_moved(values)
        # The newest prices read, once for the whole question (block 34, section 8): a past day kept
        # ready has its rows priced again from them.
        prices = self._market_prices()
        ready: dict[str, Any] = {}
        not_ready: list[str] = []
        # What every day kept ready rests on alike, worked out once for the whole question.
        shared = self._ready_marks() if any(day != today and not self._day_held(day) for day in wanted) else None
        for day in wanted:
            if still_asked is not None and not still_asked():
                raise CalledOff(f"the page called off the question for {since} to {until}")
            if day == today:
                if ready_only and not self.today_is_kept():
                    not_ready.append(day)            # judged by the warming, never here (block 43, section 4)
                    continue
                days[day] = self.today_kept()
                continue
            # A past day this window has not read yet, kept ready by a window before it (block 34,
            # section 8): its index says which rows a search keeps, and nothing else of it is read.
            kept_ready = self._ready_day(day, prices, shared) if not self._day_held(day) else None
            if kept_ready is not None:
                ready[day] = kept_ready
                days[day] = {"verdicts": [], **kept_ready.said}
                continue
            if ready_only and not self._day_held(day):
                not_ready.append(day)                # the warming judges it; this question does not wait for it
                continue
            try:
                now_counted[day] = reader.archive.count(day)
            except Exception:                        # noqa: BLE001 - a day that will not count
                pass
            # A kept day judged again because a market price its judging looked at moved: the door's health row
            # says so while it runs ("judging 1 day again: a price moved"; block 44, section 1(e)).
            again = day if not self._day_held(day) and self._price_moved(day, prices) else None
            with self._judging_again_for(again):
                days[day] = self._day_verdicts(day, now_counted.get(day))
        # Compass's own record beside Black Box's archive (block 17); today's kept
        # rows hold the drops heard here already.
        feed = [(day, said["verdicts"] if day == today else list(said["verdicts"])) for day, said in days.items()]
        # ...and a drop heard here since the day was read counts as recorded too.
        recorded = {day: counted for day, rows in feed
                    if (counted := self._counted_with_what_was_heard(days[day], rows)) is not None}
        read_at = {day: _clock(said["read_at"]) for day, said in days.items() if said.get("read_at")}
        if until != today:
            reader.look(day=until)
        # Since when each record begins, read off the records themselves, so an
        # empty range can say what is not there rather than only that it is.
        first_event = self._first_day(reader)
        ours = self._trade_rows()
        trades_from = min((str(r.get("day") or "") for r in ours if r.get("day")), default="")
        if not_ready:
            # A day left out while the door warms is left out whole (block 43, section 4): its trade rows are folded
            # by its own judged rows, so alone they would be shown twice over - and "leaves out" would not be true.
            left_out = set(not_ready)
            ours = [row for row in ours if str(row.get("day") or "") not in left_out]
        # A past day's rows, assembled once per reading of it (block 22, section 4):
        # what they were built from is the day's read (its verdicts and when), the
        # archive's count taken with them and the record's rows heard elsewhere.
        # Today's are the kept rows, added to as drops are heard (block 23, section 1).
        # ...and the mark of the plans' values its currency rows were worth by (block 32,
        # section 1; block 33, section 3: the whole ladders, the tuple itself - a rung
        # moving anywhere on a ladder assembles the day again, never only the smallest).
        values_mark = values.mark
        built_from = {day: (id(said["verdicts"]), said.get("read_at"), said.get("counted"), said.get("record"),
                            said.get("trades_asked"), said.get("own_reads"), values_mark)
                      for day, said in days.items() if day != today and day not in ready}
        with self.lock:
            assembled = getattr(self, "_drops_assembled", None)
            if assembled is None:
                assembled = self._drops_assembled = {}
            if today in days:
                kept = days[today]
                built_from[today] = ("kept", kept["built"], kept["seq"])
                assembled[today] = (built_from[today], kept["rows"])
        built = screen.build(feed, since=since, until=until, which=which, search=search,
                             at_least=at_least, trades=ours, assembled=assembled, built_from=built_from, values=values,
                             ready=ready, prices=prices,
                            recorded_by_day=recorded, read_at_by_day=read_at,
                            present=reader.archive.present,
                            unreachable=reader.archive.unreachable,
                            searched_every_day=searched_every_day,
                            archive_path=self.settings.drops.archive_path,
                             black_box_from=first_event, trades_from=trades_from,
                             swapped=swapped, bad_date=bad_date, live=reader.live_here)
        built["subline"] = str(built.get("subline") or "") + self.own_reads_words()
        # Which judging of today's rows these are: when it has moved, the page takes
        # the whole kept day again rather than appending to rows judged before - and
        # where the kept day stood, the number its next append question names (block 29, 4).
        built["today_judged"] = days[today]["built"] if today in days else 0
        built["today_seq"] = days[today]["seq"] if today in days else 0
        if not_ready:
            built["not_ready"] = not_ready           # newest first, as the days were asked
        return built

    def recorded_drop_days(self, reader: Any = None) -> list[str]:
        """Every recorded day, newest first: the days Black Box's archive holds rows of and the days Compass's own
        record holds - since the switch every day is one of the second (found in block 19, section 2)."""
        reader = reader or self.reader()
        try:
            has_rows = self._days_with_rows(reader)
        except Exception:                            # noqa: BLE001 - an archive that will not list
            has_rows = []
        record_days = self._record_days()
        return sorted(set(has_rows) | {day for day in record_days if day}, reverse=True)

    def today_is_kept(self) -> bool:
        """Whether today's kept day is built - asked without building it, or waiting for a build."""
        from .blackbox import today as _today

        with self._today_done:
            kept = self._today
            return kept is not None and kept.day == _today()

    def drops_warm_marks(self) -> tuple[Mapping[int, Any], dict[str, Any] | None]:
        """What a warming of the drops record judges every day by alike, worked out once (block 43, section 4):
        the newest prices read and the marks every kept day rests on."""
        return self._market_prices(), self._ready_marks()

    def warm_drops_day(self, day: str, prices: Mapping[int, Any], shared: Mapping[str, Any] | None) -> str:
        """One day of the drops record made ready for the first question (block 43, section 4; his 248): today
        built and kept; a past day read already ("held"), taken ready from its kept files ("ready"), or read and
        judged now and kept for the next start ("judged")."""
        from .blackbox import today as _today

        if day == _today():
            if self.today_is_kept():
                return "held"
            self.kept_today()
            return "judged"
        if self._day_held(day):
            return "held"
        if shared and self._ready_day(day, prices, shared) is not None:
            return "ready"
        self._day_verdicts(day)
        return "judged"

    def drops_days_price_moved(self, days: Sequence[str], prices: Mapping[int, Any]) -> list[str]:
        """The past days among ``days``, not read by this window yet, that are kept ready but a market price their
        judging looked at has moved since - each is judged again (block 44, section 1(e): the door's warming judges
        them last, its health row saying "judging 6 days again: a price moved")."""
        from .blackbox import today as _today

        today = _today()
        return [day for day in days if day != today and not self._day_held(day) and self._price_moved(day, prices)]

    def _price_moved(self, day: str, prices: Mapping[int, Any]) -> bool:
        from .readyday import prices_moved

        try:
            return prices_moved(self.settings.storage.state_directory, day, prices, folder=self._judged_days_folder())
        except Exception:                            # noqa: BLE001 - a word on the health row, never the question
            return False

    @contextmanager
    def _judging_again_for(self, day: str | None) -> Any:
        """While a kept day is judged again because a price moved (block 44, section 1(e)), it is counted for the
        door's health row (``judging_again``)."""
        if day is None:
            yield
            return
        with self.lock:
            judging = self.__dict__.setdefault("_judging_again", set())
            judging.add(day)
        try:
            yield
        finally:
            with self.lock:
                judging.discard(day)

    def judging_again(self) -> int:
        """How many kept days a question is judging again right now because a price moved."""
        with self.lock:
            return len(self.__dict__.get("_judging_again") or ())

    #: How long the currencies' values are kept before the rates are read again.
    CURRENCY_VALUES_SECONDS = 10.0

    def currency_values(self, fresh: bool = False) -> Any:
        """The plans' own gold values of the wallet currencies, the whole ladders as the
        plans read them (block 32, section 1; block 33, section 3:
        ``screens.drops.CurrencyValues``), for the Drops tab's worth column - kept a few
        seconds, since today's kept day asks it for every row that lands.  ``fresh``: read
        from the rates now, whatever is kept, and keep the result (a build pins the values
        its rows are worth by; a re-price must hand the rows the values its mark names).
        An empty one before the graph is in - never a dict."""
        from .screens.drops import currency_values

        now = time.monotonic()
        with self.lock:
            kept = self.__dict__.get("_currency_values_kept")
            graph = self.graph
        if not fresh and kept is not None and now - kept[0] < self.CURRENCY_VALUES_SECONDS:
            return kept[1]
        values = currency_values(getattr(graph, "currency_rates", None) if graph is not None else None)
        with self.lock:
            self._currency_values_kept = (now, values)
        return values

    def drops_row_of(self, event: Any, verdict: Any) -> dict[str, Any]:
        """One Drops-tab row, its wallet currencies valued as the plans value them."""
        from .screens.drops import row_of

        return row_of(event, verdict, self.currency_values())

    def _poll_marks(self) -> tuple[str, ...]:
        """Everything a past day's poll reads, by its write time and size: Black Box's
        files with their write-ahead logs (_archive_marks) and Compass's own drop record
        - this PC's, and the merged one a viewer reads (block 26, section 2)."""
        from .droprecord import record_path

        paths = [record_path(self.settings.storage.state_directory)]
        published = self.published_record_path()
        if published is not None:
            paths.append(Path(published))
        return tuple(self._archive_marks()) + tuple(_mark_of(path) for path in paths)

    def _archive_marks(self) -> list[str]:
        """What says Black Box's archive moved: its two files AND their write-ahead
        logs, by write time and size.  Its live file is kept in SQLite's WAL mode, where
        a new row lands in "<file>-wal" and the file itself is written only at a
        checkpoint - the two files' times alone could stand still while rows landed
        (found by this block's suite, block 26, section 2; the days kept and the first
        day ask the same marks)."""
        marks = []
        for path in (self.settings.drops.archive_path, self.settings.drops.live_archive_path):
            if not path:
                marks += ["-", "-"]
                continue
            marks += [_mark_of(Path(path)), _mark_of(Path(f"{path}-wal"))]
        return marks

    def _first_day(self, reader: Any) -> str:
        """The day Black Box's recording begins, asked again only when one of its files
        has been written since (block 23, section 1): a question to the NAS on every
        visit of the tab, for a date that has not moved since June."""
        marks = self._archive_marks()
        with self.lock:
            kept = getattr(self, "_first_day_kept", None)
        if kept is not None and kept[0] == marks:
            return kept[1]
        try:
            found = reader.archive.first_day() or ""
        except Exception:                            # noqa: BLE001 - an unread archive says nothing
            return ""
        with self.lock:
            self._first_day_kept = (marks, found)
        return found

    def _days_with_rows(self, reader: Any) -> list[str]:
        """The days the archive holds rows of, asked again only when one of its files
        has been written since (block 22, section 4): the question groups every row of
        the 930 MB archive, 0.74 s on each call of the tab, today's included."""
        marks = self._archive_marks()
        with self.lock:
            kept = getattr(self, "_days_kept", None)
        if kept is not None and kept[0] == marks:
            return list(kept[1])
        found = [day for day, _ in reader.archive.days(limit=self.DAYS_BACK)]
        with self.lock:
            self._days_kept = (marks, found)
        return list(found)

    def own_reads_words(self) -> str:
        """" · this PC reads your account itself, last at 14:05:09", or why the last
        read failed - on a PC that only views and has a key; "" everywhere else."""
        if not self.reads_copy or not self.settings.api_key:
            return ""
        from .own_reads import read_last, words

        return words(read_last(self.own_reads_root()))

    #: How often a day may be read again when the archive says it has moved.  The
    #: rows used to be kept for the reader's ten minutes while the count beside
    #: them was read afresh on every request, so the heading held two numbers from
    #: two moments - "163 of the newest 163 read, out of 5,563 recorded that day"
    #: on 18 September (block 7, section 3).
    DAY_AGAIN_SECONDS = 60.0

    def _day_verdicts(self, day: str, counted: int | None = None, *, landed: bool = False,
                      held_as_read: bool = False) -> dict[str, Any]:
        """One day of Black Box's rows, the archive's count of that day taken with
        them, and when the two were read.

        The rows are kept while the reader is fresh and while the day's count has
        not moved; when it has, they are read again - at most once a minute, so a
        busy day cannot make every request a read.  The count that goes on the
        screen is the one taken with the rows, never a newer one.
        """
        from .blackbox import today as _today

        if not self.reference_in():
            return self._not_judged_yet(day)         # nothing read, nothing kept (block 25, section 1)
        reader = self.reader()
        with self.lock:
            held = getattr(self, "_drops_days", {}).get(day)
        now = utc_now()
        # Compass's own drop record for the day, beside the archive (block 17).
        # A line heard here is on the screen already (the heard layer); only the
        # lines heard elsewhere make the day worth reading again.
        if held is not None and held_as_read:
            return held                              # the Item screen's question: as the day was read
        record = self._record_events(day)
        elsewhere = len(record)                      # a past day holds no drop heard here
        own_seq = getattr(self, "_own_reads_seq", 0)
        asked = self.trades_asked_at()
        if held is not None:
            # A new read of the ledger: judged again (block 19, section 5).
            if held.get("trades_asked") != asked:
                held = dict(held)
                held["moved_by_the_ledger"] = True
            moved = counted is not None and held.get("archive_counted", held.get("counted")) != counted
            moved = moved or held.get("record") != elsewhere
            # A read of this PC's own landed: judged again at once (block 18, 5 (d)).
            moved = moved or held.get("own_reads", 0) != own_seq or bool(held.get("moved_by_the_ledger"))
            # ...and rows the live file says landed on it since (the page's poll).
            moved = moved or landed
            since = (now - held["read_at"]).total_seconds() if held.get("read_at") else None
            # A past day is never live: Black Box's file on this PC adds nothing to
            # it, and DEDICATED-PC keeps an old one at the default path - which made
            # every past day a whole read on every visit, 8.6 s for 17 September
            # (block 23, section 1).  It is read again on the reader's own interval.
            live = reader.live_here and (day == _today() or landed)
            due = reader.due() if not reader.live_here else (
                live or since is None or since >= reader.every.total_seconds())
            if not due and not moved:
                return held
            # A live source is never held for the minute: the file is on this
            # disk and the whole point of reading it is that a drop is on the
            # screen within a few seconds of landing (block 10, section 9).
            if not live and since is not None and since < self.DAY_AGAIN_SECONDS:
                return held                          # read again, but never twice in a minute
        if not reader.archive.present and reader.archive.unreachable and not record:
            # The NAS is not answering: the rows read before it stopped stay on
            # the screen, never "nothing to show yet" beside 920 of them.
            return held or {"verdicts": [], "counted": None, "read_at": None}
        started = time.perf_counter()
        fresh = self._read_the_day(day, record=record, elsewhere=elsewhere, own_seq=own_seq, asked=asked,
                                   counted=counted, now=now)
        # The kept days are ONE dict, merged into under the lock (block 26, section 2):
        # each read used to copy the dict, and the read that finished last wrote its
        # copy back without the day the other read had kept meanwhile.
        with self.lock:
            kept = getattr(self, "_drops_days", None)
            if kept is None:
                kept = self._drops_days = {}
            kept[day] = fresh
            self.days_read.append(day)
        self.log.info("read %s for the Drops tab in %.1f s%s", day, time.perf_counter() - started,
                      ", its verdicts as kept" if fresh.get("kept") else "")
        return fresh

    def _read_the_day(self, day: str, *, record: Sequence[Any], elsewhere: int, own_seq: int, asked: Any,
                      counted: int | None = None, now: _dt.datetime | None = None, inputs: Any = None,
                      bases: dict[str, Any] | None = None) -> dict[str, Any]:
        """One day read and judged whole: Black Box's rows and the record's, by the
        day's reads, with the archive's count of the day taken with them - one pass,
        the same for a past day and for today's kept rows (block 23, section 1).

        A past day's verdicts are taken from the day's kept file while everything the
        day was judged by is as it was, and kept there when it is judged (block 32,
        section 2: ``compass.judged``); today's never are."""
        from .blackbox import today as _today
        from .drops import read_day

        reader = self.reader()
        now = now or utc_now()
        joined: dict[str, int] = {}
        prices = self._market_prices()
        kept = self._keeper(day, asked, prices) if inputs is None and bases is None and day < _today() else None
        try:
            verdicts, _ = read_day(reader.archive, self.settings.storage.directory, day=day,
                                   record=record, types_of=self._types_of,
                                   cannot_sell=self._cannot_sell, counts=joined,
                                   own=self.own_reads_root(), trades_asked_at=asked, trading_post=True,
                                   prices=prices, recipes=self._makers(), vendor=self._vendor_pays,
                                   holdings=inputs.holdings if inputs is not None else None,
                                   post=inputs.post if inputs is not None else None, bases=bases, kept=kept,
                                   item_ways=self._ways())
        except Exception:                            # noqa: BLE001 - a day that will not read
            verdicts = []
        try:
            # Taken here, with the rows, so the two numbers in the heading are of
            # one moment: a count read a minute later belongs to a different day's
            # worth of play.
            counted_now = reader.archive.count(day)
        except Exception:                            # noqa: BLE001 - a day that will not count
            counted_now = counted
        # What the day holds is Black Box's rows and the record's own beyond the
        # ones both hold (block 17): never "2,584 of 2,578 recorded".
        ours_only = max(0, joined.get("record", 0) - joined.get("shared", 0))
        said = {"verdicts": verdicts, "read_at": now, "record": elsewhere, "archive_counted": counted_now,
                "own_reads": own_seq, "trades_asked": asked, "kept": bool(kept is not None and kept.taken),
                "counted": (counted_now + ours_only) if counted_now is not None else (ours_only or None)}
        if kept is not None and verdicts:
            # ...and the past day kept ready beside its verdicts (block 34, section 8).
            self._keep_ready(day, kept, verdicts, said)
        return said

    def _day_held(self, day: str) -> bool:
        """Whether this window has read that day already."""
        with self.lock:
            return day in (getattr(self, "_drops_days", None) or {})

    def _record_day_marks(self) -> dict[str, str]:
        """Every local day's own lines of Compass's record - this PC's, and the published one on a viewer -
        each as one name, in one pass over the lines the window keeps as their bytes (block 34, section 8);
        kept until the record grows."""
        from .droprecord import record_path
        from .readyday import record_mark

        places = [(record_path(self.settings.storage.state_directory), "_record_kept")]
        published = self.published_record_path()
        if published is not None:
            places.append((published, "_published_record_kept"))
        grown = [self._grown(path, cache) for path, cache in places]
        stamp = tuple((kept[0], len(kept[1])) for kept in grown)
        with self.lock:
            held = getattr(self, "_record_day_marks_kept", None)
        if held is not None and held[0] == stamp:
            return held[1]
        by_day: dict[str, list[bytes]] = {}
        for kept in grown:
            for raw, on in zip(kept[1], kept[4]):
                by_day.setdefault(on, []).append(raw)
        marks = {day: record_mark(lines) for day, lines in by_day.items()}
        with self.lock:
            self._record_day_marks_kept = (stamp, marks)
        return marks

    def _record_day_mark(self, day: str) -> str:
        """The day's own lines of Compass's record, as one name (``_record_day_marks``)."""
        from .readyday import record_mark

        return self._record_day_marks().get(day) or record_mark(())

    def _ready_marks(self) -> dict[str, Any]:
        """What every past day's kept verdicts rest on alike - Compass's code, the game data, Black Box's
        archive files - and when the ledger was asked: worked out once for a whole question."""
        from .graph.currencies import fingerprint_key, reference_fingerprint
        from .judged import code_mark

        graph = self.graph
        if graph is None:
            return {}
        try:
            return {"code": code_mark(), "reference": fingerprint_key(reference_fingerprint(graph)),
                    "archive": self._archive_marks(), "asked": self.trades_asked_at()}
        except Exception as exc:                     # noqa: BLE001 - what cannot be named is read whole
            self.log.debug("the days' marks cannot be named: %s", exc)
            return {}

    def _ready_day(self, day: str, prices: Mapping[int, Any], shared: Mapping[str, Any] | None = None) -> Any:
        """A past day kept ready (``readyday``), while everything it was judged by is as it was; None and the
        day is read as ever.  Held in memory once taken, and taken again only when the day's own record
        lines, or what every day rests on, have moved - its marks named again then."""
        from .drops import judged_by
        from .readyday import key_of, take

        shared = dict(shared) if shared is not None else self._ready_marks()
        if not shared:
            return None
        record = self._record_day_mark(day)
        stamp = (record, tuple(shared["archive"]), shared["code"], shared["reference"], str(shared["asked"]))
        with self.lock:
            held = (getattr(self, "_drops_ready", None) or {}).get(day)
        if held is not None and held[0] == stamp and held[1].prices_hold(prices):
            return held[1]
        try:
            marks = {"code": shared["code"], "reference": shared["reference"], "archive": shared["archive"],
                     **judged_by(self.settings.storage.directory, day, own=self.own_reads_root(),
                                 asked_at=shared["asked"]),
                     "priced": bool(prices)}
            found = take(self.settings.storage.state_directory, day, key_of(marks, record), prices,
                         folder=self._judged_days_folder())
        except Exception as exc:                     # noqa: BLE001 - a day not ready is read as ever
            self.log.debug("%s is not ready: %s", day, exc)
            return None
        with self.lock:
            kept = getattr(self, "_drops_ready", None)
            if kept is None:
                kept = self._drops_ready = {}
            if found is None:
                kept.pop(day, None)
            else:
                kept[day] = (stamp, found)
        return found

    def _keep_ready(self, day: str, keeper: Any, verdicts: Sequence[Any], said: Mapping[str, Any]) -> None:
        """A past day just read, kept ready for the next window's first search (block 34, section 8)."""
        from .readyday import keep, key_of

        try:
            keep(self.settings.storage.state_directory, day, key_of(keeper.marks, self._record_day_mark(day)),
                 verdicts, {key: (value.isoformat() if hasattr(value, "isoformat") else value)
                            for key, value in said.items() if key != "verdicts"}, keeper.looked_at(),
                 folder=self._judged_days_folder())
        except Exception as exc:                     # noqa: BLE001 - a day not kept is read whole next time
            self.log.debug("could not keep %s ready: %s", day, exc)

    def _judged_days_folder(self) -> Path:
        """Where this window keeps the drop days it judged: beside its state, or - the door - in a folder of its own
        that outlives the copy of his state it answers from (block 43, section 4)."""
        from .judged import folder_of

        if self.judged_folder is not None:
            return Path(self.judged_folder)
        return folder_of(self.settings.storage.state_directory)

    def _keeper(self, day: str, asked: Any, prices: Mapping[int, Any]) -> Any:
        """A past day's kept verdicts (``compass.judged``), under this PC's state folder (the door: its own folder,
        ``_judged_days_folder``): named
        by the game data, Black Box's archive files, Compass's code and everything the day
        is judged by (``drops.judged_by``).  None while there is no game data to name them by."""
        from .drops import judged_by
        from .graph.currencies import fingerprint_key, reference_fingerprint
        from .judged import Keeper, code_mark

        graph = self.graph
        if graph is None:
            return None
        try:
            marks = {"code": code_mark(), "reference": fingerprint_key(reference_fingerprint(graph)),
                     "archive": self._archive_marks(),
                     **judged_by(self.settings.storage.directory, day, own=self.own_reads_root(), asked_at=asked)}
        except Exception:                            # noqa: BLE001 - what cannot be named is judged whole
            return None
        return Keeper(self._judged_days_folder(), day, marks, prices)

    def _record_lines(self, day: str | None = None, having: int | None = None) -> list[dict[str, Any]]:
        """Every line of Compass's drop record on this PC, read as the file grows:
        only the bytes written since the last read are read (block 17).

        On a PC that only views, the merged record DEDICATED-PC publishes is read
        beside it (block 18, section 6): a drop only the recorder heard - this
        window closed - is on this PC's Drops tab too.  A line in both (the same
        "drop:<key>": this PC's own line, merged there) is one line, this PC's
        own; the two hearings of one message are folded after, as ever.

        ``day``: only the lines of that local day; ``having``: only the lines that
        name that thing among their items - each line parsed only when it is one of
        them (block 29, section 2)."""
        from .droprecord import record_path

        def parsed(kept: tuple) -> list[dict[str, Any]]:
            mark = b"[%d," % int(having) if having is not None else None
            return [json.loads(raw) for raw, on in zip(kept[1], kept[4])
                    if (day is None or on == day) and (mark is None or mark in raw)]

        own = parsed(self._grown(record_path(self.settings.storage.state_directory), "_record_kept"))
        published = self.published_record_path()
        if published is None:
            return own
        theirs = parsed(self._grown(published, "_published_record_kept"))
        if not theirs:
            return own
        keys = {str(line.get("key")) for line in own}
        return own + [line for line in theirs if str(line.get("key")) not in keys]

    def _record_days(self) -> set[str]:
        """The local days the record this PC reads holds a line of (its own, and the
        published one on a viewer)."""
        from .droprecord import record_path

        found = set(self._grown(record_path(self.settings.storage.state_directory), "_record_kept")[4])
        published = self.published_record_path()
        if published is not None:
            found |= set(self._grown(published, "_published_record_kept")[4])
        found.discard("")
        return found

    def _record_newest_map(self) -> dict[str, Any] | None:
        """The newest line of the record with a map: the published record's first, then
        this PC's own - newest first, as the lines read backwards find it."""
        from .droprecord import record_path

        places = [record_path(self.settings.storage.state_directory)]
        published = self.published_record_path()
        caches = ["_record_kept"]
        if published is not None:
            places.insert(0, published)
            caches.insert(0, "_published_record_kept")
        for path, cache in zip(places, caches):
            kept = self._grown(path, cache)
            if kept[5] >= 0:
                return json.loads(kept[1][kept[5]])
        return None

    def published_record_path(self) -> Path | None:
        """The merged drop record as this PC reads it: its copy's, or the mirror's
        on a viewer without a copy; None on the PC that records."""
        if not (self.viewer or self.reads_copy):
            return None
        from .local_copy import copy_root
        from .published_parts import DROPS_PUBLISHED
        from .publish import published_root

        root = copy_root(self.settings) or published_root(self.settings)
        return Path(root) / DROPS_PUBLISHED if root is not None else None

    def _grow_read(self, path: Path, cache: str) -> list[bytes]:
        """One drop record's lines, read as the file grows (block 17): each as the bytes
        it was written in (``_grown``)."""
        return list(self._grown(path, cache)[1])

    def _grown(self, path: Path, cache: str) -> tuple[int, list[bytes], bytes, Any, list[str], int]:
        """One drop record read as the file grows (block 17), kept as (where the reading
        ended, its drop lines, the part of a line not written whole yet, which file it
        is, each line's local day, where its newest line with a map is).  A line is kept
        as the bytes it was written in and parsed again where it is asked for (block 29,
        section 2): parsed, it is four times its bytes, and the record holds every day
        since the switch - a festival hour is 40,000 lines."""
        from gw2api.clock import local_day

        with self.lock:
            kept = getattr(self, cache, None) or (0, [], b"", None, [], -1)
        where, lines, rest, ident, days, mapped = kept
        try:
            stat = path.stat() if path.is_file() else None
            size = stat.st_size if stat is not None else 0
            # A file written again rather than grown - a merge that rewrote it, a
            # new file in its place - is read again from its start: which file it
            # is and its first bytes say so, whatever its size.
            head = b""
            if stat is not None:
                with path.open("rb") as handle:
                    head = handle.read(256)
            now = (stat.st_ino if stat is not None else 0, head[:min(len(head), where or 256)])
            if size < where or (ident is not None and now != ident):
                where, lines, rest, days, mapped = 0, [], b"", [], -1
            ident = (now[0], head)
            if size > where:
                with path.open("rb") as handle:
                    handle.seek(where)
                    chunk = rest + handle.read(size - where)
                where = size
                parts = chunk.split(b"\n")
                rest = parts.pop()
                lines, days = list(lines), list(days)
                for raw in parts:
                    try:
                        row = json.loads(raw)
                    except ValueError:
                        continue
                    if isinstance(row, dict) and row.get("kind") == "drop":
                        if row.get("map_id") is not None:
                            mapped = len(lines)
                        lines.append(raw)
                        days.append(sys.intern(local_day(row.get("at")) if row.get("at") else ""))
        except OSError:
            return (where, lines, rest, ident, days, mapped)
        with self.lock:
            setattr(self, cache, (where, lines, rest, ident, days, mapped))
        return (where, lines, rest, ident, days, mapped)

    def _record_events(self, day: str) -> list[Any]:
        """Compass's own drop record for one local day as archive-shaped rows: the
        file's lines and the drops heard here and not yet in it, the two hearings
        of one message folded into one drop, named and priced by ``droprecord.drop_price``
        (the higher of what buyers pay and what the vendor pays; block 24)."""
        return self._record_day(day)[1]

    def _record_day(self, day: str) -> tuple[list[dict[str, Any]], list[Any]]:
        """The day's lines of the record (the file's and the heard ones not in it yet) and
        their rows, folded and named: what a day is built from."""
        from .droprecord import fold, lines_on

        lines = list(lines_on(self._record_lines(day=day), day))
        keys = {str(line.get("key")) for line in lines}
        for line in self.heard_today():
            if str(line.get("key")) not in keys and lines_on([line], day):
                lines.append(line)
        graph = self.graph
        out: list[Any] = []
        for drop in fold(lines):
            out.extend(self._events_of(drop, graph))
        return lines, out

    @staticmethod
    def _events_of(drop: Mapping[str, Any], graph: Any) -> list[Any]:
        """A (folded) drop's rows, named and priced (``droprecord.to_events``)."""
        from .droprecord import to_events

        return to_events(drop, graph)

    def record_events_for(self, item_id: int) -> list[Any]:
        """Every time Compass's own record saw this thing arrive, any day (block
        17): for the item screen's "Where you got it"."""
        from .droprecord import fold, to_events

        lines = [line for line in self._record_lines(having=item_id)
                 if any(int(i) == int(item_id) and int(d) > 0 for i, d in (line.get("items") or ()))]
        keys = {str(line.get("key")) for line in lines}
        for line in self.heard_today():
            if str(line.get("key")) not in keys and any(int(i) == int(item_id) for i, _ in (line.get("items") or ())):
                lines.append(line)
        out: list[Any] = []
        for drop in fold(lines):
            out.extend(to_events(drop, self.graph))
        return out

    def verdict_on_the_drops_tab(self) -> Callable[[Any], Any]:
        """For the Item screen's "Where you got it" (block 23, section 4): a function
        that gives a row the verdict the Drops tab gives it - the day's kept verdicts,
        read once per day asked (today: the kept rows).  A row the day's read does not
        hold - older than the newest 20,000 rows of an import day in August - is judged
        on its own second, with the same reads and rules read_day uses."""
        from .blackbox import today as _today
        from .drops import event_key_of

        days: dict[str, dict[Any, Any]] = {}

        def verdict_of(event: Any) -> Any:
            day = event.local_day()
            index = days.get(day)
            if index is None:
                pairs = (self.today_kept()["verdicts"] if day == _today()
                         else list(self._day_verdicts(day, held_as_read=True)["verdicts"]))
                index = {}
                for one, verdict in pairs:
                    index.setdefault(("row", one.dedup_key), verdict)
                    index.setdefault(("drop", event_key_of(one)), verdict)
                days[day] = index
            found = index.get(("row", event.dedup_key)) or index.get(("drop", event_key_of(event)))
            return found if found is not None else self._verdict_of_its_second(event)

        return verdict_of

    def where_you_got_it(self, item_id: int) -> dict[str, Any]:
        """The Item screen's "Where you got it" (block 23, section 4), never waited for:
        answered at once when every day its rows fall on has been judged (the Drops tab's
        own verdicts, kept); otherwise "being worked out" while those days are read behind
        the screen, one at a time, and the page asks again."""
        from .blackbox import today as _today
        from .drops import WHERE_LOOKS_AT, WHERE_SUB, WHERE_YOU_GOT_IT, where_you_got_it
        from .screens.drops import row_of

        def being_worked_out() -> dict[str, Any]:
            return {"title": WHERE_YOU_GOT_IT, "subline": WHERE_SUB, "rows": [], "none": BEING_WORKED_OUT,
                    "since": "", "working": True, "item_id": int(item_id)}

        if not self.reference_in():
            return being_worked_out()                # no day is judged before its data (block 25, 1)
        archive = self.reader().archive
        record = self.record_events_for(item_id)
        try:
            candidates = list(archive.history_for(int(item_id), limit=WHERE_LOOKS_AT))
        except Exception:                            # noqa: BLE001 - the list says why, as ever
            candidates = []
        days = {e.local_day() for e in candidates + list(record) if e.local_day()} - {_today()}
        with self.lock:
            held = set(getattr(self, "_drops_days", {}))
        missing = sorted(days - held, reverse=True)
        if missing:
            self._read_days_later(missing)
            return being_worked_out()
        return {**where_you_got_it(archive, item_id, record=record, verdict_of=self.verdict_on_the_drops_tab(),
                                   words=lambda event, verdict: _from_and_waiting(row_of(event, verdict)),
                                   item_ways=self._ways()),
                "item_id": int(item_id)}

    def _read_days_later(self, days: Sequence[str]) -> None:
        """The days "Where you got it" needs, read behind the screen - one reader at a
        time, each day once, the newest first."""
        with self.lock:
            queue = getattr(self, "_days_wanted", None)
            if queue is None:
                queue = self._days_wanted = []
            for day in days:
                if day not in queue:
                    queue.append(day)
            if getattr(self, "_days_reading", False):
                return
            self._days_reading = True

        def run() -> None:
            try:
                while not self._stop.is_set():
                    with self.lock:
                        if not self._days_wanted:
                            self._days_reading = False
                            return
                        day = self._days_wanted.pop(0)
                    try:
                        self._day_verdicts(day, held_as_read=True)
                    except Exception as exc:  # noqa: BLE001 - that day stays unread; the list says so again
                        self.log.warning("the day %s could not be read for Where you got it: %s", day, exc)
            finally:
                with self.lock:
                    self._days_reading = False

        threading.Thread(target=run, name="compass-where-you-got-it", daemon=True).start()

    def _verdict_of_its_second(self, event: Any) -> Any:
        from .drops import Holdings, classify_all

        try:
            rows = self.reader().archive.of_the_second(event.occurred_at)
        except Exception:                            # noqa: BLE001 - a second that will not read says nothing
            return None
        if not any(one.dedup_key == event.dedup_key for one in rows):
            return None
        wanted = {one.entity_id for one in rows if one.entity_id is not None}
        holdings = Holdings.over(self.settings.storage.directory, [event.local_day()], wanted,
                                 own=self.own_reads_root())
        try:
            types = dict(self.reader().archive.item_types(wanted))
        except Exception:                            # noqa: BLE001
            types = {}
        types.update({k: v for k, v in self._item_types_of(rows).items() if k not in types})
        for one, verdict in classify_all(rows, holdings=holdings, item_types=types, recipes=self._makers(),
                                         item_ways=self._ways()):
            if one.dedup_key == event.dedup_key:
                return verdict
        return None

    def _cannot_sell(self, item_id: int) -> bool:
        """Compass knows this thing cannot be sold: bound by its own flags, or on
        the list of things the API offers that nobody can sell (block 17).  Not
        "no market read yet": that is not knowing, and changes no price."""
        graph = self.graph
        item = graph.reference.items.get(int(item_id)) if graph is not None else None
        if item is None:
            return False
        return bool(item.bound) or int(item_id) in getattr(graph.reference, "blacklist", ())

    def _vendor_pays(self, item_id: int) -> int | None:
        """What the vendor pays for one of this item, off the reference - the one table
        every drop's vendor price is read from (``droprecord.vendor_pays``)."""
        from .droprecord import vendor_pays

        graph = self.graph
        items = graph.reference.items if graph is not None else {}
        return vendor_pays(items.get(int(item_id)))

    def _day_inputs(self, day: str, asked: Any = None) -> Any:
        """What every verdict of the day is judged by (``keptday.Inputs``): every read of what
        he holds of the day and the one before it, of every thing (a drop of a thing the day
        has not seen yet is judged by them too), the ledger around it, what each thing is,
        the recipes, what cannot be sold, his rules - the same for the day built whole and
        for a drop judged the moment it lands (block 29, section 2)."""
        from .drops import Holdings, TradingPost
        from .keptday import Inputs

        root, own = self.settings.storage.directory, self.own_reads_root()
        return Inputs(holdings=Holdings.over(root, [day], None, own=own),
                      post=TradingPost.over(root, [day], own=own, asked_at=asked, prices=self._market_prices()),
                      types=self._types_known(), types_of=self._types_of, recipes=self._makers(),
                      cannot_sell=self._cannot_sell, alerts=self.alerts(), have_sound=self._have_sound,
                      ways=self._ways())

    def _ways(self) -> Mapping[int, str]:
        """What each thing's own description says is done with it - "opened", "salvaged" - read with the
        reference (``ReferenceData.ways``; block 36, section 1): the verb of a drop's "from" cell is the
        type's and these words' (``drops.verb_of``).  Empty before the reference is in."""
        graph = getattr(self, "graph", None)
        return getattr(getattr(graph, "reference", None), "ways", None) or {}

    def _types_known(self) -> dict[int, str]:
        with self.lock:
            found = getattr(self, "_types_kept", None)
            if found is None:
                found = self._types_kept = {}
            return found

    def _types_of(self, ids: Iterable[Any]) -> dict[int, str]:
        """What each of these things is - Container, Weapon, Trophy - the one answer for a
        day read whole and a drop judged at once (block 29, section 2): the reference's
        type, and for a thing the reference does not hold, Black Box's archive's (the two
        agree on every one of the 74,096 things both hold, measured 27 September).  Kept."""
        known = self._types_known()
        wanted = {int(i) for i in ids if i is not None}
        missing = wanted - set(known)
        if missing:
            graph = self.graph
            items = graph.reference.items if graph is not None else {}
            found = {i: str(items[i].type) for i in missing if i in items}
            rest = missing - set(found)
            if rest:
                try:
                    found.update({int(k): str(v) for k, v in self.reader().archive.item_types(rest).items()})
                except Exception:                    # noqa: BLE001 - an archive that will not say says nothing
                    pass
            # What neither says is asked once: a wallet currency's id, a thing new to both.
            found.update({i: "" for i in missing if i not in found})
            with self.lock:
                known.update(found)
        return {i: known[i] for i in wanted if i in known}

    def _item_types_of(self, events: Iterable[Any]) -> dict[int, str]:
        """The game's own type of each item on these rows: what tells a box opened
        from a thing sold, where the archive's item table has not got the item."""
        graph = self.graph
        items = graph.reference.items if graph is not None else {}
        return {int(i): items[int(i)].type for e in events if e.entity_kind == "item"
                for i in (e.entity_id, e.source_entity_id) if i is not None and int(i) in items}

    def _makers(self) -> Any:
        """The crafting and Mystic Forge recipes, read once per graph (block 20, 2)."""
        from .drops import Makers

        graph = getattr(self, "graph", None)
        if graph is None:
            return None
        kept = getattr(self, "_makers_kept", None)
        if kept is None or kept[0] is not graph:
            kept = (graph, Makers.from_graph(graph, self.settings.reference.directory))
            self._makers_kept = kept
        return kept[1]

    def _trade_rows(self) -> list[dict[str, Any]]:
        """Our own trades as feed rows, newest first.

        Read off the ledger the transactions job has been filling every six
        minutes since 2026-09-10.  Built once per ledger, because the job writes
        a file only when something actually changed.
        """
        from .screens import drops as screen

        with self.lock:
            ledger, graph = self.ledger, self.graph
            cached = getattr(self, "_trade_feed", None)
            if cached is not None and cached[0] is ledger:
                return cached[1]
        if ledger is None:
            return []
        items = graph.reference.items if graph is not None else {}
        rows = [screen.trade_row(trade, items.get(item_id))
                for item_id, trades in ledger.history.items() for trade in trades]
        rows.sort(key=lambda r: str(r.get("at") or ""), reverse=True)
        with self.lock:
            self._trade_feed = (ledger, rows)
        return rows

    # -- the drop alerts ----------------------------------------------------

    def alerts(self):
        """His five rules, read again only when their file's write time or size moves
        (block 29, section 2): they were read from the disk for every drop heard."""
        from .alerts import Alerts

        path = Alerts.file(self.settings.storage.state_directory)
        try:
            stat = path.stat()
            mark = (stat.st_mtime_ns, stat.st_size)
        except OSError:
            mark = None
        with self.lock:
            kept = getattr(self, "_rules_kept", None)
        if kept is not None and kept[0] == mark and mark is not None:
            return kept[1]
        found = Alerts.load(self.settings.storage.state_directory)
        with self.lock:
            self._rules_kept = (mark, found)
        return found

    def _have_sound(self, rule) -> bool:
        """Whether the rule's sound file is there - looked at again only when the sounds
        folder or his rules moved (block 29, section 2)."""
        from .alerts import Alerts

        if not rule.sound:
            return False
        folder = Alerts.sounds_dir(self.settings.storage.state_directory)
        try:
            mark = folder.stat().st_mtime_ns
        except OSError:
            mark = None
        with self.lock:
            kept = self.__dict__.setdefault("_sounds_kept", {})
            found = kept.get(rule.sound)
        if found is not None and found[0] == mark and mark is not None:
            return found[1]
        there = (folder / rule.sound).is_file()
        with self.lock:
            kept[rule.sound] = (mark, there)
        return there

    def judge_today(self) -> list:
        """What the alerts made of today's drops: every row's alert as the kept day decided
        it - as each drop landed, as a read judged it again, as the day was built (block 29,
        section 2) - oldest first.  His rules changed since: every row decided again, and
        the log told of what moved.  Before the reference is in, nothing (block 25, 1)."""
        kept = self.kept_today()
        if kept is None:
            # A day built without the reference is never judged: no line in the log, no
            # sound (block 25, section 1).  The first judgement comes once it is in.
            return []
        self._rules_now(kept)
        with self.judging_lock():
            return kept.decisions()

    def _rules_now(self, kept: Any) -> None:
        """His rules as the kept day decides by them: when the file moved (or a sound came),
        every row's alert decided again and the log told of what moved."""
        alerts = self.alerts()
        if kept.inputs.alerts is alerts:
            return
        with self.judging_lock():
            if kept.inputs.alerts is alerts:
                return
            moved = kept.rules_moved(alerts, self._have_sound)
            fired = [kept.fired(entry) for entry in moved]
        self._write_the_alerts_log(fired)

    def _judgements_to_write(self, fired: Iterable[Any]) -> list[Any]:
        """The judgements the alerts' log does not hold yet (block 20, section 3):
        each drop is written once, and again only when its reading changes - a wait
        that settles, a purchase recognised at the next ledger read - with its new
        reason, which is the newest the Settings box shows.  What today's log already
        holds is read once at the window's start, so a start writes nothing it holds;
        a new day starts empty.  The day's judge and the drops heard at once share it."""
        from gw2api.clock import local_day

        from .blackbox import today as _today

        day = _today()
        with self.lock:
            said = getattr(self, "_judged_said", None)
            if said is None or getattr(self, "_judged_said_day", None) != day:
                said = self._judged_in_the_log(day, local_day)
                self._judged_said, self._judged_said_day = said, day
            out = []
            for one in fired:
                # The reading is one of a few sentences: kept once, however many rows say it.
                key, reading = f"{one.at}|{one.item_id}", sys.intern(f"{one.rule}|{one.silent_because or ''}")
                if said.get(key) != reading:
                    said[key] = reading
                    out.append(one)
            return out

    def _judged_in_the_log(self, day: str, local_day: Callable[[Any], str]) -> dict[str, str]:
        """Today's judgements already in state/alerts/log.jsonl, the newest of each."""
        from .alerts import KIND_DROP, Alerts

        said: dict[str, str] = {}
        try:
            lines = Alerts.log_file(self.settings.storage.state_directory).read_text(encoding="utf-8").splitlines()
        except OSError:
            return said
        for line in lines:
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if not isinstance(row, dict) or str(row.get("kind") or KIND_DROP) != KIND_DROP:
                continue
            at = str(row.get("at") or "")
            if local_day(at) != day:
                continue
            said[f"{at}|{row.get('item_id')}"] = f"{row.get('rule')}|{row.get('silent_because') or ''}"
        return said

    def band(self) -> dict[str, Any] | None:
        """The alert band for every screen, unless he has dismissed this one: the day's
        alerts as the kept day decided them (block 29, section 4) - never the day judged
        again for the question."""
        from .screens.settings import band

        kept = self.kept_today()
        if kept is None:
            return None
        self._rules_now(kept)
        with self.judging_lock():
            judged = kept.sounded()
        # ...and the drops heard at once on this PC today (block 17, section 6), each
        # once: a drop that sounded the moment it landed stays sounded on the band, the
        # sound has played all the same.
        with self._heard_cond:
            heard = list(self._heard_sounded)
        loud = {f"{one.at}|{one.item_id}" for one in heard}
        judged = [one for one in judged if one.sounded or f"{one.at}|{one.item_id}" not in loud]
        seen = {f"{one.at}|{one.item_id}" for one in judged}
        judged += [one for one in heard if f"{one.at}|{one.item_id}" not in seen]
        judged.sort(key=lambda one: str(one.at))
        said = band(judged)
        if said is None:
            return None
        with self.lock:
            if getattr(self, "_dismissed", "") == said["key"]:
                return None
        return said

    def dismiss_band(self, key: str) -> dict[str, Any]:
        with self.lock:
            self._dismissed = str(key or "")
        return {"ok": True}

    def settings_screen(self) -> dict[str, Any]:
        from .alerts import Alerts, read_log
        from .screens import settings as screen

        alerts = self.alerts()
        folder = Alerts.sounds_dir(self.settings.storage.state_directory)
        sounds = {rule.sound: (folder / rule.sound).is_file()
                  for rule in alerts.rules if rule.sound}
        try:
            logon = self.logon_task().state()
        except Exception as exc:  # noqa: BLE001 - a switch that cannot be asked is said, never a crash
            logon = {"problem": str(exc)}
        watches = self.watches().watches
        sounds.update({w.sound: (folder / w.sound).is_file() for w in watches if w.sound})
        with self.lock:
            graph = self.graph
        built = screen.build(alerts, sounds=sounds,
                             log=read_log(self.settings.storage.state_directory, limit=20000), logon=logon,
                             saved_at=screen.saved_at_of(Alerts.file(self.settings.storage.state_directory)),
                             watches=watches, items=graph.reference.items if graph is not None else None)
        built["keys"] = self.keys_panel()
        return built

    # -- the key and the token (block 18, section 5) ------------------------------

    def runs_recorder(self) -> bool:
        """Whether this is the PC whose recorder reads the same settings file."""
        return not (self.viewer or self.reads_copy)

    def _drf_part(self) -> dict[str, Any] | None:
        """This PC's DRF listener as its own health says it: the window's own on a
        PC that only views, the recorder's health file's part on DEDICATED-PC."""
        status = self.drf_status()
        if status is not None:
            return status
        try:
            said = json.loads((Path(self.settings.storage.state_directory) / "market" / "market-health.json")
                              .read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        part = said.get("drf") if isinstance(said, dict) else None
        return part if isinstance(part, dict) else None

    def keys_panel(self) -> dict[str, Any]:
        from . import keyrows

        return keyrows.panel(key=self.settings.api_key,
                             token=keyrows.read_value(self.settings.config_path, "token")
                             or getattr(getattr(self.settings, "drf", None), "token", None),
                             runs_recorder=self.runs_recorder(), drf=self._drf_part())

    def save_key(self, body: Mapping[str, Any]) -> dict[str, Any]:
        """The key from the row: checked with the API first, then written into the
        settings file this window read, and taken by the window at once.  The value
        is in no answer and no log line."""
        from . import keyrows

        value = str(body.get("value") or "").strip()
        if value:
            problem = keyrows.check_key(self.settings, value)
            if problem:
                self.log.info("API key not saved: the API refused it")
                return {"ok": False, "problem": problem}
        try:
            keyrows.write_value(self.settings.config_path, "key", value)
        except keyrows.Refused as exc:
            return {"ok": False, "problem": str(exc)}
        self.reload_key()
        self.log.info("API key %s in %s", "saved" if value else "removed", self.settings.config_path)
        return {"ok": True, "state": keyrows.key_state(self.settings.api_key, runs_recorder=self.runs_recorder())}

    def save_token(self, body: Mapping[str, Any]) -> dict[str, Any]:
        """The token from the row: not checked here - the listener picks it up at
        once and the state line says what happened."""
        from . import keyrows

        value = str(body.get("value") or "").strip()
        try:
            keyrows.write_value(self.settings.config_path, "token", value)
        except keyrows.Refused as exc:
            return {"ok": False, "problem": str(exc)}
        listener = getattr(self, "drf", None)
        if listener is not None:
            listener.token_changed()
        self.log.info("DRF token %s in %s", "saved" if value else "removed", self.settings.config_path)
        return {"ok": True, "state": keyrows.token_state(value, self._drf_part())}

    def reload_key(self) -> None:
        """The key as the settings file now says it, taken without a restart: the
        window's client is made again on it, and this PC's own reads use it."""
        import dataclasses

        from gw2api.settings import load_settings

        fresh = load_settings(self.settings.config_path)
        with self.lock:
            self.settings = dataclasses.replace(self.settings, api_key=fresh.api_key)
            self._client = None

    # -- this PC's own reads of the account (block 18, section 5 (c)) --------------

    def _market_prices(self) -> Mapping[int, Any]:
        """The last prices read, by item (each with buy_price and sell_price), or none
        before the market has loaded."""
        market = getattr(getattr(self, "graph", None), "market", None)
        return getattr(market, "prices", None) or {}

    def trades_asked_at(self) -> _dt.datetime | None:
        """When the ledger of his trades was last asked (block 19, section 5): the
        recorder's transactions job (its health file - on a viewer the copy of it)
        and, on the PC that plays, this window's own reads, which read the trades
        too.  A thing that arrived after it waits: it may be a pickup."""
        from .manifest import parse_time
        from .own_reads import read_last
        from .viewer import state_for_reading

        found: list[_dt.datetime] = []
        try:
            said = json.loads(state_for_reading(self.settings, "market", "market-health.json")
                              .read_text(encoding="utf-8"))
            last = ((said.get("jobs") or {}).get("transactions") or {}).get("last") or {}
            if not last.get("error"):
                when = parse_time(last.get("started_at"))
                if when is not None:
                    found.append(when)
        except (OSError, ValueError, AttributeError):
            pass
        mine = read_last(self.own_reads_root())
        if mine.get("ok") and mine.get("trades"):
            when = parse_time(mine.get("at"))
            if when is not None:
                found.append(when)
        return max(found) if found else None

    def own_reads_root(self) -> Path:
        from .own_reads import own_root
        from .processes import machine_name

        return own_root(self.settings.storage.state_directory, machine_name())

    def start_own_reads(self) -> None:
        """On a PC that only views: read the account itself while the game runs here, and every ten minutes while
        the published read is older than that or the NAS is away (block 53, section 4)."""
        self.own_reader().start()

    def own_reader(self) -> Any:
        """This PC's one reader of its own account, made once (its cycle starts with ``start_own_reads``): the
        Refresh control on a viewer reads through it, so a press and the cycle never read at once (block 53)."""
        from .own_reads import OwnReads
        from .processes import machine_name

        with self.lock:
            if getattr(self, "own_reads", None) is None:
                self.own_reads = OwnReads(self.settings, machine_name(), key=lambda: self.settings.api_key,
                                          game_running=self._game_runs_here, log=self.log,
                                          on_read=self._own_read_landed, published=self.published_read)
            return self.own_reads

    def _game_runs_here(self) -> bool:
        found = getattr(self, "_own", None)
        return bool(found is not None and found.open)

    def _own_read_landed(self) -> None:
        """A read of this PC's own: what the plans stand on when it is the newest this PC can see, so the account is
        taken again and the plans built again on it at once (block 53, sections 2 and 3); the day's rows are judged
        again, as a new recorder read has them judged, and a drop heard next is judged on it."""
        with self.lock:
            self._own_reads_seq = getattr(self, "_own_reads_seq", 0) + 1
            loaded = self.graph is not None
        if loaded:
            try:
                self._take_the_account()
            except Exception as exc:                 # noqa: BLE001 - the read is on disk; the next reload takes it
                self.log.warning("this PC's own read could not be taken into the plans: %s", exc)
        self.judge_the_waiting("this PC's own read of the account", ledger=True)

    def set_alert(self, body: Mapping[str, Any]) -> dict[str, Any]:
        alerts = self.alerts()
        number = int(body.get("number") or 0)
        rule = alerts.set(number,
                          on=body.get("on") if "on" in body else None,
                          threshold=(int(body["threshold"]) if body.get("threshold") is not None
                                     else None),
                          sound=(str(body["sound"]) if body.get("sound") is not None else None))
        return {"ok": True, "rule": rule.to_dict()}

    def import_sound(self, number: int, name: str, data: bytes, *, watch: str = "") -> dict[str, Any]:
        """Keep the .wav he chose, and point that alert - or that watch (block 34, section
        4: the same file input as the alert rows) - at it.

        Only a .wav, and only into the alerts folder: a sound is a file the
        window plays, and nothing here writes anywhere else.
        """
        from .alerts import Alerts

        clean = "".join(c for c in str(name) if c.isalnum() or c in " ._-").strip()
        if not clean.lower().endswith(".wav"):
            raise ValueError("an alert sound has to be a .wav file")
        if not data:
            raise ValueError("that file is empty")
        folder = Alerts.sounds_dir(self.settings.storage.state_directory)
        folder.mkdir(parents=True, exist_ok=True)
        if watch:
            found = self.watches().find(str(watch))
            if found is None:
                raise ValueError("that watch is not on your list any more")
            (folder / clean).write_bytes(data)
            self.watches().set_sound(found.id, clean)
            self.log.info("watch sound %s", fields(item=found.name, sound=clean))
            return {"ok": True, "sound": clean}
        (folder / clean).write_bytes(data)
        alerts = self.alerts()
        alerts.set(int(number), sound=clean)
        return {"ok": True, "sound": clean}

    def spots(self) -> dict[str, Any]:
        """The parking spots, read once and kept with the resident data."""
        with self.lock:
            found = getattr(self, "_spots", None)
        if found is None:
            found = load_spots(self.settings.reference.directory)
            with self.lock:
                self._spots = found
        return found

    def spots_own(self) -> dict[str, tuple[int, ...]]:
        """The items each parking spot gives that nothing else in the game's data gives (block 57, section 4; his
        425): the bags answer for a parked spot only by those - every way on record of getting each item asked of the
        one lookup (``Everywhere.every_way``: the wiki's item-keyed facts, gw2.app's item pages, the recipes, the
        vendors, the achievements, the trading post, Get more's drop and salvage research), the spot itself set aside.
        Worked out once per one lookup (``everywhere``: once per read of the reference) and kept; the warm-up asks it
        first.  Nothing measured - an error - is no spot answered for by the bags: his own tick on every one."""
        try:
            graph, _ = self.snapshot()
            everywhere = self.everywhere(graph)
            spots = self.spots()
            with self.lock:
                kept = getattr(self, "_spots_own", None)
            if kept is not None and kept[0] is everywhere and kept[1] is spots:
                return kept[2]
            made = command_screen.own_items_by_spot(
                spots, lambda item_id, name: everywhere.every_way(item_id=item_id, name=name))
        except Exception as exc:                     # noqa: BLE001 - the bags then answer for no spot
            self.log.warning("the parking spots' own items were not worked out: %s", exc)
            return {}
        with self.lock:
            self._spots_own = (everywhere, spots, made)
        return made

    def event_facts(self) -> dict[str, Any]:
        """How each event starts, read once and kept with the resident data."""
        with self.lock:
            found = getattr(self, "_event_facts", None)
        if found is None:
            found = load_event_facts(self.settings.reference.directory)
            with self.lock:
                self._event_facts = found
        return found

    def mine(self) -> Mine:
        """His pins and his list.  Read fresh: it is small, and only he writes it."""
        return Mine.load(self.settings.storage.state_directory)

    def _the_feeds_way(self) -> dict[str, Any] | None:
        """The in-game overlay's way as its feed keeps it now (block 44, section 4) - none until the feed runs."""
        feed = self.__dict__.get("_overlay_feed")
        if feed is None:
            return None
        try:
            return feed.way_now()
        except Exception:                            # noqa: BLE001 - a line of the map box, never the map
            return None

    def _marked_maps(self) -> set[int]:
        """The maps he marked "every waypoint here is yours" (block 44, section 3); none when his list does not read."""
        try:
            return self.mine().unlocked_maps()
        except Exception:                            # noqa: BLE001 - a row's tick, never the map
            return set()

    #: Nothing prices a parking spot any more.  The owner decided on
    #: 2026-09-14 that the gold beside one is Fast Farming's own figure,
    #: which rides on the spot itself - so there is no walk to run behind
    #: the screen and no engine lock taken on the spots' behalf.

    def command_center(self) -> dict[str, Any]:
        """The whole screen, from the plans the Projects screen shows and the
        account the recorder read.

        The plans take about a minute the first time and after every new account
        snapshot.  They are not waited for: the checklist, the appointments and
        the gauges are answered from the account snapshot and the event data at
        once, Do next says what it is reading, and the screen asks again.
        """
        graph, _ = self.snapshot()
        built = self.plans_ready()
        reading = built is None
        if reading:
            self.build_plans_later()
            store = self.project_store()
            built = {"plans": {}, "reservations": None, "overlaps": [], "store": store}
        # The Appointments box keeps the last plans worked out while they are worked out again, so its rows - and
        # the overlay's "Next", which follows its first row - never flip (block 41, section 1b; his 191).
        for_the_box = built if not reading else self.plans_for_the_box()
        _, on_project = self.building_plans()
        reference = Path(self.settings.reference.directory)
        quiet = self.quiet_line(looked=not reading)
        if graph.account is not None:
            # The recorder's own word for a skipped read: no key, nothing read.
            graph.account.not_read_for_want_of_a_key = self.account_skipped_for_want_of_a_key()
        mine = self.mine()
        # The items each PARKED spot alone gives, which the bags answer by (block 57, section 4) - measured only
        # when a spot is parked: an empty list asks nothing of the one lookup.
        own = self.spots_own() if any(a.kind == command_screen.PARKING_KIND for a in mine.activities) else {}
        return command_screen.build(built["store"], built["plans"], account=graph.account,
                                    quiet=quiet, watched=self.watched_in_the_store()["says"]["lines"],
                                    mine=mine, names=graph.reference.items, own=own,
                                    events=self.events(), spots=self.spots(), graph=graph,
                                    archive=self.settings.storage.directory,
                                    prices_from=self.prices_behind_the_plans(graph, built["plans"]),
                                    pricing=self.pricing_now(),
                                    reading=reading, reading_seconds=self.plan_seconds(),
                                    reading_project=on_project,
                                    box_plans=(for_the_box or {}).get("plans"),
                                    # Places named the game's own way, as the overlay names them (block 38, 5).
                                    reference_dir=reference,
                                    lists={"wings": gamelists.wings(reference),
                                           "dungeons": gamelists.dungeons(reference),
                                           "rifts": gamelists.rifts(reference),
                                           # Which schedule entry a pinned boss or
                                           # chest is (block 12, section 5b).
                                           **self._schedule_pairing(reference)})

    # ------------------------------------------------ the gem store (block 13) --

    def store_view(self, now: _dt.datetime | None = None) -> dict[str, Any]:
        """Every thing of the gem store and its state (block 13, section 3).

        Kept until the next moment any state can change: the store's turnover at
        16:00 UTC, a new day (the day counts are the calendar's), or a load that
        lands (a new reading of the reference).  Between those the states are the
        same whatever the minute, so the tab opens on a kept answer instead of
        working out 2,036 states again every minute (block 3 said "keep the answer
        a minute"; this keeps it exactly as long as it stays true)."""
        from . import gemstore

        now = now or _dt.datetime.now(tz=_dt.timezone.utc)
        sources = gemstore.load(self.settings.reference.directory, viewer=self.viewer)
        with self.lock:
            kept = getattr(self, "_store_view", None)
        if kept is not None and sources is kept["sources"] and kept["now"] <= now < kept["until"]:
            return kept
        found = gemstore.things(sources)
        by_guid = gemstore.by_guid_of(found)
        states = {thing.key: gemstore.state_of(thing, sources, now, by_guid=by_guid) for thing in found}
        view = {"now": now, "until": gemstore.next_turn(now), "sources": sources,
                "things": {thing.key: thing for thing in found}, "by_guid": by_guid, "states": states,
                # A folded listing's key -> its row's key (block 15, section 6a).
                "aliases": gemstore.aliases_of(found)}
        with self.lock:
            self._store_view = view
        self._warm_the_ways(sources)
        return view

    def _ways_lock(self) -> Any:
        """The one lookup behind the hover's other ways is read by one thread at a time
        - its own lock, so a first read never holds up the rest of the window."""
        with self.lock:
            found = getattr(self, "_ways_lock_itself", None)
            if found is None:
                found = self._ways_lock_itself = threading.Lock()
        return found

    def _warm_the_ways(self, sources: Any) -> None:
        """The hover's "other ways to get it" reads the wiki's facts and the achievements
        the first time it is asked: done once in the background, so the first hover
        does not wait for it."""
        with self.lock:
            if getattr(self, "_ways_warmed", None) is sources:
                return
            self._ways_warmed = sources

        def warm() -> None:
            try:
                with self._ways_lock():
                    sources.other_ways(19993, "Bag Slot Expansion")
            except Exception:  # noqa: BLE001 - a warm-up that fails leaves the first hover slower, nothing else
                pass

        threading.Thread(target=warm, name="compass-store-ways", daemon=True).start()

    def stars(self) -> Any:
        from .stars import Stars

        return Stars(self.settings.storage.state_directory)

    def _stars_stamp(self) -> tuple:
        from .stars import DIRNAME, FILENAME

        path = Path(self.settings.storage.state_directory) / DIRNAME / FILENAME
        try:
            info = path.stat()
            return (info.st_mtime_ns, info.st_size)
        except OSError:
            return (None, None)

    def _his_stars(self, view: Mapping[str, Any]) -> tuple[set[str], list[Any]]:
        """His stars as the rows know them: a star on a listing folded into a row
        counts for the row, and its reminder follows it (block 15, section 6a).
        Two stars on one thing are one, the latest."""
        from dataclasses import replace

        aliases = view.get("aliases") or {}
        kept: dict[str, Any] = {}
        for star in self.stars().watched():
            key = aliases.get(star.key, star.key)
            if key not in kept or star.at >= kept[key].at:
                kept[key] = replace(star, key=key)
        return set(kept), list(kept.values())

    def gemstore_screen(self, now: _dt.datetime | None = None) -> dict[str, Any]:
        """The Gem store tab (block 13, section 6): every thing of the store, its
        state, "yours?", today's gold, the stars and the two boxes.

        Built once per state of the store and kept: the states are a minute's
        answer (store_view), and the rows are rebuilt only when those, his stars,
        his unlocks as the recorder read them or the gem rate change - so the tab
        opens on rows that are ready."""
        from . import gemstore, unlocks
        from .screens import gemstore as screen

        graph, _ = self.snapshot()
        view = self.store_view(now)
        account = getattr(graph, "account", None)
        exchange = getattr(graph.market, "exchange", None)
        read_at = unlocks.read_at(account)
        # What Black Box saw of the store's unlocks, asked once per change of the
        # archive, never once per row (block 16, section 1).
        seen_mark, seen = self._black_box_seen(view)
        key = (id(view), self._stars_stamp(), read_at, str(getattr(exchange, "observed_at", "") or ""),
               id(account), seen_mark)
        with self.lock:
            kept = getattr(self, "_store_payload", None)
        if kept is not None and kept[0] == key:
            return kept[1]
        from . import yours as yours_rule

        sources, when = view["sources"], view["now"]
        rows = []
        for thing_key, state in view["states"].items():
            thing = view["things"].get(thing_key)
            yours = (yours_rule.yours_of(thing, account, sources, view["by_guid"], seen, when)
                     if thing is not None else None)
            gold = (exchange.coins_to_buy_gems(state.price_now)
                    if (exchange is not None and state.price_now) else None)
            rows.append(screen.row(state, yours=yours, gold=gold, now=when))
        try:
            starred, watched = self._his_stars(view)
            boxes = gemstore.watched(view["states"], watched, when)
        except Exception as exc:  # noqa: BLE001 - an unreadable star file is said, never fatal
            self.log.warning("gem store stars not read: %s", exc)
            starred, boxes = set(), gemstore.watched(view["states"], [], when)
        payload = screen.build(view["states"], sources, rows=rows, boxes=boxes, starred=starred,
                               read_at=read_at, rate_words=self._gem_rate_words(exchange),
                               rate_at=getattr(exchange, "observed_at", ""), now=when)
        with self.lock:
            self._store_payload = (key, payload)
        return payload

    def _black_box_seen(self, view: Mapping[str, Any]) -> tuple[str, dict[int, Any]]:
        """What Black Box's archive saw arrive and go of the store's unlocks (block
        16, section 1): one question for every unlock's item id, asked again only
        when a copy of the archive has been written since, or the store changed.
        The Drops tab's reader is the one asked; an archive that will not answer
        is no answer, never a failed tab."""
        from . import yours

        marks = []
        for path in (self.settings.drops.live_archive_path, self.settings.drops.archive_path):
            try:
                marks.append(str(Path(path).stat().st_mtime_ns) if path else "-")
            except OSError:
                marks.append("-")
        mark = "|".join(marks)
        with self.lock:
            kept = getattr(self, "_seen_kept", None)
        if kept is not None and kept[0] == mark and kept[1] is view["sources"]:
            return mark, kept[2]
        try:
            ids = yours.unlock_ids(view["things"].values(), view["sources"])
            seen = yours.seen_in_archive(self.reader().archive, ids)
        except Exception as exc:  # noqa: BLE001 - no archive is "not known", never a failed screen
            self.log.warning("the gem store could not ask Black Box's archive: %s", exc)
            seen = {}
        with self.lock:
            self._seen_kept = (mark, view["sources"], seen)
        return mark, seen

    def gemstore_thing(self, key: str, now: _dt.datetime | None = None) -> dict[str, Any]:
        """The hover on one thing's name, written when it is first asked for: the
        official picture, the description, what is in it, in the store, earlier
        periods, its habit and the other ways to get it (block 13, section 6e)."""
        from .screens import gemstore as screen

        view = self.store_view(now)
        key = (view.get("aliases") or {}).get(str(key or ""), str(key or ""))
        state = view["states"].get(key)
        if state is None:
            return {"error": "the store has no such thing"}
        sources = view["sources"]
        with self._ways_lock():
            ways = sources.other_ways(state.item_id, state.name)
        return screen.hover(state, sources, now=view["now"], ways=ways)

    def star(self, body: Mapping[str, Any]) -> dict[str, Any]:
        """A press on a gem store star: on or off (block 13, section 5b)."""
        key = str(body.get("key") or "").strip()
        if not key:
            return {"error": "which thing? the star came without one"}
        name = str(body.get("name") or "").strip()
        on = bool(body.get("on"))
        view = self.store_view()
        aliases = view.get("aliases") or {}
        key = aliases.get(key, key)                    # a folded listing's star lands on its row
        state = view["states"].get(key)
        stars = self.stars()
        stars.set(key, name or (state.name if state is not None else key), on)
        if not on:
            # Off is off for the row: a star still on a listing folded into it
            # would light the row again (block 15, section 6a).
            for alias, row in aliases.items():
                kept = stars.stars.get(alias)
                if row == key and kept is not None and kept.on:
                    stars.set(alias, kept.name, False)
        self.log.info("gem store star %s", fields(thing=name or key, on=on))
        # The two boxes come back with the answer: the page redraws them from
        # what was kept, never from what it guessed.
        return {"ok": True, "key": key, "on": on, **self.watched_payload()}

    def watched_payload(self, now: _dt.datetime | None = None) -> dict[str, Any]:
        """Which things are starred, and the two boxes (block 13, 5b and 5c)."""
        boxes = self.watched_in_the_store(now)
        try:
            starred = sorted(self._his_stars(self.store_view(now))[0])
        except Exception:  # noqa: BLE001 - an unreadable file is said in the log, never fatal
            starred = []
        return {"starred": starred, "watched": boxes["watched"], "says": boxes["says"]}

    def watched_in_the_store(self, now: _dt.datetime | None = None) -> dict[str, Any]:
        """The Watched box, the box beside it and Appointments' lines: one function."""
        from . import gemstore

        view = self.store_view(now)
        try:
            stars = self._his_stars(view)[1]
        except Exception as exc:  # noqa: BLE001 - an unreadable file is said, never fatal
            self.log.warning("gem store stars not read: %s", exc)
            stars = []
        return gemstore.watched(view["states"], stars, view["now"])

    @staticmethod
    def _schedule_pairing(reference: Path) -> dict[str, Any]:
        """What pairs a boss or a map chest with its schedule entry: the wiki's
        answer to which meta pays each chest, and the maps' names."""
        from .sources.wiki_metas import load as load_metas

        said: dict[str, Any] = {"metas": {}, "map_names": {}}
        try:
            said["metas"] = load_metas(reference)
        except Exception:  # noqa: BLE001 - a pairing is a courtesy
            pass
        try:
            from .maps.places import map_names

            said["map_names"] = map_names(str(reference))
        except Exception:  # noqa: BLE001
            pass
        return said

    # -------------------------------------------------------- the quiet line --

    #: Where the last time he had this screen open is kept.  The window's own
    #: folder: it is a fact about this window, not about the market.
    LAST_LOOKED = "last-looked.json"

    def last_looked_path(self) -> Path:
        return Path(self.settings.storage.state_directory) / "window" / self.LAST_LOOKED

    def last_looked(self) -> str:
        try:
            said = json.loads(self.last_looked_path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return ""
        return str(said.get("at") or "")

    #: One look at the Command Center (block 35, section 5): its stamps are asked, and when they moved the page asks
    #: the screen itself a moment later - both answers carry the quiet line of the same look, never the second a count
    #: from the look the first had just marked (the served truth of section 5: "1 watch condition met" in the stamps'
    #: answer, "nothing on your watch list" in the screen's, which the page drew).
    ONE_LOOK_SECONDS = 10.0

    def quiet_line(self, *, looked: bool = True) -> dict[str, Any]:
        """What happened while he was not looking, counted and never announced.

        Counted against the last time this screen was really shown - not
        against every poll while it is still reading, or the count would be
        wiped before he had read it.
        """
        held = self.__dict__.get("_quiet_held")         # one tuple, set whole: no lock needed to read it
        if held is not None and time.monotonic() - held[0] < self.ONE_LOOK_SECONDS:
            return dict(held[1])
        from .conditions import Sounded
        from .gemstore import changes_for

        from .recipes import forged_words, matched_forges

        since = self.last_looked()
        # The watches this PC's own window heard turn met (block 35, section 5; the check of 5583e8a,
        # Finding 7): the recorder's count was written on DEDICATED-PC and never reached the PC he plays on.
        met = Sounded(self.settings.storage.state_directory).turned_since(since)
        # Of what moved in the store since he last looked, only what he watches,
        # and only arrivals, returns, sales and departures (block 13, 5e).
        try:
            # The change lines carry the key of their day: a row's and its folded
            # listings' keys alike count for a starred row (block 15, section 6a).
            view = self.store_view()
            starred = self._his_stars(view)[0]
            starred |= {alias for alias, row in (view.get("aliases") or {}).items() if row in starred}
        except Exception:  # noqa: BLE001 - no stars read is no stars
            starred = set()
        from .gemstore import watched_changes

        store = len(watched_changes(changes_for(self.settings, since=since), starred))
        # And the forges nobody had to be asked about, said once (block 4, section 1.3).
        forged = [forged_words(r) for r in
                  matched_forges(self.settings.storage.state_directory, since=since)]
        line = command_screen.quiet_line(last_looked=since, met=met, store=store, forged=forged)
        # And a NAS that is not answering, in the same plain sentence every
        # screen says it in: the Command Center said nothing on 16 September.
        from . import nas

        down = nas.words(self.settings.drops.archive_path)
        if down:
            line["note"] = f"{line.get('note') or ''} · {down}".strip(" ·")
        # A character the newest account read did not get back is carried, and said
        # here rather than quietly counted as gone (block 3, 7.4).
        account = getattr(self.graph, "account", None) if self.graph is not None else None
        carried = account.not_reread_words() if account is not None else ""
        if carried:
            line["note"] = f"{line.get('note') or ''} · {carried}".strip(" ·")
        if looked and not self.waiting_for_him:
            self._looked_now()
            self._quiet_held = (time.monotonic(), dict(line))
        return line

    def he_is_here(self) -> dict[str, Any]:
        """His first click or key in the window: from now the Command Center's
        quiet line counts from when he looks, as in a window he opened himself."""
        was = bool(self.waiting_for_him)
        self.waiting_for_him = False
        if was:
            self.log.info("his first click or key in the window the logon task opened: "
                          "the Command Center counts from when he looks")
        return {"ok": True, "was_waiting": was}

    # ------------------------------------------ Start Compass when Windows starts --

    def logon_task(self) -> Any:
        """The switch's task on this PC (block 16, section 7)."""
        if self._logon is None:
            from .logon import LogonTask

            self._logon = LogonTask(self.settings, log=self.log)
        return self._logon

    def set_logon(self, body: Mapping[str, Any]) -> dict[str, Any]:
        return self.logon_task().switch(bool(body.get("on")))

    def _looked_now(self) -> None:
        """He has this screen in front of him, so this is the moment to count from."""
        path = self.last_looked_path()
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            write_json_atomically(path, {
                "what": "The last time the Command Center was open on this window. What its one "
                        "quiet line counts from.",
                "at": _dt.datetime.now(tz=_dt.timezone.utc).isoformat()})
        except OSError as exc:                  # noqa: BLE001 - a line is not the screen
            self.log.debug("could not write when he last looked: %s", exc)

    # ------------------------------------------ the Diminishing returns tab --

    def returns_study(self) -> Any:
        """The study over the records this PC reads (block DR1, sections 1 and 2), kept for the
        window's life and read on as the records grow."""
        with self.lock:
            found = getattr(self, "_returns_study", None)
            if found is None:
                from .karma.study import study_for

                found = self._returns_study = study_for(self.settings)
                self._returns_lock = threading.Lock()
            return found

    def _returns(self, build: Callable[[Any, float], Any], now: float | None = None) -> Any:
        """One answer of the tab, worked out as of the clock (or ``now``) from the records as far as
        they have grown - one at a time: the study's records are read on while it works."""
        study = self.returns_study()
        with self._returns_lock:
            started = time.perf_counter()
            moved = study.refresh()
            if moved and not getattr(self, "_returns_read", False):
                self._returns_read = True
                self.log.info("read the records of the Diminishing returns tab in %.1f s",
                              time.perf_counter() - started)
            return build(study, _dt.datetime.now().timestamp() if now is None else now)

    def returns_screen(self, now: float | None = None) -> dict[str, Any]:
        """The whole tab (block DR1, sections 4 and 5)."""
        from .screens import returns as returns_screen

        return self._returns(lambda study, at: returns_screen.page(study, at), now)

    def returns_top(self, now: float | None = None) -> dict[str, Any]:
        """The top panel alone: what the tab asks once a second while he is in the game and it is
        the tab showing - the last 25 kills, the bars and the totals move as kills land."""
        from .screens import returns as returns_screen

        return self._returns(lambda study, at: {"top": returns_screen.top(study, at), "as_of": at}, now)

    def returns_character(self, name: str, now: float | None = None) -> dict[str, Any]:
        """One character's runs, newest first (block DR1, section 5: P3)."""
        from .screens import returns as returns_screen

        return self._returns(lambda study, at: returns_screen.character_page(study, name, at), now)

    # ------------------------------------------ the overlay in the game (overlay 1) --

    def overlay_feed(self) -> Any:
        """What the in-game overlay draws (overlay 1, section 1): kept once a second by a thread of its own
        from what this window holds, never worked out on the request (compass.overlay.Feed)."""
        found = self.__dict__.get("_overlay_feed")
        if found is None:
            from .overlay import FEED_MADE, Feed

            with FEED_MADE:
                found = self.__dict__.get("_overlay_feed")
                if found is None:
                    found = self._overlay_feed = Feed(self)
        return found

    def overlay_answer(self) -> dict[str, Any]:
        """``GET /api/overlay``: the kept answer, handed over."""
        return self.overlay_feed().answer()

    def returns_stamp(self, state: Path) -> str:
        """What the tab rests on: the karma record (the master, and on the PC he plays on the add-on's
        own files), the drop record, today's readings, and the clock's minute - "since then" grows
        with it."""
        from .karma.record import addon_folder, day_files
        from .viewer import is_viewer, state_for_reading

        marks = []
        folders = [state_for_reading(self.settings, "karma"), addon_folder(self.settings)[0]]
        if is_viewer(self.settings):
            # ...and DEDICATED-PC's positions as the copy keeps them (block DR2, section 1).
            folders.append(state_for_reading(self.settings, "positions"))
        for folder in folders:
            files = day_files(folder) if folder is not None else []
            newest = files[-1] if files else None
            try:
                marks.append(f"{len(files)}:{newest.stat().st_size}" if newest is not None else "-")
            except OSError:
                marks.append("-")
        for path in (state / "drops" / "drops.jsonl", state / "positions" / "latest.json"):
            try:
                marks.append(str(path.stat().st_mtime_ns))
            except OSError:
                marks.append("-")
        marks.append(_dt.datetime.now().strftime("%Y%m%d%H%M"))
        return "|".join(marks)

    # ------------------------------------------------------ what moved --

    #: The tabs, and what each one's screen depends on (block 15, section 4a).
    TABS = ("command", "market", "watches", "gemstore", "projects", "drops", "returns", "settings", "map")

    def stamps(self, *, showing: str = "") -> dict[str, Any]:
        """Per tab, the stamp of the newest thing that tab depends on: the
        recorder's published stamps, the store files' write times, the drops
        archive's newest row, the gem store states' save time, the trails list,
        the position's map (block 15, section 4a; list item 94).

        A few milliseconds: file write times and stamps already in memory, and
        nothing built.  A tab redraws only when its stamp moved since it was
        drawn.  ``showing`` names the tab he has in front of him: for the
        Command Center that is the moment its quiet line counts from, so the
        mark is written here and the fresh line handed back for the page to
        draw in place.
        """
        from .maps.pin import path_of as pin_path
        from .viewer import state_for_reading

        started = time.perf_counter()
        state = Path(self.settings.storage.state_directory)

        def mtime(path: Path) -> str:
            try:
                return str(path.stat().st_mtime_ns)
            except OSError:
                return "-"

        def read(*parts: str) -> Path:
            return state_for_reading(self.settings, *parts)

        graph = getattr(self, "graph", None)
        market = getattr(graph, "market", None)
        prices = str(getattr(market, "prices_at", "") or "")
        listings = str(getattr(market, "listings_at", "") or "")
        account = getattr(graph, "account", None)
        holdings = str(getattr(account, "holdings_at", "") or "") + "|" + str(getattr(account, "account_at", "") or "")
        try:
            folded = str(self.moves.folded().get("newest") or "")
        except Exception:                        # noqa: BLE001 - no fold is a stamp too
            folded = ""
        plans = str(getattr(self, "_plans_built", 0))
        position = self.position()
        on_map = str(getattr(position, "map_id", "") or "")
        with self.lock:
            checked = str(getattr(self, "_checked_version", 0))
            chosen = str(getattr(self, "_chosen", "") or "")
        stamps = {
            "command": "|".join((plans, prices, holdings, mtime(state / "projects" / "projects.json"),
                                 mtime(state / "command-center" / "mine.json"),
                                 mtime(read("market", "gemstore-changes.jsonl")),
                                 mtime(state / "market" / "gemstore-stars.json"),
                                 mtime(state / "trails" / "trails.json"), on_map)),
            "market": "|".join((prices, listings, folded, checked)),
            # His watch list on the Item tab (block 34, section 5): the reads its rows are decided
            # against, the fast lane's books among them, his list, and a read he asked for.
            "watches": "|".join((prices, listings, str(getattr(market, "watch_at", "") or ""),
                                 mtime(state / "market" / "watch.json"), checked)),
            "gemstore": "|".join((mtime(read("market", "gemstore-states.json")),
                                  mtime(state / "market" / "gemstore-stars.json"), prices)),
            "projects": "|".join((plans, prices, holdings, mtime(state / "projects" / "projects.json"),
                                  mtime(state / "projects" / "earned-by-playing.json"))),
            "drops": "|".join((mtime(Path(self.settings.drops.archive_path)),
                               str(getattr(market, "transactions_at", "") or ""), mtime(state / "ledger" / "holdbacks.json"),
                               # today's kept rows: a drop heard, a day judged again (block 23, 1)
                               str(getattr(self, "_today_seq", 0)))),
            "settings": "|".join((mtime(state / "alerts" / "alerts.json"), mtime(state / "alerts" / "log.jsonl"),
                                  mtime(state / "market" / "watch.json"))),
            "map": self.map_stamp(position),
            # The Diminishing returns tab (block DR1, section 4).
            "returns": AppState.returns_stamp(self, state),
        }
        said: dict[str, Any] = {"stamps": stamps, "at": _dt.datetime.now(tz=_dt.timezone.utc).isoformat()}
        if showing == "command":
            # He has the Command Center in front of him: the quiet line counts
            # from now, and its fresh words go back with the stamps.
            try:
                said["quiet"] = self.quiet_line(looked=True)
            except Exception as exc:             # noqa: BLE001 - a line, never the answer
                self.log.debug("the quiet line could not be worked out: %s", exc)
        said["ms"] = round((time.perf_counter() - started) * 1000.0, 1)
        return said

    def stamped(self, name: str, payload: Any, *, stamp: str | None = None) -> dict[str, Any]:
        """The tab's payload with the stamp it was built under, so the page can
        tell later whether it has moved.

        The stamp is read BEFORE the payload is built (``payload`` is the
        builder): a change that lands while the payload is being built - a
        trail deleted as the map window's once-a-second read was on its way
        (23 September, the truth of section 4b) - then shows as a moved stamp
        on the next read, and the page redraws once more.  A stamp read after
        the build would carry the change's mark on a body that predates it, and
        the page would keep that body until something else moved.
        """
        if stamp is None:
            stamp = ""
            try:
                stamp = self.stamps()["stamps"].get(name, "")
            except Exception as exc:             # noqa: BLE001 - a stamp, never the screen
                self.log.debug("no stamp for %s: %s", name, exc)
        if callable(payload):
            payload = payload()
        if isinstance(payload, dict) and "error" not in payload:
            payload["stamp"] = stamp
        return payload

    def command_search(self, text: str, *, now: _dt.datetime | None = None) -> dict[str, Any]:
        """What he can pin or add, from what the data already knows.

        Never a free-typed thing pretending to be one the API can see: an
        activity the API ticks has to be one of its own ids, and everything else
        is plainly his own words.  ``now``: the clock its "next at" and "on now"
        are counted from - the PC's own when not given (block 44, section 1(f):
        a test names its moment, outside a run, or it fails a quarter of an hour
        every three hours).
        """
        wanted = str(text or "").strip().lower()
        if len(wanted) < 2:
            return {"matches": []}
        found: list[dict[str, Any]] = []

        def add(rank: int, row: dict[str, Any]) -> None:
            if rank != NO_MATCH:
                found.append({**row, "_rank": rank})

        graph, _ = self.snapshot()
        reference = Path(self.settings.reference.directory)
        events = self.events()
        # One option per boss and per map chest (block 12, section 5b; his list,
        # item 63): "when i type golem mark II i get two options, why?" - the
        # schedule knew WHEN and ArenaNet's list knew what the game TICKS, and
        # each was offered on its own.  Each of ArenaNet's entries is paired with
        # the schedule's entry for the same thing, and offered once, with both.
        from .schedule import for_api
        from .screens.command import _the_entry_s_clock as the_entry_s_clock

        pairing = self._schedule_pairing(reference)
        metas, names_by_id = pairing["metas"], pairing["map_names"]
        now = now or _dt.datetime.now(tz=_dt.timezone.utc)
        theirs: list[tuple[str, str, str, str, Any]] = []
        paired: set[str] = set()
        # Named, not title-cased: "Tequatl the Sunless", not "Tequatl The
        # Sunless"; "Janthir Syntri: Hero's Choice Chest", whose id still says
        # wild_island.
        for kind, prefix, folder, filename, table in (
                ("world boss", "worldboss", "api-worldbosses", "worldbosses.jsonl", gamelists.WORLD_BOSSES),
                ("map chest", "mapchest", "api-mapchests", "mapchests.jsonl", gamelists.MAP_CHESTS)):
            for row in _rows_of(reference / folder / filename):
                key = str(row.get("id") or "")
                if not key:
                    continue
                said = gamelists.named(table, key)
                pair = for_api(events, kind=kind, key=key, name=said, metas=metas, names_by_id=names_by_id)
                if pair is not None:
                    paired.add(pair[0])
                theirs.append((kind, prefix, key, said, pair))
        from .sources.estreya import next_said

        for name, event in events.items():
            if name in paired:
                continue                      # offered once, with the boss or the chest it is
            # "Next at 01:35." - when it is on, from the schedule's own clock (block 40, section 4; the picture's
            # P2); the category only where the schedule puts no clock on it.
            start, note = next_said(event, now)
            add(_matched(wanted, name),
                {"what": name, "kind": "event", "key": name,
                 "note": note or str(event.get("category") or ""), "_start": start})
        # The game's own tasks and clocks (block 40, sections 3 and 4): the raid bounties, the weekly strikes, the
        # agents, WvW, the weekly reset, the daily crafts - each by its name and the words he would type for it.
        seen = tasks.Seen(reference, getattr(graph, "account", None), None,
                          getattr(getattr(graph, "reference", None), "items", None) or {}, now)
        for option in tasks.offered(seen):
            texts = option.pop("answers_to")
            add(_matched(wanted, *texts), option)
        from .everywhere import no_time

        for kind, prefix, key, said, pair in theirs:
            texts = [said, key.replace("_", " ")] + ([pair[0]] if pair else [])
            # The box's own words for its row - "on now, every 2 hours" while the run is on (block 41, section 1d).
            when = the_entry_s_clock(pair[1], now) if pair else ""
            if not pair and kind == "map chest" and key in metas:
                # No schedule on disk has its map: the meta the wiki names, and
                # "no time on record" or "no timer: players start it" - never a
                # guessed time (block 14, section 6b; list item 79).
                facts = metas[key]
                when = no_time(str(facts.meta or ""), bool(facts.on_a_timer))
                texts.append(str(facts.meta or ""))
            add(_matched(wanted, *texts),
                {"what": said, "kind": kind,
                 # The key the game's own tick is read with (api_progress).
                 "key": f"{prefix}:{key}",
                 "note": " · ".join(p for p in (kind, when) if p),
                 "event": pair[0] if pair else "", "_start": next_said(pair[1], now)[0] if pair else None})
        # A raid is eight wings and thirty encounters, and he runs encounters:
        # "cairn" has to find Cairn the Indomitable, not only the wing he is in.
        for wing in gamelists.wings(reference):
            add(_matched(wanted, wing.name),
                {"what": wing.name, "kind": "raid", "key": f"wing:{wing.id}",
                 "note": f"raid wing, {len(wing.encounters)} {wing.word}"})
            for boss in wing.encounters:
                add(_matched(wanted, boss.name),
                    {"what": boss.name, "kind": "raid",
                     "key": f"encounter:{boss.id}", "note": f"raid, {wing.name}"})
        # The same for dungeons: nobody runs "Ascalonian Catacombs", they run
        # Hodgins.
        for dungeon in gamelists.dungeons(reference):
            add(_matched(wanted, dungeon.name),
                {"what": dungeon.name, "kind": "dungeon", "key": f"dungeon:{dungeon.id}",
                 "note": f"dungeon, {len(dungeon.paths)} paths"})
            for path in dungeon.paths:
                add(_matched(wanted, path.name, f"{dungeon.name}: {path.name}"),
                    {"what": f"{dungeon.name}: {path.name}", "kind": "dungeon",
                     "key": f"path:{path.id}", "note": f"dungeon path, {dungeon.name}"})
        # The rift maps answer to their own name and to the two words he would
        # actually type for them.
        for rift in gamelists.rifts(reference):
            where = f"{rift.map}, {rift.waypoint_name}" if rift.waypoint_name else rift.map
            add(_matched(wanted, rift.name, rift.map, *gamelists.RIFT_WORDS),
                {"what": rift.name, "kind": "rift", "key": f"rift:{rift.achievement_id}",
                 "note": f"weekly rift hunting · {where}", "waypoint": rift.waypoint})
        for name in _daily_fractals(Path(self.settings.reference.directory), now):
            add(_matched(wanted, name),
                {"what": name, "kind": "fractal", "key": name, "note": "today's fractals"})
        # Within a rank, what comes round soonest first (the picture's P2: Dusk 01:35, Night 01:40, Dawn 02:35, Day
        # 02:40 in Castora; block 40, section 4), then the shorter name.
        far = _dt.datetime.max.replace(tzinfo=_dt.timezone.utc)
        found.sort(key=lambda m: (m["_rank"], m.get("_start") or far, len(m["what"]), m["what"]))
        # The page shows every match it is sent (block 44, section 1(d); his 277: "rift" showed 8 of its 17 rift maps,
        # and nothing said more existed); past SEARCH_SHOWN the answer says how many it held back, and the page says it.
        said: dict[str, Any] = {"matches": [{k: v for k, v in m.items() if k not in ("_rank", "_start")}
                                            for m in found[:SEARCH_SHOWN]]}
        if len(found) > SEARCH_SHOWN:
            said["more"] = len(found) - SEARCH_SHOWN
            said["more_words"] = SEARCH_MORE.format(more=f"{said['more']:,}")
        return said

    def command_post(self, path: str, body: Mapping[str, Any]) -> dict[str, Any]:
        """Pin, unpin, add, remove, tick - his own file, and nothing else."""
        mine = self.mine()
        what = path[len("/api/command/"):]
        if what == "pin":
            kind, key = str(body.get("kind") or "event"), str(body.get("key") or "")
            if kind == tasks.KIND:
                # One of the game's tasks (block 40, section 3): by its own key and its own name, never typed free.
                task = tasks.BY_KEY.get(key)
                if task is None or task not in tasks.OFFERED:
                    raise ValueError(f"there is no task called \"{key}\" to pin")
                had = {p.id for p in mine.pins}
                pin = mine.pin(task.name, kind=kind, key=task.key)
                if task is tasks.PSNA and pin.id not in had:
                    # The agents' places, and the day's goods he buys from them: one row each, the goods his to
                    # tick (the picture's P1 row 4 and P3 row 4).
                    mine.add(tasks.PSNA_GOODS.name, kind=tasks.KIND, cadence="daily", key=tasks.PSNA_GOODS.key)
                return {"ok": True, "pin": pin.to_dict()}
            pin = mine.pin(str(body.get("what") or ""), kind=kind, key=key)
            return {"ok": True, "pin": pin.to_dict()}
        if what == "unpin":
            return {"ok": mine.unpin(str(body.get("id") or ""))}
        if what == "activity":
            kind = str(body.get("kind") or OWN_WORDS)
            if kind not in API_KINDS and kind != OWN_WORDS:
                raise ValueError(f"what kind of activity is that? one of: {', '.join(API_KINDS)}, or your own words")
            cadence = str(body.get("cadence") or "daily")
            if cadence not in CADENCES:
                raise ValueError(f"how often must be one of: {', '.join(CADENCES)}")
            made = mine.add(str(body.get("what") or ""), kind=kind, cadence=cadence,
                            at=str(body.get("at") or ""), key=str(body.get("key") or ""))
            return {"ok": True, "activity": made.to_dict()}
        if what == "waypoints":
            # "every waypoint here is yours" (block 44, section 3): one click on the map box marks the map, one more
            # takes the mark away; the route counts every waypoint of a marked map as his.
            from .maps import maps_on_disk

            try:
                map_id = int(body.get("map_id"))
            except (TypeError, ValueError):
                raise ValueError("which map? its id") from None
            found = maps_on_disk(str(self.settings.reference.directory)).get(map_id)
            if found is None:
                raise ValueError(f"there is no map {map_id} in the game's map data")
            on = bool(body.get("on", True))
            mine.mark_unlocked(map_id, found.name, on)
            return {"ok": True, "map_id": map_id, "on": map_id in mine.unlocked_maps()}
        if what == "park":
            # A spot he parks at is an activity on his list, daily, so it is
            # ticked and taken off exactly like everything else he chose.
            name = str(body.get("what") or "").strip()
            if name not in self.spots():
                raise ValueError(f"there is no parking spot called \"{name}\" on record")
            found = next((a for a in mine.activities
                          if a.kind == PARKING_KIND and a.what.lower() == name.lower()), None)
            if found is not None:
                mine.remove(found.id)
                return {"ok": True, "parked": False, "what": name}
            made = mine.add(name, kind=PARKING_KIND, cadence="daily")
            return {"ok": True, "parked": True, "what": name, "activity": made.to_dict()}
        if what == "remove":
            return {"ok": mine.remove(str(body.get("id") or ""))}
        if what == "tick":
            found = mine.tick(str(body.get("id") or ""), done=bool(body.get("done", True)))
            if found is None:
                raise ValueError("that activity is not on your list")
            return {"ok": True, "activity": found.to_dict()}
        raise ValueError(f"not found: {path}")

    # -- a forge Compass saw on the account ---------------------------------

    def forge_question(self) -> dict[str, Any] | None:
        """The oldest thing Compass saw and has not been told about."""
        from .forgewatch import Questions

        queue = Questions.load(self.settings.storage.state_directory)
        # The oldest one he has not answered and has not put off until the next
        # time Compass opens (block 11, section 10).
        question = next((one for one in queue.waiting if one.id not in self._later), None)
        return question.for_screen() if question is not None else None

    #: Questions he has put off until the next time Compass opens.  In memory
    #: on purpose: "Later" is not an answer and nothing about it is written
    #: down (block 11, section 10).
    _later: set = set()

    def answer_forge_question(self, body: Mapping[str, Any]) -> dict[str, Any]:
        """His yes or his no.

        Yes writes the recipe down exactly as if he had typed it in, with the
        source that says where it came from, and every plan uses it at once.  No
        writes nothing at all - and that event is never asked about again.
        """
        from .forgewatch import Questions
        from .recipes import SEEN_AND_CONFIRMED, Input as RecipeInput, MYSTIC_FORGE, RecipeBook

        said_yes = bool(body.get("yes"))
        answer = str(body.get("answer") or ("yes" if said_yes else "no")).lower()
        queue = Questions.load(self.settings.storage.state_directory)
        question = queue.get(str(body.get("id") or ""))
        if question is not None and answer == "later":
            # Hidden while he plays, and asked again the next time Compass
            # opens: nothing is written down, so a restart forgets it (block
            # 11, section 10).
            self._later.add(question.id)
            return {"ok": True, "later": True, "question": self.forge_question()}
        if question is not None and answer == "another-way":
            # He gets this one another way: never asked about again, and
            # nothing recorded about how it is made.
            queue.got_it_another_way(question.item_id, question.id)
            return {"ok": True, "another_way": True, "question": self.forge_question()}
        if question is None:
            raise ValueError("that question is not waiting for an answer any more")
        if question.answered:
            return {"ok": True, "already": question.answered, "question": None}
        if question.not_asked_any_more:
            # Closed under him because the rule changed: a way on record makes
            # the thing, so it is not a question any more (block 10, section 1).
            return {"ok": True, "already": "not asked any more",
                    "because": question.not_asked_any_more, "question": self.forge_question()}
        recipe = None
        if said_yes:
            # Yes is not the recipe: the form he confirmed is.  What comes back
            # is checked against the item data exactly as a typed-in one is, and
            # only then written down - with the time Compass saw the forge.
            said = body.get("recipe")
            if not isinstance(said, Mapping):
                raise ValueError("say which recipe you confirmed: yes opens the form, the form saves it")
            output, inputs, where = self._recipe_from(said)
            book = RecipeBook.load(self.settings.storage.state_directory)
            made = book.add(output_item_id=output.id, output=output.name,
                            output_count=max(1, int(said.get("output_count") or 1)),
                            inputs=inputs, where=where, source=SEEN_AND_CONFIRMED,
                            seen_at=question.seen_at)
            recipe = made.to_dict()
            self.recipes_changed(book)
        queue.answer(question.id, said_yes)
        self.log.info("forge question answered %s", fields(item=question.item, said="yes" if said_yes else "no"))
        return {"ok": True, "said": "yes" if said_yes else "no", "recipe": recipe,
                "question": self.forge_question()}

    # -- recipes he told Compass himself ------------------------------------

    def _recipe_from(self, body: Mapping[str, Any]) -> tuple[Any, list[RecipeInput], str]:
        """What the form sent, checked against the item data.

        The page picks from a list; this is the place that makes sure what
        arrived really is on that list.  An item that is not, or a place that is
        not the forge, a discipline or a vendor the database knows, is refused
        with the reason.  Both forms come through here - the one he types in on
        the Item screen, and the one the band fills in from a forge it saw.
        """
        graph, _ = self.snapshot()
        items = graph.reference.items

        def an_item(raw: Any, what: str) -> Any:
            try:
                found = items.get(int(raw))
            except (TypeError, ValueError):
                found = None
            if found is None:
                raise ValueError(f"{what} is not an item on the list; pick it from the list as you type")
            return found

        def a_quantity(raw: Any, what: str) -> int:
            try:
                value = int(raw)
            except (TypeError, ValueError):
                value = 0
            if value < 1:
                raise ValueError(f"{what} needs a number of at least one")
            return value

        output = an_item(body.get("output_item_id"), "what it makes")
        rows = [r for r in (body.get("inputs") or ()) if isinstance(r, Mapping)]
        if not rows:
            raise ValueError("say what goes into it: a recipe with no inputs is not a recipe")
        currencies = graph.reference.currencies

        def a_currency(raw: Any) -> tuple[int, str]:
            try:
                which = int(raw)
            except (TypeError, ValueError):
                which = 0
            name = currencies.get(which) if which else None
            if not name:
                raise ValueError("one of the inputs is not a currency on the list; pick it from the "
                                 "list as you type")
            return which, str(name)

        inputs = []
        for row in rows:
            if row.get("currency_id"):
                # A wallet currency goes in exactly as an item does: the form
                # offers it, this checks it is one the game has (block 11,
                # section 10).
                which, name = a_currency(row.get("currency_id"))
                inputs.append(RecipeInput(0, name, a_quantity(row.get("quantity"), f"how much {name}"),
                                          which))
                continue
            item = an_item(row.get("item_id"), "one of the inputs")
            inputs.append(RecipeInput(item.id, item.name, a_quantity(row.get("quantity"), f"how many {item.name}")))
        return output, inputs, self.check_where(str(body.get("where") or ""))

    def record_recipe(self, body: Mapping[str, Any]) -> dict[str, Any]:
        """Save a recipe the data does not have, and use it at once."""
        output, inputs, where = self._recipe_from(body)

        def a_quantity(raw: Any, what: str) -> int:
            try:
                value = int(raw)
            except (TypeError, ValueError):
                value = 0
            if value < 1:
                raise ValueError(f"{what} needs a number of at least one")
            return value

        book = RecipeBook.load(self.settings.storage.state_directory)
        recipe = book.add(output_item_id=output.id, output=output.name,
                          output_count=a_quantity(body.get("output_count") or 1, "how many it makes"),
                          inputs=inputs, where=where)
        self.recipes_changed(book)
        self.log.info("recipe recorded %s", fields(item=output.name, where=where, inputs=len(inputs)))
        return {"ok": True, "recipe": recipe.to_dict(), "told_by": recipe.told_words}

    def decide_recipe(self, body: Mapping[str, Any]) -> dict[str, Any]:
        """His answer to a disagreement: keep mine, or use theirs."""
        try:
            item_id = int(body["output_item_id"])
        except (KeyError, TypeError, ValueError):
            raise ValueError("say which recipe you are deciding about")
        keep = bool(body.get("keep_mine"))
        book = RecipeBook.load(self.settings.storage.state_directory)
        if not book.for_output(item_id):
            raise ValueError("there is no recipe of yours for that item")
        against = str(body.get("against") or "")
        decision = book.decide(item_id, keep_mine=keep, against=against)
        self.recipes_changed(book)
        self.log.info("recipe decision %s", fields(item=item_id, kept=keep, against=against or None))
        return {"ok": True, "kept": decision.kept, "output_item_id": item_id}

    def check_where(self, said: str) -> str:
        """The one place a recipe can happen, checked against the known lists."""
        wanted = said.strip()
        if not wanted:
            raise ValueError("say where it is made: the Mystic Forge, a discipline, or a vendor")
        for known in (MYSTIC_FORGE, *DISCIPLINES):
            if wanted.lower() == known.lower():
                return known
        graph, _ = self.snapshot()
        curated = getattr(graph, "curated", None)
        names = curated.vendor_names() if curated is not None else ()
        for known in names:
            if wanted.lower() == known.lower():
                return known
        raise ValueError(f"\"{wanted}\" is not the Mystic Forge, a crafting discipline, or a vendor on "
                         f"the list; pick one from the list")

    def where_options(self, text: str = "") -> dict[str, Any]:
        """What the Where field offers: the forge, the disciplines, and the vendors
        the addon database knows, narrowed by what he has typed so far."""
        wanted = text.strip().lower()
        graph, _ = self.snapshot()
        curated = getattr(graph, "curated", None)
        vendors = curated.vendor_names() if curated is not None else ()
        fixed = [MYSTIC_FORGE, *DISCIPLINES]
        if wanted:
            fixed = [n for n in fixed if wanted in n.lower()]
            matched = [n for n in vendors if wanted in n.lower()][:25]
        else:
            matched = []
        return {"places": fixed, "vendors": matched,
                "hint": "Mystic Forge, a crafting discipline, or a vendor's name"}

    def recipes_changed(self, book: RecipeBook | None = None) -> None:
        """A recipe was written: every answer that counted recipes is now wrong.

        The graph is handed the new book, its costed answers are thrown away, and
        the plans and the Get more answers go with them - "used at once" is the
        whole point of typing it in.
        """
        with self.lock:
            graph = self.graph
            if graph is not None:
                graph.yours = book if book is not None else RecipeBook.load(self.settings.storage.state_directory)
                graph.disagreements = Disagreements.load(self.settings.storage.state_directory)
                graph._cost_memo.clear()
                graph._value_memo.clear()
            self.plans_are_stale()
            # The one lookup names his own recipes among the ways to make a thing.
            self._everywhere = None
            if self._marks is not None:
                fresh = self.marks()
                self._marks["recipes"] = fresh["recipes"]
                self._marks["disagreements"] = fresh["disagreements"]
        with self._jobs_lock:
            self._jobs.clear()

    def reload_ledger(self) -> None:
        ledger = Ledger.load(self.settings.storage.directory, self.manual_path, again=self.ledger)
        with self.lock:
            self.ledger = ledger
            if self._marks is not None:
                self._marks["manual"] = self.marks()["manual"]

    def parts_that_moved(self, fresh: Mapping[str, str]) -> list[str]:
        """Which parts of the resident data these marks say have changed.

        In PART_ORDER, so the log reads the same way every time and the
        reference data - which everything else rests on - is seen first.
        """
        held = dict(self._marks or {})
        moved = {PART_OF_MARK[kind] for kind, value in fresh.items()
                 if kind in PART_OF_MARK and held.get(kind) != value}
        return [part for part in PART_ORDER if part in moved]

    def marks_that_moved(self, part: str, fresh: Mapping[str, str]) -> list[str]:
        """Which of this part's marks moved, and from what to what.

        The part alone was not enough to read a log by: three marks belong to the
        prices part and two to the books, and a window reloading twice in a
        minute could not be told from one reloading once for two reasons.
        """
        held = dict(self._marks or {})
        said = []
        for kind, value in fresh.items():
            if PART_OF_MARK.get(kind) != part or held.get(kind) == value:
                continue
            was, now = str(held.get(kind) or "nothing"), str(value or "nothing")
            said.append(f"{kind} {was[:24]} -> {now[:24]}")
        return said

    def reload_part(self, part: str, why: Iterable[str] = ()) -> float:
        """Read one part of the data again, and only what that part feeds.

        Each one says in the log what it was, what moved and how long it took, so
        a window that reloads every minute says which part is moving and why
        (step 6, block 6, section 1).
        """
        started = time.monotonic()
        if part == "prices":
            self._reload_prices()
        elif part == "listings":
            self._reload_books()
        elif part == "exchange":
            self._reload_exchange()
        elif part == "account":
            self._reload_account()
        elif part == "trades":
            self.reload_ledger()
        elif part == "recipes":
            self.recipes_changed()
        elif part == "projects":
            self.forget_the_plans()
        else:                                        # pragma: no cover - PART_ORDER holds the rest
            raise ValueError(f"there is no part called {part}")
        seconds = time.monotonic() - started
        said = "; ".join(why)
        self.log.info("reloaded %s in %.1f s%s", part, seconds, f" ({said})" if said else "")
        return seconds

    def forget_the_plans(self) -> None:
        """The plans are out of date, whatever else is not: worked out again behind
        the screen, the kept ones served meanwhile (block 22, section 3a)."""
        self.plans_are_stale()

    def _reload_prices(self) -> None:
        """A newer prices sweep: the prices, the gem exchange, and everything
        costed from them.  The order books already read are carried over - they
        are sweeps of their own, with their own times on them - and so is the
        note of which snapshot has been indexed."""
        from .graph.factory import load_market

        fresh = load_market(self.settings)
        with self.lock:
            graph = self.graph
            if graph is None:
                return
            was = graph.market
            fresh._books, fresh._book_missing = was._books, was._book_missing
            fresh._book_loaded_for, fresh._scanned = was._book_loaded_for, was._scanned
            fresh.listings_at, fresh.watch_at = was.listings_at, was.watch_at
            self.graph = graph.again_with(market=fresh)
        # The plans again only when a price they spend moved, at most once an hour
        # behind the screen (block 26, section 4).
        self.plans_prices_moved()
        # ...and the flips, fast list then slow walk, behind the screen (block 23, 2):
        # once per sweep pair, started by the prices sweep (block 26, section 4).
        self.flips_are_stale()
        with self._jobs_lock:
            self._jobs.clear()                       # every Get more answer was priced from the old sweep

    def _reload_books(self) -> None:
        """A newer order-book sweep: the books already read are dropped, the new
        snapshot is indexed, and the prices in hand are kept as they are."""
        from dataclasses import replace

        with self.lock:
            graph = self.graph
            if graph is None:
                return
            was = graph.market
        fresh = replace(was, _books={}, _book_missing=set(), _book_loaded_for=set(),
                        _scanned={}, listings_at=None, watch_at=None)
        with self.lock:
            if self.graph is not None:
                self.graph = self.graph.again_with(market=fresh)
        # A new book sweep is the other half of the pair the flips rest on (block 23,
        # 2) - folded into the walk the prices sweep of its mark starts, never a walk
        # of its own: one walk per pair, twelve an hour, where every sweep of either
        # kind started one - 24 pairs an hour (block 26, section 4).

    def _reload_exchange(self) -> None:
        """A newer reading of the gem exchange: the gem store's box, and nothing else.

        Its own part, because the recorder writes it seconds after the prices
        sweep and not always in the same order: on the scratch viewer at 05:17:40
        the exchange landed first and re-read the whole 27,987-row prices file,
        and the prices snapshot at 05:18:14 re-read it again - two reloads, every
        costed answer thrown away twice, for a 496-byte ladder.  Nothing costed
        rests on it: a plan never pays in gems (currencies_a_plan_pays_in leaves
        coin and gems out), so the value is set where it stands.
        """
        from .graph.loaders import _load_exchange

        found = _load_exchange(Path(self.settings.storage.directory) / "market" / "exchange")
        with self.lock:
            graph = self.graph
            if graph is not None:
                graph.market.exchange = found
        # ...and the gem's rate with it, in the rates file every reader shares (block 31,
        # section 5): it stood at 11 September's exchange for two weeks.
        if graph is not None:
            self._follow_the_exchange(graph)

    def _follow_the_exchange(self, graph: Graph) -> None:
        """The gem rate worked out again when the recorded exchange moved, and said once."""
        from .graph.factory import follow_the_exchange

        try:
            moved = follow_the_exchange(self.settings, graph)
        except Exception as exc:  # noqa: BLE001 - an old gem rate with its age beats none
            self.log.warning("the gem rate could not follow the exchange: %s", exc)
            return
        if moved is not None and moved.rungs:
            rung = moved.rungs[min(1, len(moved.rungs) - 1)]
            # The recording's time on this PC's clock, as the log's own times are (block 34, section 11g; the
            # check of 687be43, Finding 16: "recorded 2026-09-28 19:23" for 15:23 here).
            self.log.info("the gem rate follows the recorded exchange: %s a gem for %s gems (recorded %s)",
                          format_gold(rung.value // max(1, rung.amount)), f"{rung.amount:,}",
                          _since(moved.priced_from))
        if moved is not None:
            # ...and today's Gem rows on the Drops tab with it, within the second rather
            # than at the next refresh (block 33, section 3b); nothing kept yet: nothing to do.
            self.reprice_today_if_the_values_moved()

    def _reload_account(self) -> None:
        """A newer read of what he holds: every costed answer counted it."""
        self._take_the_account()
        # ...and every verdict of today's that waits on what he holds - those alone, never
        # the whole day again (block 23, section 1; block 29, section 3).
        self.judge_the_waiting("a new read of what he holds")

    def _take_the_account(self) -> None:
        """The newest reads of what he holds and of his account - this PC's own or the archive's, whichever is later
        (block 53, section 3), with the units on their way to the bank or storage (block 55, section 1) - into the
        graph, and the plans worked out again on them."""
        account = AccountState.for_this_pc(self.settings)
        with self.lock:
            graph = self.graph
            if graph is None:
                return
            self.graph = graph.again_with(account=account)
        self.plans_are_stale()

    def on_its_way_ended(self, now: _dt.datetime | None = None) -> bool:
        """Whether a unit the account counts on its way to the bank or storage has passed its twenty minutes (block
        55, section 1): the account is loaded again then, not only when a read lands."""
        ends = getattr(getattr(self.graph, "account", None), "on_its_way_ends", None)
        return ends is not None and (now or _dt.datetime.now(tz=_dt.timezone.utc)) >= ends

    def refresh_if_changed(self) -> bool:
        if self.viewer and not self.reads_copy:
            from .viewer import mirror_answers

            if not mirror_answers(self.settings):
                return False                         # keep what was loaded; the screens say why
        fresh = self.marks()
        if self._marks is None:
            self.load()
            return True
        moved = self.parts_that_moved(fresh)
        if not moved and self.on_its_way_ended():
            # Units on their way to the bank or storage whose twenty minutes are over with no read listing them
            # (block 55, section 1): the account again, so the plans stop counting them.
            self.reload_part("account", ["units on their way to the bank or storage stopped counting"])
            return True
        if not moved:
            return self.take_what_landed_since()
        if "reference" in moved:
            # Everything rests on the item data, so this one part is the whole world.
            self.load()
            self.log.info("reloaded reference in %.1f s", self.load_seconds)
            return True
        for part in moved:
            self.reload_part(part, self.marks_that_moved(part, fresh))
            # This part's marks, the moment it has been read, rather than all of
            # them at the end: a plan asked for in between was built on a mark
            # that was about to change and thrown away for nothing - the same
            # fault as the projects file re-stamping itself (§1, and plans()).
            with self.lock:
                if self._marks is not None:
                    for kind, value in fresh.items():
                        if PART_OF_MARK.get(kind) == part:
                            self._marks[kind] = value
        with self.lock:
            self._marks = dict(fresh)
            self.loaded_at = _dt.datetime.now(tz=_dt.timezone.utc)
        return True

    def read_on_the_recording_pc(self, what: str) -> str:
        """"this PC has no API key; prices are read on DEDICATED-PC and published at 10:02"."""
        from .viewer import published_at, source_machine

        last = published_at(self.settings)
        return (f"this PC has no API key; {what} {'are' if what.endswith('s') else 'is'} read on "
                f"{source_machine(self.settings)}" + (f" and published at {last}" if last else ""))

    def remember_payload(self, key: str, payload: Any) -> None:
        with self.lock:
            if "_payloads" not in self.__dict__:
                self._payloads = {}
            self._payloads[key] = payload

    def remembered_payload(self, key: str) -> Any:
        with self.lock:
            return self.__dict__.get("_payloads", {}).get(key)

    def check_the_game_build(self) -> bool:
        """Ask once, at open, whether the game has updated since this data was pulled.

        On the recording PC the refresh job has already noticed and is dealing
        with it; on a PC where the app is only opened, nobody had.  So the
        window asks - one request - writes the change down so the screen can say
        it, and refreshes in the background itself only when there is no job
        here to do it.  Two of them refreshing the same folder would be two
        processes writing one file.
        """
        from .pipeline import ReferenceStore
        from .refresh import RefreshJob, looks_alive
        from .sources import all_sources
        from .verify import verifier

        if self.viewer:
            # A build change is DEDICATED-PC's to handle: the band says what its
            # refresh job published.  A viewer never catches up on its own.
            return False
        try:
            client = self.client()
            if not client.has_key:
                return False
            build = client.game_build()
        except Exception as exc:  # noqa: BLE001 - an unreachable API is not a broken window
            self.log.info("could not ask the game build at open: %s", exc)
            return False
        store = ReferenceStore(self.settings, all_sources(self.settings, self.client, None),
                               logger=self.log,
                               verify=verifier(self.settings) if self.settings.reference.check_contracts else None)
        changed = store.note_game_build(build)
        behind = store.behind_the_update()
        if changed:
            self.log.warning("the game updated: build %s, %d dataset(s) from before it",
                             build, len(behind))
        if not behind:
            return changed
        if looks_alive(self.settings):
            self.log.info("%d dataset(s) are from before the update; the refresh job is on it",
                          len(behind))
            return changed
        self.log.info("%d dataset(s) are from before the update and no refresh job is running "
                      "here; catching up in the background", len(behind))
        job = RefreshJob(self.settings, logger=self.log)
        threading.Thread(target=lambda: job.check(), name="compass-catch-up", daemon=True).start()
        return changed

    #: The state folders only a window writes: its projects, its own list, its
    #: recipes and remembered figures.  The recorder's and the puller's folders
    #: are theirs to tidy.
    OWN_FOLDERS = ("projects", "command-center", "alerts", "recipes", "window", "graph", "ledger")

    def remove_leftovers(self) -> list[str]:
        """Temporary files from a save that never finished, in the window's own folders.

        Anything younger than a minute stays - another window may be saving - and a
        temporary copy that is the only whole one of a cut file stays for the
        reader to take.
        """
        from .leftovers import remove_leftovers

        try:
            return remove_leftovers([state_path(self.settings, name) for name in self.OWN_FOLDERS],
                                    log=self.log)
        except Exception as exc:  # noqa: BLE001 - tidying up is never why a window does not open
            self.log.warning("could not look for leftovers: %s", exc)
            return []

    def start_copy_keeper(self) -> None:
        """On a viewer with a local copy: keep the copy from the mirror in the background.
        The health window starts one too, so the copy stays current with either open."""
        if not self.reads_copy or self.copy_keeper is not None:
            return
        from .local_copy import CopyKeeper

        try:
            self.copy_keeper = CopyKeeper(self.settings, log=self.log)
        except Exception as exc:  # noqa: BLE001 - the window opens on what the copy has
            self.log.warning("could not keep the local copy: %s", exc)
            return
        self.copy_keeper.opened_at = self.opened_at
        self.copy_keeper.start()

    def history_reading(self) -> tuple[Path, tuple[str, ...], Any]:
        """The price history store this window reads (block 41, sections 4 and 5): (folder, kinds, opener) - on
        DEDICATED-PC his state/market/history, every kind; on a PC that only views, the mirror's daily part, one
        item's file read from the NAS when asked (compass.viewer.history_for_reading)."""
        from .viewer import history_for_reading

        return history_for_reading(self.settings)

    def copy_words(self) -> str:
        """The band on a viewer with a local copy: filling, the NAS not answering, or refreshing at open."""
        if not self.reads_copy:
            return ""
        from .local_copy import band_words

        return band_words(self.settings, opened_at=self.opened_at)

    def copy_is_catching_up(self) -> str:
        """What the copy is fetching right now, or "" when it is not fetching."""
        if not self.reads_copy:
            return ""
        try:
            from .local_copy import catching_up_words, read_record

            return catching_up_words(read_record(self.settings))
        except Exception:  # noqa: BLE001 - a word on a screen is never a crash
            return ""

    def wait_for_the_copy(self) -> bool:
        """Until what the window loads from has landed in the copy; the stage says how far.
        False when the window closed first."""
        from .local_copy import copy_ready, read_record

        while not copy_ready(read_record(self.settings)):
            self.stage = self.copy_words() or "copying from the NAS"
            if self._stop.wait(1.0):
                return False
        return True

    def start_background(self) -> None:
        # Every load of the running window is followed by the warm-up (block 22, 2).
        self.warms_up = True
        # What the in-game overlay draws, kept once a second from the start (overlay 1, section 1).
        self.overlay_feed().start()

        def run() -> None:
            self.remove_leftovers()
            try:
                self.start_sending()
            except Exception as exc:  # noqa: BLE001 - a position is never why a window does not open
                self.log.warning("could not start sending the position: %s", exc)
            if self.viewer or self.reads_copy:
                # The window on the PC he plays on listens to DRF itself while it
                # is open (block 17, section 4b); on DEDICATED-PC the recorder does.
                try:
                    self.start_listening_to_drf()
                except Exception as exc:  # noqa: BLE001 - never why a window does not open
                    self.log.warning("could not start listening to DRF: %s", exc)
            else:
                # ...and the window on DEDICATED-PC shows and sounds from what the
                # recorder there hears, the moment it is written (section 6).
                try:
                    self.follow_the_record()
                except Exception as exc:  # noqa: BLE001 - never why a window does not open
                    self.log.warning("could not follow the drop record: %s", exc)
            if self.viewer:
                from . import records

                try:
                    records.catch_up_from_the_journal(self.settings, log=self.log)
                except Exception as exc:  # noqa: BLE001 - the window opens on what it has
                    self.log.warning("could not catch up this PC's own changes: %s", exc)
            if self.reads_copy:
                # The owner's files are taken by the copy's refresher, with the rest.
                self.start_copy_keeper()
                # ...and with a key, this window reads the account itself while the
                # game runs here (block 18, section 5 (c)).
                try:
                    self.start_own_reads()
                except Exception as exc:  # noqa: BLE001 - never why a window does not open
                    self.log.warning("could not start this PC's own reads: %s", exc)
                try:
                    self.start_listening()
                except Exception as exc:  # noqa: BLE001 - a position is never why a window does not open
                    self.log.warning("could not listen for the position: %s", exc)
                if not self.wait_for_the_copy():
                    return
            elif self.viewer:
                from .viewer import keep_our_own_records, merge_from_the_master, seed_from_the_mirror

                try:
                    keep_our_own_records(self.settings, log=self.log)
                    seed_from_the_mirror(self.settings, log=self.log)
                    merge_from_the_master(self.settings, log=self.log)
                except Exception as exc:  # noqa: BLE001 - the window opens on what it has
                    self.log.warning("could not take the owner's files from the mirror: %s", exc)
                try:
                    self.start_listening()
                except Exception as exc:  # noqa: BLE001 - a position is never why a window does not open
                    self.log.warning("could not listen for the position: %s", exc)
            try:
                self.load()
            except Exception as exc:  # noqa: BLE001 - the window must still open and say what failed
                # A load that failed while the copy was still fetching files is
                # the race, not a fault of the data: the window says what it is
                # doing and loads again on the next pass, which is what it did
                # anyway thirty seconds later on 20 September - after showing
                # him "could not load the data" (block 11, section 13).
                catching = self.copy_is_catching_up()
                if catching:
                    self.stage = catching
                    self.log.info("window data will load again once the copy has caught up: %s", exc)
                else:
                    self.error = f"could not load the data: {exc}"
                    self.stage = "failed"
                    self.log.warning("window data failed to load: %s", exc)
            try:
                self.check_the_game_build()
            except Exception as exc:  # noqa: BLE001 - the window opens whatever the API says
                # Loud enough to be seen next time.  It failed on every open for
                # two days - a name that was never imported - and the only trace
                # was one warning in a log nobody reads, so the window never
                # once noticed a game update it was written to notice.
                self.log.warning("the game-build check at open failed: %s", exc, exc_info=True)
                with self.lock:
                    self.build_check_failed = BUILD_CHECK_FAILED.format(why=exc)
            self.beat()
            while not self._stop.wait(REFRESH_SECONDS):
                try:
                    self.refresh_if_changed()
                except Exception as exc:  # noqa: BLE001
                    self.log.warning("window data refresh failed: %s", exc)
                try:
                    self.check_today()
                except Exception as exc:  # noqa: BLE001 - the kept rows stay as they are
                    self.log.warning("today's drops could not be checked: %s", exc)
                self.beat()
        self._thread = threading.Thread(target=run, name="compass-window-data", daemon=True)
        self._thread.start()

    def start_sending(self) -> None:
        """The window on the PC he plays on sends the game's position once a
        second while the game runs (block 16, section 5).  Where the game does
        not run there is no block, and nothing is sent."""
        from .maps import mumble
        from .maps.sender import Sender

        window = self.settings.window
        reader = mumble.Reader()
        # The game block's tick as this window starts (block 17, section 3c): a
        # block still holding it is the last session's, and opens nothing.
        try:
            block = reader.block()
            self._started_tick = int(block.ui_tick) if block is not None else None
        except Exception:  # noqa: BLE001 - no block to read is no tick to remember
            self._started_tick = None
        self._sender = Sender(reader=reader, send_to=window.position_send_to,
                              port=window.position_port, logger=self.log,
                              on_packet=self._own_position, on_quiet=self._game_quiet, on_read=self._own_reading)
        self._sender.start()

    def _own_record(self) -> Any:
        """This PC's own track and game-session records (block 16, section 6)."""
        found = getattr(self, "_own", None)
        if found is None:
            from .maps.own import OwnRecord
            from .processes import machine_name

            found = self._own = OwnRecord(self.settings, machine_name(), log=self.log,
                                          started_tick=getattr(self, "_started_tick", None),
                                          on_closed=self._game_closed)
        return found

    def _game_closed(self, row: Mapping[str, Any]) -> None:
        """The game gone by the window's own rule (block DR1, section 6): the day's new creatures
        onto ArcDPS's list, on a thread of its own - never the sender's."""
        from .karma.arcdps import when_the_game_closed

        def run() -> None:
            try:
                when_the_game_closed(self.settings, log=self.log)
            except Exception as exc:  # noqa: BLE001 - the list is never why the window stops
                self.log.warning("the ArcDPS list could not be looked at: %s", exc)

        threading.Thread(target=run, name="compass-arcdps-list", daemon=True).start()

    def _own_reading(self, packet: Mapping[str, Any]) -> None:
        """The newest reading of the game, the moment it is read: the position a drop
        heard now is placed by (block 17, section 5; block 26, section 5)."""
        self._last_own = (dict(packet), utc_now())

    def _own_position(self, packet: Mapping[str, Any], block: Any) -> None:
        """Each packet the window sends is also a row of this PC's own track, written
        on the sender's own writing thread (block 26, section 5)."""
        self._own_record().packet(packet, block)

    def _game_quiet(self, now: _dt.datetime) -> None:
        """A second in which the game's block did not tick here: after thirty of
        them, or the game's process gone, the session is closed."""
        self._own_record().quiet(now)

    def stop(self) -> None:
        self._stop.set()
        if self.__dict__.get("_overlay_feed") is not None:
            self._overlay_feed.stop()
        if getattr(self, "_sender", None) is not None:
            self._sender.stop()
        if self._listener is not None:
            self._listener.stop()
        if getattr(self, "drf", None) is not None:
            self.drf.stop()
        if getattr(self, "own_reads", None) is not None:
            self.own_reads.stop()
        if getattr(self, "drop_builder", None) is not None:
            self.drop_builder.stop()                # a line held for its map goes to the writer map-less
        if getattr(self, "drop_writer", None) is not None:
            self.drop_writer.stop()                 # every line heard, written before it goes
        if self.copy_keeper is not None:
            self.copy_keeper.stop()
        if self.__dict__.get("_log_file") is not None:
            self._log_file.close()

    def start_listening_to_drf(self) -> None:
        """This window's own ears on DRF (block 17, section 4b): its own connection
        on his token, beside the recorder's on DEDICATED-PC, for as long as the
        window is open.  Its raw file is state/drf/raw/<MACHINE>/ on this PC, and
        the copy keeper appends it to the NAS."""
        from . import drf, droprecord
        from .processes import machine_name

        if getattr(self, "drf", None) is not None:
            return
        self.drop_builder = droprecord.Builder(machine=machine_name(), where=self._drop_where,
                                               map_name=droprecord.map_namer(self.settings.reference.directory))
        self.drop_writer = droprecord.Writer(self.settings, log=self.log, machine=machine_name())
        self.drf = drf.Listener(state_dir=self.settings.storage.state_directory, machine=machine_name(),
                                token=drf.token_reader(self.settings), on_frame=self._heard_from_drf,
                                log=self.log)
        self.drf.start()

    def _heard_from_drf(self, payload: bytes, hearing: Any) -> None:
        """A frame this window heard, after its raw line is written: a data message
        becomes a line of the drop record (block 17, section 5), built in memory
        here and written by the writer's own thread, which journals it for
        DEDICATED-PC."""
        from . import drf

        message = drf.parse(payload)
        if message is None or message.kind != drf.KIND_DATA:
            return
        line = self.drop_builder.build(message, hearing)
        if line is None:
            return
        # On the queue the judging thread takes, in the order heard, and to the record's
        # writer: the hearing never waits for the judging (block 29, section 1).  A drop
        # that fell in the reader's hole is judged and sounded at once like any other; its
        # line is written once the reading after it lands, with its map, or map-less after
        # a minute (block 26, section 5).
        self.judge_later(line)
        self.end_of_the_pass()                       # a drop heard a moment before midnight: said at once
        hearing_thread = threading.get_ident()

        def whole(one: dict[str, Any]) -> None:
            # Handed back now (a line already placed) or later, by the holder's thread,
            # once its map is found: then its rows take the map, in the judging's order.
            self.drop_writer.put(one)
            if threading.get_ident() != hearing_thread and one.get("map_id") is not None:
                self.judge_later(one, map_found=True)

        self.drop_builder.when_whole(line, whole)
        reads = getattr(self, "own_reads", None)
        if reads is not None:
            reads.heard_a_drop()

    # -- the judging, in order, on a thread of its own (block 29, section 1) -------

    #: The oldest drop heard may wait this long before the window's log says drops are
    #: waiting to be judged, and it says so again this often while they wait.
    JUDGING_SAID_AFTER = 5.0
    JUDGING_SAID_EVERY = 30.0

    def judging_lock(self) -> Any:
        """Held by whatever changes today's kept rows - a drop judged, a read that judges
        the waiting ones again, the day built whole - so they change one at a time."""
        found = self.__dict__.get("_judging_lock")
        if found is None:
            found = self.__dict__.setdefault("_judging_lock", threading.RLock())
        return found

    def judge_later(self, line: Mapping[str, Any], *, map_found: bool = False, again: bool = False,
                    pass_ends: bool = False) -> None:
        """A drop heard - this PC's own hearing, or a line of the record followed - put
        on the in-order queue the judging thread takes: whoever heard it goes straight
        back to hearing.  ``map_found``: a line judged already whose map was placed
        after it was heard - its rows take the map, in the same order.  ``pass_ends``:
        no line - the lines a pass took are all on the queue before it, and the late ones
        among them are said once a day when the judging reaches it (block 34, 11d)."""
        with self._counting():
            waiting = self.__dict__.get("_judging_queue")
            if waiting is None:
                waiting = self._judging_queue = _queue.Queue()
                self._judging_waiting = [0, 0]
                threading.Thread(target=self._judge_in_order, name="compass-judge-drops", daemon=True).start()
            drops = 0 if map_found or again or pass_ends else len(line.get("items") or ()) + len(line.get("currencies") or ())
            self._judging_waiting[0] += 0 if map_found or again or pass_ends else 1
            self._judging_waiting[1] += drops
        kind = "pass" if pass_ends else "again" if again else "map" if map_found else "line"
        waiting.put((kind, line, time.monotonic(), drops))

    def end_of_the_pass(self) -> None:
        """Every line a pass took is on the judging's queue: the late ones among them are said once a day
        when the judging reaches this (block 34, section 11d)."""
        self.judge_later({}, pass_ends=True)

    #: How many rows a re-judge takes in one go before the drops heard meanwhile are judged.
    AGAIN_PART = 2000

    def judge_the_waiting(self, why: str, *, ledger: bool = False) -> None:
        """A read landed that can change a verdict of today's - a read of what he holds (the
        recorder's, or this PC's own), or of the ledger: the rows waiting for it are judged
        again on the judging thread, in parts between the drops heard meanwhile (block 29,
        section 3) - never the whole day.  ``ledger``: the ledger is looked at as well."""
        self.judge_later({"why": why, "ledger": ledger}, again=True)

    def _judge_waiting_part(self, job: dict[str, Any]) -> None:
        """One part of a re-judge: the first takes the new reads (their files read once and
        kept) and finds the rows waiting for them; each part judges AGAIN_PART of them; the
        rest go back on the queue behind the drops heard meanwhile."""
        from .blackbox import today as _today

        with self.judging_lock():
            with self._today_done:
                kept = self._today
            if kept is None or kept.day != _today():
                return
            if "rows" not in job:
                started = time.perf_counter()
                rows, how = self._take_the_new_reads(kept, job)
                job.update(rows=rows, done=0, started=started, how=how, moved=0, of=kept.rows)
            rows = job["rows"]
            part = rows[:self.AGAIN_PART]
            moved = kept.judge_again(part) if part else []
            job["rows"], job["done"] = rows[len(part):], job["done"] + len(part)
            job["moved"] += len(moved)
            fired = [kept.fired(entry) for entry in moved]
            if moved or part:
                with self._today_done:
                    self._today_seq += 1
        self._write_the_alerts_log(fired)
        if moved:
            with self._heard_cond:
                self._heard_seq += 1
                self._heard_cond.notify_all()
        if job["rows"]:
            self.judge_later(job, again=True)
            return
        self.log.info("today's drops waiting for it judged again: %s of %s (%s)%s in %.2f s",
                      f"{job['done']:,}", f"{job['of']:,}", job["why"],
                      f"; {job['how']}" if job.get("how") else "", time.perf_counter() - job["started"])

    def _take_the_new_reads(self, kept: Any, job: Mapping[str, Any]) -> tuple[list[Any], str]:
        """The new reads taken into the kept day, and the rows waiting for them: every
        drop still waiting for a read of what he holds and every thing since the read
        before the first new one (``KeptDay.waiting_for_reads``); with the ledger, the
        rows from the earliest moment a new fact of it reaches (``waiting_for_the_ledger``)."""
        from .drops import Holdings, TradingPost

        root, own = self.settings.storage.directory, self.own_reads_root()
        holdings = Holdings.over(root, [kept.day], None, own=own)
        rows = kept.waiting_for_reads(holdings)
        kept.inputs.holdings = holdings
        how = [f"{len(kept.waiting):,} waiting for a read"]
        kept.marks["own_reads"] = getattr(self, "_own_reads_seq", 0)
        if job.get("ledger") or self.trades_asked_at() != kept.marks.get("trades_asked"):
            asked = self.trades_asked_at()
            post = TradingPost.over(root, [kept.day], own=own, asked_at=asked, prices=self._market_prices())
            settled, also, since = kept.waiting_for_the_ledger(post)
            kept.marks["trades_asked"] = asked
            if settled or also:
                moved = kept.take_the_ledger(post, settled, also)
                how.append(f"the ledger settled {len(settled):,} again"
                           + (f" from {_clock(_utc(since))}" if since is not None else "")
                           + (f" and judged {len(also):,} near a listing" if also else "")
                           + f", {len(moved):,} moved")
                self._write_the_alerts_log([kept.fired(entry) for entry in moved])
            else:
                post.carry(kept.inputs.post)
                kept.inputs.post = post
        return rows, "; ".join(how)

    def _counting(self) -> Any:
        """The small lock of the judging queue's counts: the hearing takes it for a moment
        and never waits on anything the window's other locks guard."""
        found = self.__dict__.get("_judging_counts")
        if found is None:
            found = self.__dict__.setdefault("_judging_counts", threading.Lock())
        return found

    def judging_backlog(self) -> tuple[int, int]:
        """The drops heard and not judged yet: (messages, drops)."""
        with self._counting():
            said = self.__dict__.get("_judging_waiting") or [0, 0]
            return int(said[0]), int(said[1])

    def judging_behind(self) -> tuple[int, int]:
        """The backlog as the heartbeat says it (for the Compass Recorder's DRF card): only
        once the oldest line waiting has waited JUDGING_SAID_AFTER, as the log says it.  A
        batch put on the queue at once and judged within the moment - the other PC's lines
        a viewer reads every 30 s, just before its heartbeat - is no backlog; (0, 0)."""
        waiting = self.__dict__.get("_judging_queue")
        if waiting is None:
            return 0, 0
        with waiting.mutex:
            put = [waiting.queue[0][2]] if waiting.queue else []
        now_judging = self.__dict__.get("_judging_now")
        if now_judging is not None:
            put.append(now_judging)                  # the one being judged, however long it takes
        if not put or time.monotonic() - min(put) < self.JUDGING_SAID_AFTER:
            return 0, 0
        return self.judging_backlog()

    def _judge_in_order(self) -> None:
        """The judging thread: each line in the order heard, never two at once."""
        waiting = self._judging_queue
        while not self._stop.is_set():
            try:
                kind, line, put_at, drops = waiting.get(timeout=1.0)
            except _queue.Empty:
                continue
            self._judging_now = put_at
            try:
                if kind == "map":
                    self._today_map_found(line)
                elif kind == "pass":
                    self.say_the_late_days()
                elif kind == "again":
                    self._judge_waiting_part(line)
                elif not self._judged_already(line):
                    self._write_the_alerts_log(self.heard_at_once(line))
            except Exception as exc:  # noqa: BLE001 - one line never stops the following
                self.log.warning("a heard drop could not be judged: %s", exc, exc_info=True)
            finally:
                with self._counting():
                    self._judging_waiting[0] -= 1 if kind == "line" else 0
                    self._judging_waiting[1] -= drops
                self._judging_now = None
                waiting.task_done()
            self._say_the_backlog(waiting, put_at)

    def judging_done(self) -> bool:
        """Nothing heard is waiting to be judged, and nothing is being judged: every line and
        every re-judge put on the queue has been taken and finished."""
        waiting = self.__dict__.get("_judging_queue")
        return waiting is None or waiting.unfinished_tasks == 0

    def _judged_already(self, line: Mapping[str, Any]) -> bool:
        """A line of the record read twice (a file written again from its start) is judged once."""
        with self._heard_cond:
            return str(line.get("key")) in self._heard

    def _say_the_backlog(self, waiting: Any, put_at: float) -> None:
        """Drops heard and not judged yet are said in the window's log - never silent -
        once the oldest has waited JUDGING_SAID_AFTER, and again every JUDGING_SAID_EVERY."""
        from .health import heard_not_judged

        messages, drops = self.judging_backlog()
        now = time.monotonic()
        if not messages or now - put_at < self.JUDGING_SAID_AFTER:
            return
        if now - float(self.__dict__.get("_judging_said") or 0.0) < self.JUDGING_SAID_EVERY:
            return
        self._judging_said = now
        self.log.info("%s (%s)", heard_not_judged(drops), counted(messages, "message"))

    def _drop_line_whole(self, line: Mapping[str, Any]) -> None:
        """A heard line, whole: to the record's writer - and a line that waited in the
        reader's hole and found its map puts it on today's rows too (block 26, 5), in
        the judging's order (block 29, section 1)."""
        self.drop_writer.put(line)
        if line.get("map_id") is not None:
            self.judge_later(line, map_found=True)

    def _today_map_found(self, line: Mapping[str, Any]) -> None:
        """The map of a drop placed after it was heard: its rows in today's kept day
        take the map the record line now carries, in place (block 26, section 5) - the
        hearing folded again with its map (block 29, section 2)."""
        with self.judging_lock():
            kept = self._today
            if kept is None:
                return
            moved = kept.map_found(line)
            if not moved:
                return
            with self._today_done:
                self._today_seq += 1
        with self._heard_cond:
            self._heard_seq += 1
            self._heard_cond.notify_all()
    # -- heard at once (block 17, section 6) ------------------------------------

    #: How long the page's question "anything heard?" is held open for.
    HEARD_WAIT_SECONDS = 25.0

    def heard_at_once(self, line: Mapping[str, Any]) -> list[Any]:
        """One heard drop, judged the moment it lands (block 17, section 6): its
        rows named and priced, the verdict taken on them exactly as today's rules
        take it - a thing he held none of is a drop at once, one he already held
        waits for the recorder's next read - and the alerts decided, one sound per
        burst, a louder one interrupting.  The band and the Drops tab's live feed
        on this PC are told at once; nothing here waits on a file.

        Heard while today's first build runs in another thread - the window's first
        reads, or a new day's first judging - it waits for that build first, holding no
        lock, in its place on the queue (the lines heard after it stay behind it), and is
        judged the moment the build is over; the log says it waits and that it was judged
        (block 37, section 2).  A drop that landed in a window's first seconds used to be
        judged under the judging lock while it waited for that build, which needs the same
        lock to finish: the first reads, and every ask of the Drops tab after them, froze
        until the window was closed (the overlay-1 check's Finding 2)."""
        waited = self._wait_for_today_s_first_judging(line)
        with self.judging_lock():
            with self.lock:
                if not self.reference_in():
                    # Heard before the reference is in (block 25, section 1): the record has
                    # it already; it is judged, sounded and joins today the moment the load
                    # lands, never nameless and unpriced now.
                    self._heard_waiting.append(dict(line))
                    return []
                waiting, self._heard_waiting = self._heard_waiting, []
            # The ones heard before the load first, in the order heard (block 29, 1).
            self._judge_these(waiting)
            fired = self._judge_one(line)
        if waited is not None:
            during, name, seconds = waited
            self.log.info("a drop heard %s was judged: %s (it waited %.1f s)", during, name, seconds)
        return fired

    #: How the log names the moment a drop heard during today's first judging waited through
    #: (block 37, section 2): the window's warm-up on its first reads, or any other first
    #: judging of the day (a new day's, after midnight).
    DURING_THE_FIRST_READS = "during the first reads"
    DURING_TODAY_S_FIRST_JUDGING = "while today's drops are first judged"

    def _building_today_elsewhere(self, day: str) -> bool:
        """Today's kept day being built, and none kept for today yet - asked under ``_today_done``."""
        kept = self._today
        return bool(self._today_building) and (kept is None or kept.day != day)

    def _wait_for_today_s_first_judging(self, line: Mapping[str, Any]) -> tuple[str, str, float] | None:
        """A drop heard while today's first build runs in another thread: the log told it waits,
        and the build waited for - on the build's own condition, released while waiting, and no
        other lock held - until it is over (or the window stops).  What the log said and how long
        it waited, or None where nothing was building."""
        from .blackbox import today as _today

        if not self.reference_in():
            return None
        day = _today()
        with self._today_done:
            if not self._building_today_elsewhere(day):
                return None
        during = (self.DURING_THE_FIRST_READS if self.warming() == "the first reads"
                  else self.DURING_TODAY_S_FIRST_JUDGING)
        name = self._what_a_line_carries(line)
        self.log.info("a drop heard %s waits: %s", during, name)
        started = time.monotonic()
        with self._today_done:
            while self._building_today_elsewhere(day) and not self._stop.is_set():
                self._today_done.wait(0.5)
        return during, name, time.monotonic() - started

    def _what_a_line_carries(self, line: Mapping[str, Any]) -> str:
        """The things a drop line brought, by the game's names, for the log: what it gained, or
        what it lost where it gained nothing ("Glob of Ectoplasm", "Fine Rift Essence, Karma")."""
        reference = getattr(getattr(self, "graph", None), "reference", None)
        items = getattr(reference, "items", None) or {}
        currencies = getattr(reference, "currencies", None) or {}
        rows = [("item", entity, delta) for entity, delta in line.get("items") or ()]
        rows += [("currency", entity, delta) for entity, delta in line.get("currencies") or ()]
        shown = [one for one in rows if int(one[2]) > 0] or rows

        def named(kind: str, entity: Any) -> str:
            if kind == "item":
                item = items.get(int(entity))
                return item.name if item is not None and item.name else f"item {entity}"
            return str(currencies.get(int(entity)) or f"currency {entity}")

        return ", ".join(dict.fromkeys(named(kind, entity) for kind, entity, _ in shown)) or "nothing named"

    def _judge_one(self, line: Mapping[str, Any]) -> list[Any]:
        """``heard_at_once``'s judging of one line, the reference in and the judging lock
        held: a line of today's put in today's kept day (``KeptDay.land``) - judged by the
        day's own reads, ledger and rules, the same function the whole day is built by
        (block 29, section 2) - its alerts decided, the band and the page told.  What its
        rows' alerts are comes back; any earlier row whose alert this landing changed (a
        louder one of its burst) is written to the log here.

        A line whose own time falls on another day never enters today - not its kept day,
        not its count, not its alerts (block 33, section 4): the log says so and it goes
        to its own day, which reads the record as it grows and is judged whole again at
        its next look, its rows changed."""
        from gw2api.clock import local_day

        from .blackbox import today as _today

        day = _today()
        with self._heard_cond:
            if day != self._heard_day:
                self._heard_day, self._heard, self._heard_sounded = day, {}, []
                self._heard_whole = collections.deque()
            key = str(line.get("key"))
            self._heard[key] = json.dumps(line, default=str, separators=(",", ":"))
            self._heard_whole.append(key)
            while len(self._heard_whole) > self.HEARD_KEPT_WHOLE:
                self._heard[self._heard_whole.popleft()] = None
        # Registered above whatever its day, so a second copy of the line (a record read
        # again from its start) is skipped as any is; refused below before today is so much
        # as built for it.  CHINO-DESKTOP's journal merged hours or days after the play, a
        # drop heard a moment before midnight and judged after it: a past day's line, the
        # check of 28 September counted it in today (Finding 9).  Nothing here wakes the
        # page or the band - nothing landed in today.
        on = local_day(line.get("at"))
        if not on:
            self.log.warning("a drop line with no readable time was not judged: %s", key)
            return []
        if on != day:
            self._say_put_with_its_day(line)
            return []
        # Never a wait for a build of today in another thread, under the judging lock that
        # build lands its lines under (block 37, section 2): the line is registered above, so
        # that build takes it - as one heard since its start, or read with the day's heard
        # lines - and it is judged there, once.
        kept = self.kept_today(waits=False)
        if kept is None:
            with self._today_done:
                elsewhere = self._building_today_elsewhere(day)
            if elsewhere:
                self.log.info("a drop heard while today's drops are judged whole is judged with them: %s",
                              self._what_a_line_carries(line))
            return []
        if on != kept.day:
            # Midnight passed between the day taken above and the build: today's kept day
            # is the new day's, and the line is the old day's - said here, so the kept
            # day's own refusal (``KeptDay.land``) never stands alone in silence.
            self._say_put_with_its_day(line)
            return []
        self._rules_now(kept)
        graph = self.graph
        if kept.inputs.post is not None:
            kept.inputs.post.prices = self._market_prices()     # the prices this moment knows
        touched = kept.land(line, lambda drop: self._events_of(drop, graph))
        where = kept.line_at.get(str(line.get("key")))
        message = kept.pair_message.get((where[0], where[2])) if where is not None else None
        mine = [entry for entry in kept.by_message.get(message, ()) if entry.verdict is not None]
        fired = sorted((kept.fired(entry) for entry in mine), key=lambda one: (one.at, -(one.worth or 0)))
        others = [kept.fired(entry) for entry in touched if entry not in mine]
        with self._today_done:
            self._today_seq += 1
        with self._heard_cond:
            self._heard_sounded.extend(one for one in fired if one.sounded)
            self._heard_seq += 1
            self._heard_cond.notify_all()
        if others:
            self._write_the_alerts_log(others)
        return fired

    def _say_put_with_its_day(self, line: Mapping[str, Any]) -> None:
        """A drop line of another day (block 33, section 4), counted by its day in his words, and said
        once a day when the pass that brought it ends (``say_the_late_days``).  One line per drop line was
        the rule: a whole day of CHINO-DESKTOP merged late would have written 1,940, 1,801 and 6,948 of the
        same line (block 34, section 11d; the check of 3ac3cd2, Finding 4)."""
        from .yours import short_day

        at = _dt.datetime.fromisoformat(str(line.get("at")).replace("Z", "+00:00"))
        if at.tzinfo is None:
            at = at.replace(tzinfo=_dt.timezone.utc)
        with self._counting():
            late = self.__dict__.setdefault("_late_days", {})
            day = short_day(at)
            late[day] = late.get(day, 0) + 1

    def say_the_late_days(self) -> None:
        """The drop lines of other days since the last pass ended, one log line a day - "1,801 drop lines
        for 26 Sep arrived late: put with that day", "1 drop line for 25 Sep ..." (block 34, section 11d)."""
        from .words import counted

        with self._counting():
            late, self._late_days = dict(self.__dict__.get("_late_days") or {}), {}
        for day, count in late.items():
            self.log.info("%s for %s arrived late: put with that day", counted(count, "drop line"), day)

    def _write_the_alerts_log(self, fired: list[Any]) -> None:
        # Only what the log does not hold yet (block 20, section 3): a drop heard
        # here and judged again by the day's judge is one line.
        fired = self._judgements_to_write(fired)
        if not fired:
            return
        try:
            self._alerts_log().write(fired)
        except OSError as exc:
            self.log.warning("the alerts' log could not be written: %s", exc)

    def _alerts_log(self) -> Any:
        """The alerts' log, kept open (block 29, section 2)."""
        from .alerts import LogFile

        found = self.__dict__.get("_log_file")
        if found is None:
            with self.lock:
                found = self.__dict__.get("_log_file")
                if found is None:
                    found = self._log_file = LogFile(self.settings.storage.state_directory)
        return found

    def _judge_what_was_heard_waiting(self) -> None:
        """The drops heard before the reference was in, judged the moment the load
        lands, in the order they were heard (block 25, section 1): their verdicts, their
        sounds, the log and today's rows, as if heard now - before any line heard after
        them (block 29, section 1: whichever takes the judging lock first judges them)."""
        with self.judging_lock():
            with self.lock:
                if not self.reference_in():
                    return
                waiting, self._heard_waiting = self._heard_waiting, []
            self._judge_these(waiting)

    def _judge_these(self, lines: Sequence[Mapping[str, Any]]) -> None:
        for line in lines:
            try:
                self._write_the_alerts_log(self._judge_one(line))
            except Exception as exc:  # noqa: BLE001 - one line never stops the others
                self.log.warning("a heard drop could not be judged: %s", exc)

    #: How many of the newest lines heard keep their words in memory (block 29, section
    #: 2): a line older than these was written to the record's file long before - every
    #: line heard is written at once - and is read from there.  A festival hour is 40,000
    #: lines (80,000 on a PC that hears as well as reads: 5,000 are its busiest four
    #: minutes), a line's words 1.6 KB.
    HEARD_KEPT_WHOLE = 5_000

    def heard_today(self) -> list[dict[str, Any]]:
        """Every line heard on this PC (and the record's followed) since the day began,
        whatever day the line's own time falls on - a late line of a past day is among them
        (block 33, section 4), and each caller picks its day with ``droprecord.lines_on`` -
        as they were heard, oldest first: the newest HEARD_KEPT_WHOLE of them - the rest are
        in the record's file, which is read beside these wherever the day is built."""
        from .blackbox import today as _today

        with self._heard_cond:
            if self._heard_day != _today():
                return []
            said = [text for text in self._heard.values() if text is not None]
        return [json.loads(text) for text in said]

    def _heard_mark(self, day: str) -> int:
        """How many lines of the day had been heard: where a build began."""
        with self._heard_cond:
            return len(self._heard) if self._heard_day == day else 0

    def _heard_after(self, day: str, mark: int) -> list[dict[str, Any]]:
        """The day's lines heard since ``mark``, in the order heard."""
        import itertools

        with self._heard_cond:
            if self._heard_day != day:
                return []
            said = list(itertools.islice(self._heard.items(), mark, None))
        # A line whose words are no longer kept (more than HEARD_KEPT_WHOLE heard since the
        # mark) is read from the record's file.
        missing = {key for key, text in said if text is None}
        found = ({str(line.get("key")): line for line in self._record_lines(day=day)
                  if str(line.get("key")) in missing} if missing else {})
        return [json.loads(text) if text is not None else found[key]
                for key, text in said if text is not None or key in found]

    def heard_since(self, after: int, wait: float | None = None, judged: int | None = None) -> dict[str, Any]:
        """The page's question, held open until something is heard or the wait ends
        (block 17, section 6): the counter, and the band when something landed.

        ...or until today is judged again (block 28, section 6): ``judged`` is the
        newest judging of today the page has heard of, and the answer carries the
        window's own (``today_judged``, the number /api/drops/since carries).  On
        neither PC does the Drops tab's 2-second poll run (no Black Box live file), so
        a re-judge with no landing after it - a new read of what he holds, the ledger,
        a drop heard elsewhere - never reached the page.  A page that names no judging
        waits on hearing alone."""
        wait = self.HEARD_WAIT_SECONDS if wait is None else max(0.0, min(float(wait), 60.0))
        ends = time.monotonic() + wait
        with self._heard_cond:
            while (self._heard_seq <= after and (judged is None or self._today_builds <= judged)
                   and not self._stop.is_set()):
                left = ends - time.monotonic()
                if left <= 0:
                    break
                self._heard_cond.wait(left)
            seq, today_judged = self._heard_seq, self._today_builds
        landed = seq > after
        return {"seq": seq, "landed": landed, "band": self.band() if landed else None,
                "today_judged": today_judged}

    def follow_the_record(self) -> None:
        """The window on DEDICATED-PC shows and sounds from the recorder's own
        hearing (block 17, section 6): it follows the drop record the recorder
        writes on this PC, from where the file ends when the window opens, and
        puts each new line on the judging's queue the moment it is there - no NAS
        between them, and the following never waits for the judging (block 29,
        section 1).

        A record written anew under it - the map fill rewrote it 96 KB larger on 27
        September and its last 96 KB were read again as new (THE list item 168) - is
        noticed by what it is, not by its size, and none of its old lines is taken
        again: one rule, ``follow.follow``, with every other follower of a growing file
        (block 31, section 4)."""
        from .droprecord import record_path
        from .follow import Follower, replaced_words

        path = record_path(self.settings.storage.state_directory)

        def run() -> None:
            follower = Follower(path)
            while not self._stop.wait(0.25):
                try:
                    taken = follower.read()
                except OSError:
                    continue
                if taken.replaced:
                    self.log.info("%s", replaced_words("the drop record", taken))
                put = 0
                for raw in taken.lines:
                    try:
                        line = json.loads(raw)
                    except ValueError:
                        continue
                    if not isinstance(line, dict) or line.get("kind") != "drop":
                        continue
                    with self._heard_cond:
                        if str(line.get("key")) in self._heard:
                            continue
                    self.judge_later(line)
                    put += 1
                if put:
                    self.end_of_the_pass()

        threading.Thread(target=run, name="compass-follow-drops", daemon=True).start()

    def _drop_where(self, character: str, heard_at: _dt.datetime) -> Any:
        """This window's newest reading of the game - the packet it sent - as a reading
        of the character's own (``droprecord.place`` decides what it places: block 26,
        section 5); None where there is none of that character."""
        from .droprecord import Reading
        from .processes import machine_name

        kept = getattr(self, "_last_own", None)
        if kept is None:
            return None
        packet, at = kept
        if character and str(packet.get("character") or "").casefold() != character.casefold():
            return None
        return Reading(map_id=packet.get("map_id"), x=packet.get("x"), y=packet.get("y"), z=packet.get("z"),
                       at=at, machine=machine_name(), from_the_game=True)

    def drf_status(self) -> dict[str, Any] | None:
        listener = getattr(self, "drf", None)
        return listener.status() if listener is not None else None

    def beat(self) -> None:
        """The window's heartbeat under its own state, for a health window on the same
        PC: on a viewer, its own row says when this window last read the mirror."""
        from .health import WINDOW_BEAT
        from .processes import machine_name

        read = None
        if self.reads_copy:
            from .local_copy import read_record

            read = read_record(self.settings).get("refreshed_at")
        elif self.viewer:
            from .viewer import mirror_answers

            read = utc_now().isoformat() if mirror_answers(self.settings) else None
        try:
            path = state_path(self.settings, "window", WINDOW_BEAT)
            previous = {}
            try:
                previous = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                pass
            path.parent.mkdir(parents=True, exist_ok=True)
            from .version import read_at, running_commit

            said = {"written_at": utc_now().isoformat(), "machine": machine_name().upper(),
                    "loaded_at": _utc(self.loaded_at),
                    "read_mirror_at": read or previous.get("read_mirror_at"),
                    # The commit this window runs, read once at its start, and that start (block 51, section 3).
                    "commit": running_commit(), "started_at": read_at()}
            # This window's own DRF listener, where it has one (block 17, 4e).
            status = self.drf_status()
            if status is not None:
                said["drf"] = status
            # ...and the drops heard and not judged yet, for the Compass Recorder's DRF
            # card: a queue that grows is said, never silent (block 29, section 1).
            if self.__dict__.get("_judging_queue") is not None:
                messages, drops = self.judging_behind()
                said["judging"] = {"waiting_messages": messages, "waiting_drops": drops}
            # ...and its own reads of the account, where it makes them (block 18, 5 (c)) - on any PC that only
            # views (block 53, sections 2 and 4).
            if self.reads_copy or self.viewer:
                from .own_reads import read_last

                said["own_reads"] = read_last(self.own_reads_root()) or None
            write_json_atomically(path, said)
        except OSError:
            pass

    # -- reading ------------------------------------------------------------

    def snapshot(self) -> tuple[Graph, Ledger]:
        with self.lock:
            if self.graph is None or self.ledger is None:
                raise NotReady(self.stage)
            return self.graph, self.ledger


def _name_of(maps: Mapping[int, Any], position: Any) -> str:
    """The name of the map he is standing on, whatever map is being looked at."""
    if position is None:
        return ""
    found = maps.get(getattr(position, "map_id", None))
    return getattr(found, "name", "") or ""


def _probe_tiles_for(found: Any) -> list[tuple[int, int]]:
    """Which tiles of a map to ask about when probing the service's closest zoom:
    the middle of its rectangle, then its four corners.

    The corner alone was asked until block 7, section 5, and Mistlock Sanctuary's
    corner answers 404 at every zoom while its middle answers 200 at zoom 7 - so
    the window took the API's word for the zoom and drew the map as a grid of "no
    tile" squares.  The same rule as the check that decides whether a map has
    tiles at all, and the same helper.
    """
    from .sources.maps_without_tiles import CORNER_PROBES, tiles_of

    return tiles_of(found.continent_rect, 7)[:CORNER_PROBES]


def _continent_rows(settings: Any) -> list[dict[str, Any]]:
    """The continent records, for the zoom the API claims."""
    import json as _json

    from .maps.places import DATASET, FILENAME

    path = Path(settings.reference.directory) / DATASET / FILENAME
    if not path.is_file():
        return []
    out = []
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            try:
                row = _json.loads(line)
            except ValueError:
                continue
            if row.get("compass_kind") == "continent":
                out.append(row)
    return out


class NotReady(RuntimeError):
    pass


def whole_day(one: Mapping[str, Any]) -> dict[str, Any] | None:
    """A day the page does not have yet, as the whole tab's build made it (block 27,
    section 1): its heading and counts - the server's words - for the page to put the
    day at its place with the rows under it.  None when nothing of the day is on the
    view (every row filtered out), which changes nothing on the page."""
    if not one or not one.get("rows"):
        return None
    return {key: one.get(key) for key in ("day", "words", "heading", "shown", "read", "recorded", "drops", "read_at")}


class CalledOff(RuntimeError):
    """The page called the question off (it asked a newer one): nothing more is read
    for it, and nobody is answered (block 26, section 2)."""


# ------------------------------------------------------------------ views --

def freshness(graph: Graph, now: _dt.datetime) -> dict[str, Any]:
    ages = graph.freshness(now)
    return {k: (round(v, 1) if isinstance(v, (int, float)) else v) for k, v in ages.items() if k != "versions"}


#: How well a thing matches what he typed.  "rift" is the whole of the word
#: the rift maps answer to and only the tail of "Snowden Drifts", so the maps
#: come first; the alternative is that the closest thing he could have meant is
#: the last thing on the list.
AT_THE_START, AT_A_WORD, INSIDE, NO_MATCH = 0, 1, 2, 9
#: The pin search's last row when it held some matches back (block 44, section 1(d); his 277): never a cut
#: without a word.
SEARCH_MORE = "and {more} more - type more of the name"
#: How many matches the pin search sends at most (block 44, section 1(d)): every rift map and every path of a
#: dungeon fit; past it, SEARCH_MORE says how many more there are.
SEARCH_SHOWN = 40


def _how_well(text: str, wanted: str) -> int:
    """0 if it starts there, 1 if a word starts there, 2 if it is in there."""
    low = str(text or "").lower()
    if not wanted or wanted not in low:
        return NO_MATCH
    if low.startswith(wanted):
        return AT_THE_START
    for part in re.split(r"[^0-9a-z]+", low):
        if part.startswith(wanted):
            return AT_A_WORD
    return INSIDE


def _matched(wanted: str, *texts: str) -> int:
    """The best rank across everything this thing answers to."""
    return min((_how_well(t, wanted) for t in texts), default=NO_MATCH)


def _age_text(minutes: float | None) -> str:
    if minutes is None:
        return "not recorded"
    if minutes < 1.5:
        return "just now"
    if minutes < 90:
        from .words import minutes_ago  # the one rounding: down (block 35, 7c)
        return minutes_ago(minutes)
    if minutes < 48 * 60:
        return f"{minutes / 60:.1f} h ago"
    return f"{minutes / 1440:.1f} days ago"


def search(graph: Graph, text: str, limit: int | None = 30) -> list[dict[str, Any]]:
    """The items whose name carries the text, the whole name first; at most ``limit`` (the item screen's type-ahead
    shows 30), every one with None - the phone's several-match answer counts and lists every match (block 43, section
    1(d))."""
    wanted = text.strip().lower()
    if not wanted:
        return []
    matches = [it for it in graph.reference.items.values() if wanted in it.name.lower()]
    matches.sort(key=lambda it: (it.name.lower() != wanted, not it.name.lower().startswith(wanted), len(it.name), it.name, it.id))
    out = []
    for it in matches[:limit]:
        out.append({"id": it.id, "name": it.name, "rarity": it.rarity, "type": it.type, "icon": it.icon,
                    "held": graph.account.owned(it.id) if graph.account is not None else None,
                    "exact": it.name.lower() == wanted})
    return out


def wallet_search(graph: Graph, text: str, limit: int | None = 8) -> list[dict[str, Any]]:
    """Wallet currencies whose name carries the text, and how much of each he has.

    The recipe form's ingredient list offers these beside the items, because a
    recipe can cost karma (block 11, section 10).  Only the search says
    "currency": nothing else on the Item screen reads this list.  ``limit``
    None is every one (the phone's find, block 43, section 1(f)).
    """
    wanted = text.strip().lower()
    if not wanted:
        return []
    found = [(int(cid), str(name)) for cid, name in graph.reference.currencies.items()
             if wanted in str(name).lower()]
    found.sort(key=lambda pair: (pair[1].lower() != wanted, not pair[1].lower().startswith(wanted),
                                 len(pair[1]), pair[1]))
    held = graph.account.wallet if graph.account is not None else {}
    return [{"id": cid, "name": name, "held": int(held.get(cid, 0) or 0)} for cid, name in found[:limit]]


def _rows_of(path: Path) -> list[dict[str, Any]]:
    """One of the small ArenaNet lists, or nothing when it is not pulled yet."""
    if not path.is_file():
        return []
    try:
        from .sources.arenanet import read_rows

        return [r for r in read_rows(path) if isinstance(r, dict)]
    except Exception:  # noqa: BLE001 - a list that will not read is an empty list
        return []


#: The game's Daily Fractals category (the achievement categories' 88).
DAILY_FRACTALS = 88


def _daily_fractals(reference: Path, now: _dt.datetime | None = None) -> list[str]:
    """Today's fractals, from the game's own list: the Daily Fractals category's achievements on the UTC day it was
    read, its ``tomorrow`` on the next (``tasks.today_s_list``; read again after each daily reset since block 40,
    section 5) - the names are what a person recognises ("Daily Recommended Fractal-Scale 37").  The gw2.app feed was
    pulled an hour before the reset and named yesterday's for 23 hours of the day (the facts' F3.10)."""
    ids, _ = tasks.today_s_list(tasks.categories(reference).get(DAILY_FRACTALS),
                                now or _dt.datetime.now(tz=_dt.timezone.utc))
    names = tasks.achievements(reference)
    return sorted(dict.fromkeys(str((names.get(i) or ("", ()))[0]) for i in ids or () if (names.get(i) or ("",))[0]))


def _book_rows(book: Book | None) -> dict[str, Any]:
    if book is None:
        return {"buys": [], "sells": [], "buy_levels": 0, "sell_levels": 0, "observed_at": None, "lane": None,
                "buys_beyond": {"levels": 0, "quantity": 0, "words": ""},
                "sells_beyond": {"levels": 0, "quantity": 0, "words": ""}}
    return {
        "buys": [{"price": l.unit_price, "units": l.quantity, "running": l.cumulative} for l in cumulative(book.buys)],
        "sells": [{"price": l.unit_price, "units": l.quantity, "running": l.cumulative} for l in cumulative(book.sells)],
        # Every level of each side, the ones past the recorded top included
        # (block 18, section 2): the counts read as the whole book's did.
        "buy_levels": book.buy_levels, "sell_levels": book.sell_levels, "observed_at": book.observed_at,
        "lane": _which_lane(getattr(book, "snapshot", "")),
        # ...and what lies past the recorded top, with the sentence the table
        # ends on when anything does.
        "buys_beyond": {"levels": book.buys_beyond.levels, "quantity": book.buys_beyond.quantity,
                        "words": book.deeper("buys", 1)},
        "sells_beyond": {"levels": book.sells_beyond.levels, "quantity": book.sells_beyond.quantity,
                         "words": book.deeper("sells", 1)},
    }


#: What each depth read is called where the screen says where it came from.
LANES = {"listings-watch": "every 5 min (fast lane)", "listings": "hourly full sweep",
         BY_HAND: "you pressed check now"}


def _which_lane(snapshot: str) -> str:
    return LANES.get(str(snapshot or ""), LANES["listings"])


def walk(book: Book | None, quantity: int) -> dict[str, Any]:
    """The two answers for a quantity: sold into the buy orders now, or listed 1c under."""
    quantity = max(0, int(quantity))
    if book is None or quantity == 0:
        return {"quantity": quantity, "sell_now": None, "list_at": None}
    sold = sell_now(book, quantity)
    listing = competitive_sell(book)
    return {
        "quantity": quantity,
        # A sale that ran past the recorded top of the buy side (block 18,
        # section 2): the book line says so after where the depth came from.
        "deeper": book.deeper("buys", sold.walk.unfilled),
        "sell_now": {"net": sold.net, "filled": sold.walk.filled, "unfilled": sold.walk.unfilled,
                     "tiers": len(sold.walk.fills), "each_net": (sold.net / sold.walk.filled) if sold.walk.filled else None,
                     "worst_price": sold.walk.worst_price},
        # One listing is one sale, so it is netted as one sale; the each-figure
        # beside it is only the whole divided back, never a second sum.
        "list_at": ({"price": listing.price,
                     "net_each": net_of_a_sale(listing.price, quantity) // max(1, quantity),
                     "net": net_of_a_sale(listing.price, quantity),
                     "ahead": listing.ahead, "note": listing.note}
                    if listing else None),
    }


def _ahead(book: Book | None, transaction: Transaction) -> int | None:
    """How many units wait ahead of his order: every unit at his price or better.
    Where his price lies past the recorded top of the book (block 18, section 2),
    every unit past it is counted too - "up to" stays true."""
    if book is None or transaction.unit_price is None:
        return None
    if transaction.kind == "current_buy":
        past = bool(book.buys) and transaction.unit_price < book.buys[-1].unit_price
        return (sum(t.quantity for t in book.buys if t.unit_price >= transaction.unit_price)
                + (book.buys_beyond.quantity if past else 0))
    if transaction.kind == "current_sell":
        past = bool(book.sells) and transaction.unit_price > book.sells[-1].unit_price
        return (sum(t.quantity for t in book.sells if t.unit_price <= transaction.unit_price)
                + (book.sells_beyond.quantity if past else 0))
    return None


def _within(t: Transaction, since: _dt.datetime | None, until: _dt.datetime | None) -> bool:
    if t.at is None:
        return True
    if since is not None and t.at < since:
        return False
    if until is not None and t.at > until:
        return False
    return True


def trade_rows(ledger: Ledger, book: Book | None, item_id: int, basis: CostBasis) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for t in ledger.transactions(item_id):
        if t.source == "api":
            what = "Bought" if t.kind == "history_buy" else "Sold"
            each = t.unit_price
            # A recorded sale, netted on the whole sale like every other recorded
            # sale: the Drops tab prints the same figure for this same row.
            total = ((net_of_a_sale(each, t.quantity) if what == "Sold" else t.quantity * each)
                     if each is not None else None)
            rows.append({"when": _utc(t.at), "what": what, "units": t.quantity, "each": each, "total": total,
                         "status": "done", "source": "trading post", "kind": "api"})
        else:
            what = {"bought": "Bought", "sold": "Sold", "left": "Used", "arrived": "Arrived"}[t.manual_kind or "left"]
            each = t.unit_price
            total = t.quantity * each if each is not None else None
            rows.append({"when": _utc(t.at), "what": what, "units": t.quantity, "each": each, "total": total,
                         "status": (t.note + "; " if t.note else "") + "not seen by the API", "source": "recorded by hand",
                         "kind": "manual"})
    for t in ledger.open_buys.get(item_id, []) + ledger.open_sells.get(item_id, []):
        ahead = _ahead(book, t)
        rows.append({"when": _utc(t.at), "what": "Buy order" if t.kind == "current_buy" else "Sell listing", "units": t.quantity,
                     "each": t.unit_price, "total": t.quantity * (t.unit_price or 0),
                     "status": f"waiting, up to {ahead:,} ahead of you" if ahead is not None else "waiting",
                     "source": "trading post", "kind": "waiting"})
    unrecorded = basis.left_unattributed - sum(s.units for s in basis.sales if s.used)
    if unrecorded > 0:
        rows.append({"when": None, "what": "Used", "units": unrecorded, "each": None, "total": None,
                     "status": "left the account with no record (forge, vendor, player trade, or before recording began); not seen by the API",
                     "source": "worked out from your holdings", "kind": "manual"})
    rows.sort(key=lambda r: r["when"] or "", reverse=True)
    return rows


def trades_summary(transactions: list[Transaction], basis: CostBasis, *, since: _dt.datetime | None, until: _dt.datetime | None,
                   held: int, worth_now: int | None, waiting_listings: list[Transaction]) -> dict[str, Any]:
    buys = [t for t in transactions if t.is_buy and t.unit_price is not None and _within(t, since, until)]
    bought_units = sum(t.quantity for t in buys)
    bought_gold = sum(t.quantity * t.unit_price for t in buys)          # type: ignore[operator]
    sales = [s for s in basis.sales if not s.used and s.transaction.unit_price is not None and _within(s.transaction, since, until)]
    sold_units = sum(s.units for s in sales)
    # Netted on the whole sale, the one arithmetic every recorded sale uses:
    # here, on the Drops tab, and in the FIFO walk behind My trades.
    sold_net = sum(net_of_a_sale(s.transaction.unit_price, s.units)
                   if s.transaction.through_trading_post
                   else s.units * s.transaction.unit_price
                   for s in sales)                                          # type: ignore[arg-type]
    made = sum(s.gain for s in sales)
    made_units = sum(s.with_basis for s in sales)
    fees = sum(s.fee for s in sales)
    listing_fees = sum(listing_fee(t.unit_price or 0, t.quantity) for t in waiting_listings)
    cost_held = basis.basis
    return {
        "bought": {"units": bought_units, "gold": bought_gold, "count": len(buys),
                   "average": (bought_gold / bought_units) if bought_units else None},
        "sold": {"units": sold_units, "gold": sold_net, "count": len(sales), "average": (sold_net / sold_units) if sold_units else None},
        "made": {"gold": made if made_units else None, "units": made_units,
                 "note": "no sale with a recorded cost behind it" if not made_units else f"on {made_units:,} sold with a recorded cost"},
        "fees": {"gold": fees + listing_fees, "on_sales": fees, "on_waiting": listing_fees},
        "holding": {"units": held, "cost": cost_held if basis.priced else None, "priced_units": basis.priced,
                    "worth": worth_now, "up_or_down": (worth_now - cost_held) if (worth_now is not None and basis.priced) else None},
    }


def _waypoint(text: str | None) -> str | None:
    """The chat code in a place description, which the page offers to copy."""
    found = WAYPOINT.search(text or "")
    return found.group(0) if found else None


def _true_cost(step: Step) -> int | None:
    """Gold plus what the route uses up, less what comes back - the cost engine's own sum."""
    if step.total is None:
        return None
    return step.total + (step.opportunity or 0) - (step.recovered or 0)


def _route_source(step: Step) -> str:
    """The confidence and where it comes from, e.g. 'estimated, from 251,308 recorded salvages'.

    A road of his own says so instead: a recipe he told Compass must never be
    shown as the wiki's or the addon database's.
    """
    if step.told_by:
        return step.told_by
    found = SAMPLES.search(step.note or "")
    if found:
        return f"{step.confidence}, from {found.group(1)} recorded {found.group(2)}"
    return CONFIDENCE_SOURCE.get(step.confidence, step.confidence)


def look_of(graph: Graph, item_id: Any = None, name: str = "") -> dict[str, Any]:
    """What the one shared icon control needs: the game's own picture and the rarity.

    An item gives both.  A wallet currency gives its picture and no rarity,
    because a currency has none - the Drops tab has always drawn those with no
    border.  A thing the game gives no picture for gives nothing at all, and the
    screen draws no square rather than an empty one (block 11, section 11).
    """
    reference = getattr(graph, "reference", None)
    items = getattr(reference, "items", None) or {}
    item = items.get(int(item_id)) if item_id else None
    if item is not None:
        return {"icon": getattr(item, "icon", "") or "", "rarity": getattr(item, "rarity", "") or "",
                "currency": False}
    said = str(name or "").strip()
    if said:
        by_name = getattr(graph, "_currency_pictures", None)
        if by_name is None:
            pictures = getattr(reference, "currency_icons", None) or {}
            by_name = {str(called): pictures.get(int(cid), "")
                       for cid, called in (getattr(reference, "currencies", None) or {}).items()}
            try:
                graph._currency_pictures = by_name      # worked out once per world
            except AttributeError:
                pass
        if by_name.get(said):
            which = next((int(cid) for cid, called in (getattr(reference, "currencies", None) or {}).items()
                          if str(called) == said), 0)
            return {"icon": by_name[said], "rarity": "", "currency": True, "currency_id": which}
    return {"icon": "", "rarity": "", "currency": False}


def way_thing(node: Mapping[str, Any], graph: Graph | None = None) -> dict[str, Any]:
    """The first thing a road names that has a picture, for the icon on its line.

    His answer of 20 September, on the lines under a row: "they need to carry
    icons" (block 12, section 5a).  Opening something names the container; a
    road that makes the thing names the first thing it is made from; a vendor
    names what it is paid in; the trading post names the coin.  The legs below
    already carry their pictures (block 11), so the one wanted is picked out of
    them.  A road that names nothing with a picture gives nothing.
    """
    kind = node.get("kind")
    legs = [leg for leg in (node.get("children") or []) if leg.get("kind") != "recovered"]
    chosen: Mapping[str, Any] | None = None
    if kind == "tp_buy":
        look = look_of(graph, None, "Coin") if graph is not None else {}
        return ({"name": "Coin", "currency_id": look.get("currency_id"), "icon": look.get("icon", ""),
                 "rarity": "", "currency": True} if look.get("icon") else {})
    if kind == "vendor_buy":
        chosen = next((leg for leg in legs if leg.get("kind") == "currency"), legs[0] if legs else None)
    elif kind in ("open", "forge", "craft", "salvage", "combine", "use"):
        chosen = legs[0] if legs else None
    else:
        chosen = node
    if not chosen or not chosen.get("icon"):
        return {}
    return {"item_id": chosen.get("item_id"), "currency_id": chosen.get("currency_id"),
            "name": chosen.get("name"), "icon": chosen.get("icon"),
            "rarity": chosen.get("rarity") or "", "currency": bool(chosen.get("currency"))}


def _step_node(step: Step, graph: Graph | None = None) -> dict[str, Any]:
    """One leg of the route as the page draws it, its own legs beneath it."""
    node = step.to_dict()
    node["label"] = ROUTE_LABELS.get(step.kind, step.kind)
    node["waypoint"] = _waypoint(step.where)
    # Every leg names a thing, so every leg carries its picture (block 11,
    # section 11).
    if graph is not None:
        node.update(look_of(graph, step.item_id, step.name))
    node["children"] = [_step_node(child, graph) for child in step.children]
    return node


def _loses_against_its_inputs(step: Step, yields: int | None) -> bool:
    """Does this road destroy value - is what it eats of yours worth more than what
    it hands back?

    Both sides are valued the same way, as if sold, so the 15% fee cancels out and
    only a genuinely bad conversion shows.  Gold paid is not "its own inputs":
    buying on the trading post is never this, which is why it is excluded outright.
    A forge promotion that swallows materials worth more than what it makes is.
    """
    if step.kind == "tp_buy" or yields is None:
        return False
    consumed = step.opportunity or 0
    return consumed > 0 and (yields + (step.recovered or 0)) < consumed


def _recipe_words(step: Step) -> str:
    """What one run of this road takes, and how many runs - the plan's words.

    "Mystic Forge, 16 throws: each 50 Large Bone + 1 Ancient Bone + 5 Pile of
    Crystalline Dust + 5 Philosopher's Stone, gives 5 to 12 (about 8.5)".  The
    same sentence the plan row carries (block 11, sections 7 and 8), written
    from what the cost model carried out with the step.
    """
    each = tuple(getattr(step, "each_run", ()) or ())
    runs = int(getattr(step, "runs", 0) or 0)
    if not each or runs <= 0:
        return ""
    word = {"craft": ("craft", "crafts"), "forge": ("throw", "throws"),
            "combine": ("time", "times")}.get(step.kind, ("run", "runs"))
    what = ingredients_words(each)
    said = f"{runs:,} {word[0] if runs == 1 else word[1]}: each {what}" if runs > 1 else what
    gives = getattr(step, "gives", None)
    if gives:
        floor, ceiling, average = gives
        said += f", gives {floor:,} to {ceiling:,} (about {average:g})"
    return said


def _route_row(step: Step, *, yields: int | None, graph: Graph | None = None) -> dict[str, Any]:
    """One row of 'Other ways': what it is, where, what it truly costs, and the note
    that says how well it is known, why it is blocked, or that it destroys value."""
    cost = _true_cost(step)
    losing = _loses_against_its_inputs(step, yields)
    if step.blocked:
        note = step.blocked
    elif step.total is None:
        note = CONFIDENCE_SOURCE["unknown"]
    elif losing:
        note = (f"loses money against what it uses up: {format_gold(step.opportunity or 0)} of yours in, "
                f"{format_gold((yields or 0) + (step.recovered or 0))} out")
    else:
        note = _route_source(step)
    # Whose recipe it is comes first and is never lost: a way of his that is
    # blocked, or that loses money, is still his way and must say so.
    if step.told_by and step.told_by not in note:
        note = f"{step.told_by} · {note}" if note else step.told_by
    days = _days_of(step)
    node = _step_node(step, graph)
    return {"kind": step.kind, "label": ROUTE_LABELS.get(step.kind, step.kind), "name": step.name,
            "describe": step.note or "", "where": step.where, "waypoint": _waypoint(step.where),
            "gold": step.total, "true_cost": cost, "confidence": step.confidence,
            "blocked": step.blocked, "losing": bool(losing and not step.blocked), "note": note,
            # How many days the game rations it into, and whether he could
            # finish it today (block 11, section 8).
            "days": days, "today": days <= 1 and not step.blocked,
            "recipe": _recipe_words(step),
            # The picture on its line (block 12, section 5a).
            "thing": way_thing(node, graph),
            "quantity": step.quantity, "steps": [node]}


#: "daily limits make it at least 354 day(s)", "daily-limited: 12 craft(s), one
#: per day" - what the cost model says when a road is rationed.
_A_DAY_AT_A_TIME = re.compile(r"at least ([\d,]+) day|daily-limited: ([\d,]+)", re.I)


def _days_of(step: Step) -> int:
    """How many days a road takes because the game rations it, or 0."""
    found = _A_DAY_AT_A_TIME.search(f"{step.note or ''} {step.blocked or ''}")
    if found is None:
        return 0
    said = found.group(1) or found.group(2) or "0"
    try:
        return int(said.replace(",", ""))
    except ValueError:
        return 0


def _rank_route(row: dict[str, Any]) -> tuple[int, int]:
    known = row["true_cost"] is not None and row["confidence"] != "unknown"
    return (0 if known and not row["blocked"] else 1 if known else 2, row["true_cost"] if row["true_cost"] is not None else 1 << 62)


def currencies_paid_in(payload: dict[str, Any], graph: Graph) -> set[int]:
    """Which wallet currencies the roads in this answer actually pay in.

    A currency leg carries the currency's own name, so the reference list turns it
    back into an id.  Legs that are not a wallet currency at all - a salvage kit's
    charges, which are already priced in gold - match nothing and are skipped,
    which is the point: pricing is for what the road really spends.  Coin and gems
    are left out too: coin is gold, and the gem rate comes from the exchange, so
    neither is ever worked out from a value route.
    """
    by_name = {name.lower(): cid for cid, name in graph.reference.currencies.items()
               if cid not in (COIN_ID, GEM_ID)}
    found: set[int] = set()

    def walk(nodes: list[dict[str, Any]]) -> None:
        for node in nodes:
            if node.get("kind") == "currency":
                cid = by_name.get(str(node.get("name") or "").lower())
                if cid is not None:
                    found.add(cid)
            walk(node.get("children") or [])

    for route in [payload.get("cheapest") or {}, payload.get("fastest") or {}, *payload.get("others", [])]:
        walk(route.get("steps") or [])
    return found


def getmore_payload(graph: Graph, item: Item, quantity: int, *,
                    reference_dir: str | Path | None = None) -> dict[str, Any]:
    """The Get more tab: the cost engine's answer for obtaining ``quantity`` more.  ``reference_dir``: the
    window's own reference folder, handed in (block 40, section 1c).

    The units already held are deliberately not set against the need - the question
    the tab asks is how to get *more* - but everything else owned still counts,
    because a route that eats your materials really does use them up.
    """
    quantity = max(1, int(quantity))
    result = graph.cost(item, quantity, count_owned=False)
    value = graph.value(item, quantity)
    yields = value.total
    best = result.steps[0] if result.steps else None
    cheapest = {
        "kind": result.method, "label": ROUTE_LABELS.get(result.method, result.method),
        "gold": result.total, "true_cost": result.economic, "per_unit": result.per_unit,
        "opportunity": result.opportunity, "recovered": result.recovered,
        "confidence": result.confidence, "blocked": result.blocked, "pays_for_itself": result.pays_for_itself,
        "describe": (best.note if best else "") or "",
        "where": best.where if best else None, "waypoint": _waypoint(best.where if best else None),
        "source": _route_source(best) if best else "",
        "recipe": _recipe_words(best) if best else "",
        "craft_minutes": round(result.craft_time_ms / 60000, 1) if result.craft_time_ms else 0,
        "gated_days": result.gated_days, "gated_by": result.gated_by,
        "steps": [_step_node(step, graph) for step in result.steps],
    }
    if result.fastest is None:
        fastest: dict[str, Any] = {"same": True}
    else:
        fastest = {"same": False, "kind": result.fastest.step.kind,
                   "label": ROUTE_LABELS.get(result.fastest.step.kind, result.fastest.step.kind),
                   "time": result.fastest.describe_time, "extra": result.fastest.extra,
                   "describe": result.fastest.step.note or "",
                   "where": result.fastest.step.where, "waypoint": _waypoint(result.fastest.step.where),
                   "steps": [_step_node(result.fastest.step, graph)]}
    others = sorted((_route_row(step, yields=yields, graph=graph) for step in result.alternatives),
                    key=_rank_route)
    # The box is the cheapest way he can finish TODAY (his decision, 20
    # September).  A road the game rations - 354 Heavy Crafting Bags, one a day
    # - is not lost: it goes into the table below with its days, where it can
    # still say that it pays for itself.
    cheapest["days"] = int(result.gated_days or 0)
    cheapest["today"] = cheapest["days"] <= 1 and not result.blocked
    if not cheapest["today"]:
        doable = [row for row in others if row["today"] and row["true_cost"] is not None]
        if doable:
            was = dict(cheapest)
            swap = doable[0]
            others = [row for row in others if row is not swap]
            others.append({**was, "name": item.name,
                           "note": (was.get("blocked") or "")
                                   or f"the cheapest on record, but the game rations it into "
                                      f"{counted(was['days'], 'day')}",
                           "thing": way_thing((was.get("steps") or [{}])[0], graph),
                           "steps": was.get("steps") or []})
            others.sort(key=_rank_route)
            cheapest = {**swap, "steps": swap.get("steps") or [],
                        "gold": swap.get("gold"), "true_cost": swap.get("true_cost"),
                        "per_unit": None, "opportunity": None, "recovered": None,
                        "confidence": swap.get("confidence"), "blocked": swap.get("blocked"),
                        "pays_for_itself": False, "source": swap.get("note") or "",
                        "craft_minutes": 0, "gated_days": swap.get("days") or 0, "gated_by": "",
                        "instead_of": {"label": was.get("label"), "cost": was.get("true_cost"),
                                       "days": was["days"]}}
    # "2 ways on record." - every way this tab is showing him: the cheapest, the
    # fastest when it is a different road, and the others under it.  The line
    # beside it is the one that lets him add a way the data does not have.
    on_record = len(others) + (1 if result.method != "unknown" else 0) \
        + (0 if fastest.get("same") else 1)
    book = getattr(graph, "yours", None)
    mine = [{"output_item_id": r.output_item_id, "output": r.output, "output_count": r.output_count,
             "inputs": [i.to_dict() for i in r.inputs], "where": r.where, "source": r.source,
             "told_by": r.told_words, "said": r.ingredients_said}
            for r in (book.for_output(item.id) if book is not None else ())]
    disagreement = None
    found = (graph.disagreements.for_item(item.id)
             if getattr(graph, "disagreements", None) is not None else None)
    if found is not None and mine:
        disagreement = {**found.to_dict(), "words": found.words}
    if cheapest.get("true_cost") is None and cheapest.get("kind") == "unknown":
        # Only the one lookup may say Compass does not know (block 11, section
        # 1), and Get more had its own way of saying it.
        cheapest["known_ways"] = _ways_anyone_knows(graph, item, reference_dir)
    return {"quantity": quantity, "held": graph.account.owned(item.id) if graph.account is not None else None,
            "yields": yields, "cheapest": cheapest, "fastest": fastest, "others": others,
            "ways_on_record": on_record, "yours": mine, "disagreement": disagreement,
            "notes": list(result.notes)}


def _ways_anyone_knows(graph: Graph, item: Item, reference_dir: str | Path | None = None) -> list[str]:
    """Every way any source on his disk knows of getting this, in words.

    Get more printed "no known way" whenever the cost model had no gold figure,
    which is a different question: the lookup of block 11, section 1 asks every
    source and the box says what they answer.  In the folder the window's own settings name, handed in - never
    a settings file looked for on its own (block 40, section 1c).
    """
    try:
        from .everywhere import Everywhere
        from .projects.plan import _reference_folder

        look = Everywhere(reference_dir=reference_dir or _reference_folder(graph), graph=graph,
                          curated=getattr(graph, "curated", None),
                          recipes=getattr(graph, "yours", None),
                          account=getattr(graph, "account", None))
        return [way.words for way in look.ways(item_id=item.id, name=item.name)][:6]
    except Exception:                                    # noqa: BLE001 - a source that will not answer
        return []


def item_payload_quantity(graph: Graph, state: "AppState", item: Item) -> int:
    """Where the Get more quantity box starts: one when none is held, otherwise
    what is safe to sell (the holding less what projects and the owner hold back)."""
    account = graph.account
    held = account.owned(item.id) if account is not None else None
    if not held:
        return 1
    held_back = int((state.holdbacks().get(str(item.id)) or {}).get("units") or 0)
    return max(1, held - held_back)


def _since(stamp: str | None) -> str:
    parsed = parse_time(stamp)
    return parsed.astimezone().strftime("%Y-%m-%d %H:%M") if parsed else "an unknown time"


#: What the reserved line says when the plans behind it are being worked out
#: again, and what the safe-to-sell count says when none has ever been worked
#: out on this window (block 7, section 4).
BEING_WORKED_OUT = "being worked out"
NOT_PLANNED_YET = "your projects have not been planned yet"
NO_COUNT_YET = "your projects have not been planned yet, so there is no count yet"

#: The words beside the order book's quantity box, from the same place that fills it (block 42, section 1(f); the
#: block-41 check's Finding 11 = question 233: the box said "pre-filled with what you hold" and held what he can sell
#: after his plans' needs - Mystic Clover 90 where he holds 99).  What he can sell, of what he holds, and why less...
PREFILL_CAN_SELL = "pre-filled with what you can sell: {can:,} of your {held:,} ({why})"
#: ...the reasons, joined by "; " - his plans' needs, what he holds back, plans not read yet...
PREFILL_PLANS_NEED = "your plans need {units:,}"
PREFILL_HELD_BACK = "you hold back {units:,}"
PREFILL_PLANS_NOT_READ = "your plans are not read yet"
#: ...what he holds, when nothing claims any of it - "(your plans are not read yet)" after it while they are being
#: worked out in a window's first minute...
PREFILL_HOLD = "pre-filled with what you hold: {held:,}"
#: ...and none held, or no holdings read at all.
PREFILL_HOLD_NONE = "pre-filled with what you hold: none"
PREFILL_NOT_RECORDED = "pre-filled with nothing: your holdings are not recorded yet"
#: ...and an item the game does not let him list: never "what you can sell" (block 43, section 1(g); his 247 - Mystic
#: Clover said "what you can sell: 90 of your 99" under "it cannot be listed on the trading post").
PREFILL_NOT_LISTABLE = "cannot be listed on the trading post"


def quantity_prefill(held: int | None, committed: Mapping[str, Any], *, listable: bool = True) -> tuple[int, str]:
    """Where the order book's quantity box starts and the words beside it, from ONE place (block 42, section 1(f)):
    what he can sell - what he holds less what his plans need and what he holds back - once his plans are read; what
    he holds less what he holds back while they are not read yet.  ``committed``: position_payload's "committed".
    ``listable``: the item's tradable flag (graph.tradable) - an item the game does not let him list says so, the
    number in the box as it was (block 43, section 1(g))."""
    can, said = _prefill(held, committed)
    return (can, PREFILL_NOT_LISTABLE) if not listable else (can, said)


def _prefill(held: int | None, committed: Mapping[str, Any]) -> tuple[int, str]:
    if held is None:
        return 0, PREFILL_NOT_RECORDED
    if held <= 0:
        return 0, PREFILL_HOLD_NONE
    held_back = int(committed.get("held_back") or 0)
    safe = committed.get("safe_to_sell")
    reserved = 0 if safe is None else int(committed.get("reserved") or 0)
    can = max(0, held - held_back) if safe is None else int(safe)
    why = ([PREFILL_PLANS_NEED.format(units=reserved)] if reserved else []) \
        + ([PREFILL_HELD_BACK.format(units=held_back)] if held_back else []) \
        + ([PREFILL_PLANS_NOT_READ] if safe is None else [])
    if reserved or held_back:
        return can, PREFILL_CAN_SELL.format(can=can, held=held, why="; ".join(why))
    said = PREFILL_HOLD.format(held=held)
    return can, f"{said} ({PREFILL_PLANS_NOT_READ})" if safe is None else said


def position_payload(graph: Graph, ledger: Ledger, item: Item, basis: CostBasis, *, holdback: dict[str, Any] | None,
                     reservations: Any = None, reserved_older: bool = False,
                     material_ids: set[int], now: _dt.datetime) -> dict[str, Any]:
    """The My position tab: cost of what you hold, where they are, committed and free."""
    ok, _ = graph.tradable(item)
    account = graph.account
    held = account.owned(item.id) if account is not None else None
    holding = account.holdings.get(item.id) if account is not None else None
    by_location = dict(holding.by_location) if holding else {}
    cost = {
        "tracked": basis.tracked, "held": held, "priced": basis.priced,
        "unpriced": (max(0, held - basis.priced) if held is not None else None),
        "average": basis.average, "total_paid": basis.basis if basis.priced else None,
        "break_even": price_for_net(basis.average) if basis.average else None,
        "recorded_since": ledger.recorded_since[:10] if ledger.recorded_since else None,
    }
    places: list[dict[str, Any]] = []
    folded: dict[str, Any] | None = None
    if account is not None and account.loaded:
        def area_line(area: str, name: str, count: int | None) -> dict[str, Any]:
            if area in account.carried:
                # The newest read failed; the count is the last read's, and says
                # so - never nought for a failed read (block 14, section 2).
                return {"place": name, "count": count or 0, "note": account.as_of(area)}
            status = account.areas.get(area)
            if status is None or not status.observed:
                since = status.last_observed if status else None
                return {"place": name, "count": None, "note": f"not recorded since {_since(since)}" if since else "never recorded"}
            return {"place": name, "count": count or 0, "note": ""}
        if item.id in material_ids:
            places.append(area_line("materials", "material storage", by_location.get("materials")))
        characters = sorted(account.characters, key=lambda c: c.name)
        holders = sorted(((c, by_location.get(c.name, 0)) for c in characters if by_location.get(c.name, 0) > 0),
                         key=lambda pair: -pair[1])
        character_lines = []
        for character, count in holders:
            status = account.areas.get(f"character:{character.name}")
            carried = account.as_of(f"character:{character.name}") or account.as_of("characters")
            character_lines.append({"place": character.name, "count": count, "kind": "character",
                                    "note": f"{character.profession} {character.level}"
                                    + (f", bags {carried}" if carried
                                       else "" if status is None or status.observed else ", bags not re-read")})
        checked = [c for c in characters if by_location.get(c.name, 0) == 0
                   and (account.areas.get(f"character:{c.name}") is None or account.areas[f"character:{c.name}"].observed)]
        unread = [c for c in characters if by_location.get(c.name, 0) == 0
                  and account.areas.get(f"character:{c.name}") is not None and not account.areas[f"character:{c.name}"].observed]
        places.extend(character_lines)
        places.append(area_line("bank", "bank", by_location.get("bank")))
        places.append(area_line("shared", "shared inventory slots", by_location.get("shared")))
        if by_location.get(ON_ITS_WAY):
            # Units a read lost from his bags with no use of them heard, still counted (block 55, section 1).
            places.append({"place": ON_ITS_WAY, "count": int(by_location[ON_ITS_WAY]), "kind": "on its way",
                           "note": ON_ITS_WAY_NOTE})
        if not account.area_observed("characters") and "characters" not in account.carried:
            places.append(area_line("characters", "character bags", None))
        else:
            places.append({"place": f"{len(checked)} other character{'s' if len(checked) != 1 else ''} checked, none holding any",
                           "count": 0, "note": account.as_of("characters")})
            for c in unread:
                status = account.areas[f"character:{c.name}"]
                if account.as_of(f"character:{c.name}"):
                    places.append({"place": c.name, "count": 0, "note": account.as_of(f"character:{c.name}")})
                    continue
                places.append({"place": c.name, "count": None,
                               "note": f"not recorded since {_since(status.last_observed)}" if status.last_observed else "never recorded"})
        folded = {"characters_shown": 5, "characters_total": len(character_lines)}
    else:
        places.append({"place": "the account", "count": None, "note": "holdings never recorded"})
    if ok:
        for area, name, count in (("current_sell", "on the trading post, listed to sell", ledger.listed(item.id)),
                                  ("delivery", "in the delivery box", ledger.in_delivery(item.id))):
            observed = ledger.area_observed(area)
            if observed is None and not ledger.loaded:
                places.append({"place": name, "count": None, "note": "trading post history not recorded yet"})
            elif observed is False:
                places.append({"place": name, "count": None, "note": f"not recorded since {_since(ledger.current_at)}"})
            else:
                places.append({"place": name, "count": count, "note": ""})
    total = sum(p["count"] for p in places if p["count"] is not None)
    held_back = int((holdback or {}).get("units") or 0)
    # What the saved projects are holding.  Free is what no plan wants, and that
    # is the number a sale is safe against.
    claims = list((reservations.claims.get(item.id) if reservations is not None else None) or ())
    reserved = sum(c.units for c in claims)
    names = [{"project": c.project, "units": c.units, "pinned": c.pinned} for c in claims]
    if reservations is None:
        note = NOT_PLANNED_YET
    elif not claims:
        from .projects.sharing import none_words

        note = none_words(reservations)
    else:
        note = "; ".join(c.describe() for c in claims)
    # While the plans are being worked out again - about half a minute after a
    # prices or account reload - the last claims worked out stand, and say so.
    # Nothing that nothing has claimed is ever shown as safe to sell: at 06:23 on
    # 18 September that was 1,727 Globs of Ectoplasm where 1,204 were free
    # (block 7, section 4).
    if reserved_older and reservations is not None:
        note = f"{note} · {BEING_WORKED_OUT}"
    safe = None if reservations is None else max(0, (held or 0) - reserved - held_back)
    safe_note = (NO_COUNT_YET if reservations is None
                 else BEING_WORKED_OUT if reserved_older else "")
    ages = graph.freshness(now)
    return {
        "cost": cost,
        "places": places, "total": total, "folded": folded,
        "holdings_age": _age_text(ages.get("holdings_minutes")),
        "committed": {"reserved": reserved, "reserved_names": names, "reserved_note": note,
                      "held_back": held_back, "held_back_note": str((holdback or {}).get("note") or ""),
                      "safe_to_sell": safe, "safe_note": safe_note, "reserved_older": bool(reserved_older)},
    }


def item_payload(graph: Graph, ledger: Ledger, series: SeriesStore, item: Item, *, quantity: int | None,
                 now: _dt.datetime | None = None, holdback: dict[str, Any] | None = None,
                 material_ids: set[int] | None = None, reservations: Any = None,
                 reserved_older: bool = False,
                 archive: Any = None, checked: Any = None,
                 plans_reading: bool = False, record: Iterable[Any] = (),
                 where: dict[str, Any] | None = None) -> dict[str, Any]:
    from .drops import where_you_got_it

    record = list(record)

    now = now or _dt.datetime.now(tz=_dt.timezone.utc)
    ok, reason = graph.tradable(item)
    # A read he asked for by hand beats the sweep until the sweep overtakes it.
    price = (checked["price"] if checked else graph.market.prices.get(item.id))
    book = (checked["book"] if checked else (graph.market.book(item.id) if ok else None))
    account = graph.account
    held = account.owned(item.id) if account is not None else None
    holdings_note = account.holdings_note(item.id) if account is not None else "holdings not recorded"
    transactions = ledger.transactions(item.id)
    held_total = (held or 0) + ledger.listed(item.id) + ledger.in_delivery(item.id) if held is not None else None
    basis = fifo(transactions, held_now=held_total) if (transactions or held_total) else CostBasis()
    worth = sell_now(book, held).net if (book is not None and held) else None
    worth_unfilled = sell_now(book, held).walk.unfilled if (book is not None and held) else 0
    priced_worth = sell_now(book, basis.priced).net if (book is not None and basis.priced) else None
    up_down = (priced_worth - basis.basis) if (priced_worth is not None and basis.priced) else None
    ages = freshness(graph, now)
    if checked:
        # His own read, so its age is its own and not the sweep's.
        minutes = max(0.0, (now - _dt.datetime.fromisoformat(checked["at"])).total_seconds() / 60.0)
        ages = {**ages, "prices_minutes": minutes, "listings_minutes": minutes,
                "watch_minutes": minutes}
    tiles = {
        "price": ({"buy": price.buy_price, "sell": price.sell_price, "wanted": price.buy_quantity, "listed": price.sell_quantity}
                  if price is not None else None),
        "hold": held,
        "hold_note": holdings_note if (account is None or not account.loaded) else "account-wide",
        "average_cost": basis.average,
        "average_note": ("from your trading post history" if basis.priced else
                         "no purchase on record" if held else "none"),
        "worth": worth,
        "worth_note": (f"{worth_unfilled:,} find no buy order at all" if worth_unfilled else "sold into buy orders, after fees"),
        "up_or_down": up_down,
        "up_or_down_pct": (up_down / basis.basis) if (up_down is not None and basis.basis) else None,
        "up_or_down_note": ("against what you paid" if (up_down is not None and (held is None or basis.priced == held)) else
                            f"against what you paid for {basis.priced:,} of the {held:,}; the rest have no recorded cost"
                            if (up_down is not None) else "no recorded cost to compare against" if held else "none"),
    }
    waiting_sells = ledger.open_sells.get(item.id, [])
    position_tab = position_payload(graph, ledger, item, basis, holdback=holdback, reservations=reservations,
                                    reserved_older=reserved_older,
                                    material_ids=material_ids or set(), now=now)
    safe_to_sell = position_tab["committed"]["safe_to_sell"]
    # Where the quantity box starts and the words beside it, from one place (block 42, section 1(f)).
    prefilled, prefill_words = quantity_prefill(held, position_tab["committed"], listable=ok)
    return {
        "position_tab": position_tab,
        "item": {"id": item.id, "name": item.name, "rarity": item.rarity, "type": item.type, "chat_link": item.chat_link, "icon": item.icon, "tradable": ok, "tradable_reason": reason},
        "freshness": {"prices_minutes": ages.get("prices_minutes"), "prices_text": _age_text(ages.get("prices_minutes")),
                      "depth_text": _age_text(min((a for a in (ages.get("listings_minutes"), ages.get("watch_minutes")) if a is not None), default=None)),
                      "holdings_text": _age_text(ages.get("holdings_minutes"))},
        "tiles": tiles,
        "book": _book_rows(book),
        "book_note": ("" if book is not None else (reason if not ok else
                      "the last depth sweep asked for this item and it did not come back" if graph.market.book_missing(item.id)
                      else "buy orders and sell listings not recorded for this item yet")),
        # The quantity box is not the safe-to-sell count and never was called one:
        # where there is no count yet it starts from what he holds less what he
        # holds back, which is what it started from before (block 7, section 4) -
        # and the words beside it say which (block 42, section 1(f)).
        "walk": walk(book, quantity if quantity is not None else prefilled),
        "quantity_words": prefill_words,
        "safe_to_sell": safe_to_sell,
        "position": {"held": held, "listed": ledger.listed(item.id), "on_order": ledger.on_order(item.id),
                     "in_delivery": ledger.in_delivery(item.id), "holdings_note": holdings_note,
                     "ledger_note": ledger.since_text() if ledger.loaded else "trading post history not recorded yet"},
        "checked": bool(checked),
        "checked_at": str(checked["at"]) if checked else "",
        # Safe to sell is what he holds less what his projects have claimed, and
        # until the plans are read nothing has claimed anything.  The screens
        # that show it say so rather than showing a figure that will move.
        "plans_reading": bool(plans_reading),
        "trades": {"rows": trade_rows(ledger, book, item.id, basis), "count": len(transactions),
                   "summary": trades_summary(transactions, basis, since=None, until=None, held=held or 0, worth_now=worth,
                                             waiting_listings=waiting_sells),
                   "since": ledger.since_text()},
        "basis_notes": basis.notes,
        # Where he got it: the only record of a thing arriving, which the API
        # has never been able to answer.
        # Only the places he really got it, each in the Drops tab's own words, off
        # its own verdicts (block 23, section 4): the window's answer, when it gives one.
        "where_you_got_it": (where if where is not None
                             else where_you_got_it(archive, item.id, record=record,
                                                   item_ways=getattr(graph.reference, "ways", None))
                             if archive is not None
                             else {"title": "Where you got it", "rows": [],
                                   "none": "the drop archive is not being read on this computer",
                                   "subline": "", "since": ""}),
    }


def trades_payload(graph: Graph, ledger: Ledger, item: Item, *, since: _dt.datetime | None, until: _dt.datetime | None) -> dict[str, Any]:
    ok, _ = graph.tradable(item)
    book = graph.market.book(item.id) if ok else None
    account = graph.account
    held = account.owned(item.id) if account is not None else 0
    transactions = ledger.transactions(item.id)
    held_total = held + ledger.listed(item.id) + ledger.in_delivery(item.id)
    basis = fifo(transactions, held_now=held_total if account is not None else None)
    worth = sell_now(book, held).net if (book is not None and held) else None
    return {"summary": trades_summary(transactions, basis, since=since, until=until, held=held, worth_now=worth,
                                      waiting_listings=ledger.open_sells.get(item.id, [])),
            "rows": trade_rows(ledger, book, item.id, basis), "count": len(transactions)}


def history_payload(series: SeriesStore, history_root: Path | None, item_id: int, *, since: _dt.datetime | None,
                    until: _dt.datetime | None, now: _dt.datetime,
                    kinds: tuple[str, ...] = ("daily", "hourly", "minute"), opener: Any = None) -> dict[str, Any]:
    """The Item tab's chart: the ONE reading of an item's price over time (compass.history.over_time; block 41,
    section 4) - the recorder's series wherever it reaches, drawn solid, the history store's figures before it, drawn
    dashed, which source answers which part and the period each really covers, and, for a window with nothing in
    it, the sentence that says so.  gw2.app's price pages are read by nothing."""
    from .history.over_time import covers_words, empty_words, price_over_time, unread_words

    reading = price_over_time(item_id, series=series, history_root=history_root, since=since, until=until, now=now,
                              kinds=kinds, opener=opener)

    def drawn(point: dict[str, Any], store: bool) -> dict[str, Any]:
        made = {"t": _utc(point["t"]), "buy": point["buy"], "sell": point["sell"], "wanted": point["wanted"],
                "listed": point["listed"]}
        if store:
            made["from"] = point["from"]
        return made

    return {"recorder": [drawn(p, False) for p in reading.recorder],
            "store": [drawn(p, True) for p in reading.store],
            "from": _utc(since), "to": _utc(until or now),
            # What is not there, in place: never an empty chart on its own.
            "nothing": empty_words(reading),
            # Which source answers which part of the window, and the period each really covers.
            "covers": covers_words(reading),
            # The older history on the NAS that could not be read now (a PC that only views), or "": the panel's
            # source line says it too (block 42, section 1(a)).
            "unread": unread_words(reading),
            "parts": [{"kind": part.kind, "sources": list(part.sources), "first": _utc(part.first),
                       "last": _utc(part.last), "points": part.points} for part in reading.parts],
            "said": reading.said}


def span_bounds(query: dict[str, list[str]], now: _dt.datetime) -> tuple[_dt.datetime | None, _dt.datetime | None]:
    raw_from, raw_to = (query.get("from") or [""])[0], (query.get("to") or [""])[0]
    if raw_from or raw_to:
        since = _parse_day(raw_from) if raw_from else None
        until = _parse_day(raw_to, end=True) if raw_to else None
        return since, until
    span = (query.get("span") or ["30d"])[0]
    delta = SPANS.get(span, SPANS["30d"])
    return (now - delta) if delta else None, None


def _parse_day(text: str, *, end: bool = False) -> _dt.datetime | None:
    parsed = parse_time(text)
    if parsed is None:
        try:
            parsed = _dt.datetime.fromisoformat(text)
        except ValueError:
            return None
        if parsed.tzinfo is None:
            parsed = parsed.astimezone()
    if end and len(text) <= 10:
        parsed = parsed + _dt.timedelta(days=1) - _dt.timedelta(microseconds=1)
    return parsed


# ------------------------------------------------------------------- HTTP --

class CompassHandler(BaseHTTPRequestHandler):
    state: AppState                  # set by make_server
    server_version = "GW2Compass/1"
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:   # noqa: A002 - the base class's name
        return                                                 # the log file, not stderr

    # -- helpers --------------------------------------------------------------

    def _json(self, payload: Any, status: int = 200) -> None:
        remember = getattr(self, "_remember_as", None)
        if remember and status == 200:
            self.state.remember_payload(remember, payload)
            self._remember_as = None
        if getattr(self.state, "reads_copy", False) and isinstance(payload, dict) and "mirror" not in payload \
                and urllib.parse.urlparse(self.path).path.startswith("/api/"):
            # Every answer carries the band's words, from what the copy's refresher wrote
            # down: never a look at the NAS.
            payload = {**payload, "mirror": self.state.copy_words()}
        body = json.dumps(payload, default=str).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _file(self, path: Path) -> None:
        if not path.is_file():
            self._json({"error": "not found"}, 404)
            return
        body = path.read_bytes()
        kind = mimetypes.guess_type(str(path))[0] or "application/octet-stream"
        self.send_response(200)
        self.send_header("Content-Type", kind + ("; charset=utf-8" if kind.startswith("text/") or kind.endswith("javascript") else ""))
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    #: One tile's address, and nothing else.  A page asking for a tile must not
    #: be able to ask for anything else on the disk.
    #:
    #: The floor may be negative, and until block 7 it could not: every floor of
    #: the Mists is one (Mistlock Sanctuary is continent 1 floor -31), so
    #: /tiles/1/-31/7/185/134.jpg did not match, the window answered "not a tile"
    #: to its own page, and every map in the Mists drew as a grid of "no tile"
    #: squares however well the service answered for it.
    A_TILE = re.compile(r"^(\d{1,3})/(-?\d{1,3})/(\d{1,2})/(\d{1,5})/(\d{1,5})\.jpg$")

    def _tile(self, state: "AppState", address: str) -> None:
        """One map tile: from the folder, or fetched once and kept there.

        A tile nobody can fetch is answered 404 and the page draws its own dark
        square with "no tile" in it - never a hole, never a crash.  A tile that is
        not on this PC yet is fetched by the tile lane, never in this handler
        (block 26, section 1): the answer is at once, 404 "no tile yet", and the
        page asks for that tile again in a few seconds.
        """
        from .maps.tiles import NO_TILE, NOT_NOW, NOT_YET, Tile

        found = self.A_TILE.match(address)
        if found is None:
            self._json({"error": "not a tile"}, 404)
            return
        tile = Tile(*(int(part) for part in found.groups()))
        cache = state.tiles()
        body, coming = cache.bytes_or_coming(tile)
        if body is None:
            # The service's own "no tile", told apart from one the internet did not give just now
            # (block 34, section 7).
            self._json({"error": NOT_YET if coming else NO_TILE if cache.is_missing(tile) else NOT_NOW}, 404)
            return
        self.send_response(200)
        self.send_header("Content-Type", "image/jpeg")
        self.send_header("Content-Length", str(len(body)))
        # A tile never changes: the game's own map is the same between patches,
        # and a new zone arrives as new tiles at new coordinates.
        self.send_header("Cache-Control", "public, max-age=604800")
        self.end_headers()
        self.wfile.write(body)

    def _map_picture(self, state: "AppState", key: str) -> None:
        """The wiki's picture of one map, out of the curated list (block 4, 3.7)."""
        body, kind = state.map_picture(key) if key.isdigit() else (b"", "")
        if not body:
            self._json({"error": "no picture"}, 404)
            return
        self.send_response(200)
        self.send_header("Content-Type", kind or "image/jpeg")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "public, max-age=604800")
        self.end_headers()
        self.wfile.write(body)

    def _map_icon(self, state: "AppState", key: str) -> None:
        """One map icon, by its kind: "waypoint", "hero:Heart of Thorns".

        Answered from the adopted dataset, which is one file of base64 pictures;
        a key nobody has an icon for is a 404 and the page draws its old shape.
        """
        import urllib.parse as _parse

        body = state.map_icon(_parse.unquote(key))
        if not body:
            self._json({"error": "no icon"}, 404)
            return
        self.send_response(200)
        self.send_header("Content-Type", "image/png")
        self.send_header("Content-Length", str(len(body)))
        # An icon never changes: the dataset is loaded once and never again.
        self.send_header("Cache-Control", "public, max-age=604800")
        self.end_headers()
        self.wfile.write(body)

    def _alert_sound(self, state: "AppState", name: str) -> None:
        """The .wav he imported, served to the page that plays it.

        Only out of the alerts folder, and only by its own bare name: a page
        asking for a sound must never be able to ask for anything else.
        """
        from .alerts import Alerts

        clean = urllib.parse.unquote(name or "")
        if not clean or "/" in clean or "\\" in clean or ".." in clean:
            self._json({"error": "not found"}, 404)
            return
        self._file(Alerts.sounds_dir(state.settings.storage.state_directory) / clean)

    def _item(self, graph: Graph, raw: str) -> Item | None:
        try:
            return graph.reference.items.get(int(raw))
        except ValueError:
            return None

    # -- routes ---------------------------------------------------------------

    #: What a viewer answers itself whatever the NAS does: its status and its own health.
    #: ...and the in-game overlay's feed, answered from what this window keeps whatever the NAS does (overlay 1).
    VIEWER_ALWAYS = ("/api/status", "/api/health", "/api/drawn", "/api/overlay")

    def do_GET(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        path, query = parsed.path, urllib.parse.parse_qs(parsed.query)
        now = utc_now()
        state = self.state
        self._remember_as = None
        if getattr(state, "viewer", False) and not getattr(state, "reads_copy", False) \
                and path.startswith("/api/") and path not in self.VIEWER_ALWAYS:
            # (A viewer with a local copy answers from the copy whatever the NAS does.)
            from .viewer import mirror_words

            down = mirror_words(state.settings)
            if down:
                # Within five seconds, from what this window already loaded: the
                # screen's last answer with the sentence, never a wait on the share.
                remembered = state.remembered_payload(self.path)
                answer = dict(remembered) if isinstance(remembered, dict) else {"error": down}
                answer["mirror"] = down
                self._json(answer)
                return
            self._remember_as = self.path
        try:
            if path == "/map":
                # Its own window, its own page: the same engine and the same
                # data as the Command Center's panel, big enough to drag onto
                # another monitor.
                self._file(WEB_DIR / "map.html")
            elif path == "/health":
                # Its own page and its own window: nothing is added to the
                # Compass screens, and nothing here loads the item data.
                self._file(WEB_DIR / "health.html")
            elif path == "/api/drawn":
                # The page's first frame (block 34, section 10a): its window stops waiting for it.
                said = getattr(state, "frame_drawn", None)
                if said is not None:
                    said()
                self._json({"ok": True})
            elif path == "/api/overlay":
                # The in-game overlay's once-a-second ask (overlay 1, section 1): the kept answer, handed over.
                self._json(state.overlay_answer())
            elif path == "/api/health":
                from .health import picture
                program = getattr(state, "recorder_program", None)
                self._json(picture(state.settings, recorder=program is not None))
            elif path == "/show" and getattr(state, "recorder_program", None) is not None:
                # A second Compass Recorder asks the first to show itself (block 23, 3c).
                self._json({"ok": state.recorder_program.show()})
            elif path == "/api/recorder" and getattr(state, "recorder_program", None) is not None:
                program = state.recorder_program
                seen = getattr(program, "window_visible", None)
                self._json({**program.status(), "window_visible": bool(seen()) if seen else None})
            elif path.startswith("/map-picture/"):
                # The wiki's own picture of a map the tile service has none of.
                self._map_picture(state, path[len("/map-picture/"):])
            elif path.startswith("/map-icon/"):
                # The game's own map icon, out of the reference dataset: the page
                # asks for one per kind and the browser keeps it (block 4, 3.1).
                self._map_icon(state, path[len("/map-icon/"):])
            elif path.startswith("/tiles/"):
                # ArenaNet's own picture of a zone, kept on this PC after the
                # first view.  Nothing here runs unless a map is being drawn:
                # this is the request the screen makes for a tile it is about
                # to put on the page.
                self._tile(state, path[len("/tiles/"):])
            elif path == "/" or path.startswith(PAGE_ADDRESSES):
                # Every tab's own address is the one page, so a reload lands on
                # the tab he was on (block 13, section 1d).  Said in the log: a
                # reload is how he brings a page back (block 26, section 1).
                state.log.info("the page was opened at %s", path)
                self._file(WEB_DIR / "index.html")
            elif path == "/api/projects":
                # He opened the Projects screen: the prices the plans spend are looked
                # at now, with no hour between (block 26, section 4).
                state.check_the_plans_now()
                # The stamp before the plans are built (block 15, section 4a): a
                # change that lands during the build moves it on the next read.
                stamp_before = state.stamps()["stamps"].get("projects", "")
                built = state.plans()
                graph, _ = state.snapshot()
                # Served while they are worked out again behind the screen (block 22,
                # section 3b): their time where the page says how old their money is.
                as_of = _clock(built["again"]) if built.get("again") else ""
                view = projects_screen.build(built["store"], built["plans"], built["reservations"],
                                             built["overlaps"], open_name=(query.get("open") or [""])[0],
                                             data=state.requirements(), account=graph.account,
                                             currencies=graph.reference.currencies,
                                             prices_from=state.prices_behind_the_plans(
                                                 graph, built["plans"]), now=now,
                                             pricing=state.pricing_now(), again_as_of=as_of)
                payload = view.to_dict()
                if built.get("again"):
                    # ...and the page asks the stamps until the new ones land (3d).
                    payload["rebuilding"] = {"as_of": as_of,
                                             "says": projects_screen.AS_OF_AGAIN.format(clock=as_of)}
                plan = built["plans"].get(view.open_project)
                payload["subtitle"] = projects_screen.subtitle(plan) if plan else ""
                # A projects file that did not read, and the copy being used
                # instead, said where he reads first.
                unreadable = getattr(built["store"], "unreadable", "")
                payload["unreadable"] = unreadable
                if unreadable and payload["subtitle"]:
                    payload["subtitle"] = unreadable[0].upper() + unreadable[1:] + " · " + payload["subtitle"]
                payload["footnote"] = (projects_screen.footnote(plan) if plan
                                       else projects_screen.PLAN_FOOTNOTE)
                payload["account"] = state.account_read(now)
                self._json(state.stamped("projects", payload, stamp=stamp_before))
            elif path == "/api/projects/search":
                graph, _ = state.snapshot()
                self._json({"matches": project_matches((query.get("q") or [""])[0],
                                                       items=graph.reference.items,
                                                       achievements=state.achievements())})
            elif path.startswith("/static/"):
                name = Path(path[len("/static/"):]).name
                self._file(WEB_DIR / name)
            elif path == "/api/status":
                with state.lock:
                    payload = {"loaded": state.loaded, "stage": state.stage, "error": state.error,
                               "loaded_at": _utc(state.loaded_at), "load_seconds": state.load_seconds,
                               # The token this window's own page sends with a POST (26, 8).
                               "page_token": state.page_token}
                # The part the warm-up is on, until it is done (block 22, section 2).
                warming = state.warming()
                if warming:
                    payload["warming"] = warming
                # "The game updated on Tuesday. Loading what's new: items done,
                # maps done, achievements 3 of 5" - on the page, never a pop-up.
                if state.viewer:
                    from .viewer import mirror_words, published_at, source_machine

                    down = mirror_words(state.settings)
                    payload["viewer"] = {"machine": source_machine(state.settings),
                                         "published_at": published_at(state.settings)}
                    payload["mirror"] = down
                    if state.reads_copy:
                        payload["mirror"] = state.copy_words()
                        down = ""                    # the copy is read whatever the NAS does
                    remembered = state.remembered_payload("game_update")
                    payload["game_update"] = remembered if down else update_words(state.settings)
                    if not down:
                        state.remember_payload("game_update", payload["game_update"])
                else:
                    payload["game_update"] = update_words(state.settings)
                # A build check that could not run is a status line on the page,
                # never only a hidden log line.
                payload["build_check_failed"] = getattr(state, "build_check_failed", "")
                # And the one question Compass is waiting on: a legendary it saw
                # arrive while other things left.  The band is on every screen,
                # one at a time, and it stays until he answers it.
                payload["forge_question"] = state.forge_question()
                if state.loaded:
                    payload["freshness"] = freshness(state.graph, now)     # type: ignore[arg-type]
                self._json(payload)
            elif path == "/api/stamps":
                self._json(state.stamps(showing=(query.get("showing") or [""])[0]))
            elif path == "/api/settings":
                self._json(state.stamped("settings", lambda: state.settings_screen()))
            elif path == "/api/watches":
                # His watch list, on the Item tab (block 34, section 5).
                self._json(state.stamped("watches", lambda: state.watch_list_screen()))
            elif path == "/api/band":
                self._json({"band": state.band(), "watch_sound": state.watch_sound()})
            elif path == "/api/heard":
                # Held open until a drop is heard on this PC (block 17, section 6), or
                # today is judged again (block 28, section 6).
                try:
                    judged = int((query.get("judged") or [""])[0])
                except ValueError:
                    judged = None                    # a page that names no judging
                self._json(state.heard_since(int((query.get("after") or ["0"])[0] or 0),
                                             float((query.get("wait") or ["25"])[0] or 25), judged=judged))
            elif path.startswith("/api/alert-sound/"):
                self._alert_sound(state, path[len("/api/alert-sound/"):])
            elif path == "/api/where-you-got-it":
                # The Item screen asks again while its list is being worked out (block 23, 4).
                self._json(state.where_you_got_it(_whole((query.get("item") or ["0"])[0])))
            elif path == "/api/drops/since":
                # ...and the view the page shows, for the count line it writes (block 26, 7).
                view = {name: (query.get(name) or [""])[0] for name in ("from", "to", "shown", "drops", "every")}
                self._json(state.drops_since(
                    day=(query.get("day") or [""])[0], after=(query.get("after") or [""])[0],
                    which=(query.get("which") or [""])[0],
                    search=(query.get("search") or [""])[0],
                    at_least=int((query.get("at_least") or ["0"])[0] or 0), view=view,
                    have=(query.get("have") or ["1"])[0] != "0",
                    # The page's view of today by the kept day's numbers (block 29, 4).
                    changed=_maybe_int((query.get("changed") or [""])[0]),
                    built=_maybe_int((query.get("built") or [""])[0])))
            elif path == "/api/drops":
                try:
                    self._json(state.stamped("drops", lambda: state.drops_screen(
                        since=(query.get("from") or [""])[0],
                        until=(query.get("to") or [""])[0],
                        which=(query.get("filter") or [""])[0],
                        search=(query.get("q") or [""])[0].strip(),
                        at_least=_whole((query.get("worth") or ["0"])[0]),
                        dates_set=(query.get("dates") or [""])[0] == "set",
                        still_asked=self._still_asked)))
                except CalledOff as exc:
                    state.log.info("%s", exc)
            elif path == "/api/returns":
                # The Diminishing returns tab (block DR1, sections 4 and 5), as of the clock.
                self._json(state.stamped("returns", lambda: state.returns_screen()))
            elif path == "/api/returns/top":
                # ...and its top panel alone, asked once a second while he is in the game.
                self._json(state.returns_top())
            elif path == "/api/returns/character":
                # ...and one character's runs, opened from the characters table (section 5).
                self._json(state.returns_character((query.get("name") or [""])[0]))
            elif path == "/api/map":
                self._json(state.stamped("map", lambda: state.map_payload(query, now)))
            elif path == "/api/map/you":
                # The light read: his mark alone, four times a second where the
                # game runs here (block 12, section 2) - and what the page says of its
                # own frames, for the log (block 31, section 2).
                if "drew" in query:
                    state.map_drawing((query.get("drew") or [""])[0], (query.get("shown") or ["0"])[0],
                                      (query.get("page") or [""])[0])
                self._json(state.where_you_are(now))
            elif path == "/api/map/list":
                # Every map by name, for the window's "show this map" control.
                # Read once by the page; the payload a map draws from stays the
                # size of one map.
                self._json(state.map_list())
            elif path == "/api/market/slow":
                self._json(state.slow_box(utc_now()))
            elif path == "/api/market":
                self._json(state.stamped("market", lambda: state.market_screen()))
            elif path == "/api/gemstore/watched":
                self._json(state.watched_payload())
            elif path == "/api/gemstore":
                self._json(state.stamped("gemstore", lambda: state.gemstore_screen()))
            elif path == "/api/gemstore/thing":
                self._json(state.gemstore_thing((query.get("key") or [""])[0]))
            elif path == "/api/command":
                self._json(state.stamped("command", lambda: state.command_center()))
            elif path == "/api/command/search":
                self._json(state.command_search((query.get("q") or [""])[0]))
            elif path == "/api/recipes/compare":
                # Both recipes for one thing, his and theirs, for the compare the
                # plan line opens in place.  Read from what is already on disk:
                # the disagreement was worked out when they were adopted.
                graph, _ = state.snapshot()
                try:
                    item_id = int((query.get("item_id") or ["0"])[0])
                except ValueError:
                    item_id = 0
                book = getattr(graph, "yours", None)
                mine = book.for_output(item_id) if book is not None else ()
                found = (graph.disagreements.for_item(item_id)
                         if getattr(graph, "disagreements", None) is not None else None)
                if not mine or found is None:
                    self._json({"error": "there is nothing to compare for that item"}, 404)
                else:
                    self._json({"item_id": item_id, "mine": mine[-1].ingredients_said,
                                "told_by": mine[-1].told_words, "theirs": found.theirs,
                                "source": found.source, "words": found.words})
            elif path == "/api/recipes/where":
                self._json(state.where_options((query.get("q") or [""])[0]))
            elif path == "/api/search":
                graph, _ = state.snapshot()
                wanted = (query.get("q") or [""])[0]
                self._json({"matches": search(graph, wanted),
                            "currencies": wallet_search(graph, wanted)})
            elif path.startswith("/api/item/"):
                graph, ledger = state.snapshot()
                parts = path[len("/api/item/"):].split("/")
                item = self._item(graph, parts[0])
                if item is None:
                    self._json({"error": f"no item with id {parts[0]}"}, 404)
                    return
                sub = parts[1] if len(parts) > 1 else ""
                if sub == "":
                    qty = query.get("qty", [None])[0]
                    payload = item_payload(graph, ledger, state.series, item, quantity=int(qty) if qty else None, now=now,
                                            checked=state.checked(item.id),
                                            # What this screen's own figure was built from,
                                            # not whether a *fresh* plan is ready: the two
                                            # differ the moment the account is read again,
                                            # and then the note said "plans being read" over
                                            # a count that already had the projects' claims
                                            # taken out of it.
                                            plans_reading=state.reservations() is None,
                                            holdback=state.holdbacks().get(str(item.id)),
                                            material_ids=state.material_ids,
                                            reservations=state.reservations_or_the_last()[0],
                                            reserved_older=state.reservations_or_the_last()[1],
                                            archive=state.reader().archive,
                                            where=state.where_you_got_it(item.id))
                    # The projects there are, by name, read off the store as it is
                    # now - it is one small file.  The purple "you came here from
                    # the plan" band names a project, and a band naming one that
                    # is not a project any more is a band about nothing (block 10,
                    # section 4).
                    payload["projects"] = [p.name for p in state.project_store().projects]
                    # The watch form's words, in the picture's (block 34, section 4).
                    from .screens.watches import form_words

                    payload["watch_form"] = form_words()
                    self._json(payload)
                elif sub == "walk":
                    qty = int((query.get("qty") or ["0"])[0])
                    ok, _ = graph.tradable(item)
                    self._json(walk(graph.market.book(item.id) if ok else None, qty))
                elif sub == "history":
                    since, until = span_bounds(query, now)
                    root, kinds, opener = state.history_reading()
                    self._json(history_payload(state.series, root, item.id, since=since, until=until, now=now,
                                               kinds=kinds, opener=opener))
                elif sub == "getmore":
                    raw = (query.get("qty") or [""])[0]
                    default = item_payload_quantity(graph, state, item)
                    self._json(state.getmore(item.id, int(raw) if raw else default))
                elif sub == "trades":
                    since, until = span_bounds({**query, "span": query.get("span") or ["all"]}, now)
                    self._json(trades_payload(graph, ledger, item, since=since, until=until))
                else:
                    self._json({"error": "not found"}, 404)
            else:
                self._json({"error": "not found"}, 404)
        except NotReady as exc:
            self._json({"error": "loading", "stage": str(exc)}, 503)
        except DROPPED as exc:
            # A browser that navigated away while a page or a file was being
            # written to it.  The server's own handler quiets these, but a write
            # that raises inside this try never reaches it - so the static page
            # path printed a whole socketserver stack for every one.  There is
            # nothing to answer and nothing to do: one line, and carry on.
            state.log.debug("the browser closed a connection while %s was being sent (%s)",
                            path, type(exc).__name__)
        except Exception as exc:  # noqa: BLE001 - the window shows the message; the log keeps the detail
            state.log.warning("request failed path=%s error=%s", path, exc, exc_info=True)
            self._json({"error": str(exc)}, 500)

    def _projects_post(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        """Adding, removing, ordering, pinning and ticking - all in one place.

        Every one of them writes the projects file and then drops the cached
        plans, so the next read is worked out from what he just changed.
        """
        state = self.state
        store = state.project_store()
        what = path[len("/api/projects"):].strip("/")

        if what in ("", "add"):
            name = str(body.get("name") or "").strip()
            if not name:
                raise ValueError("a project needs a name")
            project = Project(name=name, kind=str(body.get("kind") or "item"),
                              quantity=max(1, int(body.get("quantity") or 1)),
                              item_id=_maybe_int(body.get("item_id")),
                              achievement_id=_maybe_int(body.get("achievement_id")),
                              skin_id=_maybe_int(body.get("skin_id")))
            if body.get("priority"):
                project.priority = str(body["priority"])
            made = store.add(project)
            state.save_projects(store)
            return {"ok": True, "open": made.name}

        project = store.get(str(body.get("name") or ""))
        if project is None:
            raise ValueError(f"there is no project called \"{body.get('name')}\"")

        if what == "remove":
            store.remove(project.name)
            state.save_projects(store)
            nxt = store.active[0].name if store.active else ""
            return {"ok": True, "removed": project.name, "open": nxt}
        if what == "priority":
            if not store.set_priority(project.name, str(body.get("priority") or "")):
                raise ValueError("a priority is High, Medium or Low")
            state.save_projects(store)
            return {"ok": True, "open": project.name, "priority": project.priority}
        if what == "plan-for":
            if not store.set_plan_for(project.name, str(body.get("plan_for") or "")):
                raise ValueError("plan for cheapest or fastest")
            state.save_projects(store)
            return {"ok": True, "open": project.name, "plan_for": project.plan_for}
        if what == "pin":
            pin_stack(project, str(body.get("step") or ""), int(body.get("units") or 0))
            state.save_projects(store)
            return {"ok": True, "open": project.name, "pinned": project.pinned}
        if what == "done":
            step = str(body.get("step") or "")
            if not step:
                raise ValueError("say which step")
            if body.get("done"):
                when = project.mark_said_done(step)
                state.save_projects(store)
                return {"ok": True, "open": project.name, "step": step, "said_done_at": when}
            project.said_done.pop(step, None)
            state.save_projects(store)
            return {"ok": True, "open": project.name, "step": step, "said_done_at": ""}
        if what == "way":
            # The same pick the Get more tab makes, made from the plan line's own
            # fold: it is kept until he says "let Compass choose".
            step = str(body.get("step") or "")
            if not step:
                raise ValueError("say which step")
            key = str(body.get("key") or "")
            if key:
                project.chosen[step] = {"key": key, "text": str(body.get("words") or ""),
                                        "copper": body.get("copper"),
                                        "time": str(body.get("time") or "")}
            else:
                project.chosen.pop(step, None)
            state.save_projects(store)
            return {"ok": True, "open": project.name, "step": step, "chosen": project.chosen.get(step)}
        if what == "chose":
            step = str(body.get("step") or "")
            if not step:
                raise ValueError("say which step")
            route = body.get("route")
            if route:
                project.chosen[step] = {k: route.get(k) for k in ("key", "kind", "text", "cost", "copper", "time", "note")}
            else:
                project.chosen.pop(step, None)
            state.save_projects(store)
            return {"ok": True, "open": project.name, "step": step, "chosen": project.chosen.get(step)}
        raise ValueError(f"not found: {path}")

    def _still_asked(self) -> bool:
        """Whether the page still wants this answer: a page that called its question
        off closed the connection, which reads as "readable, and empty" (block 26, 2)."""
        import select
        import socket as _socket

        try:
            ready, _, _ = select.select([self.connection], [], [], 0)
            if not ready:
                return True
            return self.connection.recv(1, _socket.MSG_PEEK) != b""
        except (OSError, ValueError):
            return False

    #: The header the page sends its token in (block 26, section 8).
    TOKEN_HEADER = "X-Compass-Token"

    def _from_this_window(self, query: Mapping[str, Any] | None = None) -> bool:
        """A request from this window's own page, and from nothing else (block 26, section
        8): its Origin is this window's own - http, this PC's loopback, this server's own
        port - and it carries the page's token, a random one made when this window
        started, which only its own page can read (from /api/status: a page of any other
        origin is refused the answer by the browser).  A page in any browser on this PC,
        served from another local port, passed the old test - JSON and a local Origin -
        and could press any button of his (the block-18 check's finding 5).  The sound
        file, sent as it is, carries the token in its query - the one route that may."""
        port = int(self.server.server_address[1])
        origin = (self.headers.get("Origin") or "").rstrip("/")
        if origin not in (f"http://127.0.0.1:{port}", f"http://localhost:{port}"):
            return False
        said = self.headers.get(self.TOKEN_HEADER) or ""
        if not said and urllib.parse.urlparse(self.path).path == "/api/alert-sound":
            said = ((query or {}).get("token") or [""])[0]
        token = str(getattr(self.state, "page_token", "") or "")
        return bool(token) and hmac.compare_digest(str(said), token)

    def do_POST(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b""
        # Every POST route behind the one guard: this window's own page, and nothing
        # else, may change anything (block 26, section 8).
        if not self._from_this_window(urllib.parse.parse_qs(parsed.query)):
            self._json({"ok": False, "problem": FROM_THIS_WINDOW_ONLY}, 403)
            return
        # The one request that is not JSON: the sound file itself, sent as it
        # is, with which alert it belongs to and its name in the query.
        if parsed.path == "/api/alert-sound":
            asked = urllib.parse.parse_qs(parsed.query)
            try:
                self._json(self.state.import_sound(int((asked.get("number") or ["0"])[0]),
                                                   (asked.get("name") or [""])[0], raw,
                                                   watch=(asked.get("watch") or [""])[0]))
            except (KeyError, ValueError, TypeError, OSError) as exc:
                self._json({"error": str(exc)}, 400)
            return
        try:
            body = json.loads(raw.decode("utf-8")) if raw else {}
        except (UnicodeDecodeError, json.JSONDecodeError):
            self._json({"error": "the request was not JSON"}, 400)
            return
        if parsed.path in ("/api/recorder/stop", "/api/recorder/start"):
            # The Compass Recorder's menu (block 23, section 3d): only its own page asks.
            program = getattr(self.state, "recorder_program", None)
            if program is None:
                self._json({"error": "not found"}, 404)
                return
            self._json(program.stop_recording() if parsed.path.endswith("/stop") else program.start_recording())
            return
        if parsed.path == "/api/health/flash":
            # The page asks the window to flash its taskbar button once, for a
            # problem it has just shown for the first time.  Nothing else can
            # reach the window handle from a page.
            flash = getattr(self.state, "flash_the_taskbar", None)
            self._json({"ok": bool(flash and flash())})
            return
        if parsed.path == "/api/account/refresh":
            try:
                self._json(self.state.read_account_now())
            except Exception as exc:  # noqa: BLE001 - the board says what went wrong, and stays up
                self.state.log.warning("account refresh failed: %s", exc, exc_info=True)
                self._json({"ok": False, "problem": str(exc)})
            return
        if parsed.path == "/api/map/follow":
            self._json(self.state.follow_him())
            return
        if parsed.path == "/api/map/pin":
            try:
                self._json(self.state.set_map_pin(body))
            except Exception as exc:  # noqa: BLE001 - a pin is never a dead window
                self.state.log.warning("could not set the pin: %s", exc, exc_info=True)
                self._json({"ok": False, "problem": str(exc)})
            return
        if parsed.path == "/api/check-now":
            try:
                self._json(self.state.check_now(body))
            except (KeyError, ValueError, TypeError) as exc:
                self._json({"error": str(exc)}, 400)
            except NotReady as exc:
                self._json({"error": f"the data is still loading ({exc})"}, 503)
            return
        if parsed.path == "/api/gemstore/star":
            try:
                self._json(self.state.star(body))
            except (KeyError, ValueError, TypeError, OSError) as exc:
                self._json({"error": str(exc)}, 400)
            return
        if parsed.path == "/api/watch":
            try:
                self._json(self.state.watch_add(body))
            except (KeyError, ValueError, TypeError) as exc:
                self._json({"error": str(exc)}, 400)
            except NotReady as exc:
                self._json({"error": f"the data is still loading ({exc})"}, 503)
            return
        if parsed.path == "/api/watch/remove":
            try:
                self._json(self.state.watch_remove(body))
            except (KeyError, ValueError, TypeError) as exc:
                self._json({"error": str(exc)}, 400)
            return
        if parsed.path == "/api/watch/on":
            try:
                self._json(self.state.watch_switch(body))
            except (KeyError, ValueError, TypeError) as exc:
                self._json({"error": str(exc)}, 400)
            return
        if parsed.path.startswith("/api/trails"):
            try:
                self._json(self.state.trails_post(parsed.path, body))
            except (KeyError, ValueError, TypeError) as exc:
                self._json({"error": str(exc)}, 400)
            return
        if parsed.path.startswith("/api/projects"):
            try:
                self._json(self._projects_post(parsed.path, body))
            except (KeyError, ValueError, TypeError) as exc:
                self._json({"error": str(exc)}, 400)
            return
        if parsed.path.startswith("/api/command/"):
            try:
                self._json(self.state.command_post(parsed.path, body))
            except (KeyError, ValueError, TypeError) as exc:
                self._json({"error": str(exc)}, 400)
            except NotReady as exc:
                self._json({"error": f"the data is still loading ({exc})"}, 503)
            return
        if parsed.path == "/api/alerts":
            try:
                self._json(self.state.set_alert(body))
            except (KeyError, ValueError, TypeError) as exc:
                self._json({"error": str(exc)}, 400)
            return
        if parsed.path == "/api/alerts/dismiss":
            self._json(self.state.dismiss_band(str(body.get("key") or "")))
            return
        if parsed.path == "/api/here":
            self._json(self.state.he_is_here())
            return
        if parsed.path == "/api/logon":
            self._json(self.state.set_logon(body))
            return
        if parsed.path in ("/api/key", "/api/token"):
            # The one writer of config.local.json: only this window's own page may
            # use it (block 18, 5) - the guard every POST passes now (block 26, 8).
            try:
                self._json(self.state.save_key(body) if parsed.path == "/api/key" else self.state.save_token(body))
            except Exception as exc:  # noqa: BLE001 - the row says what went wrong; never the value
                self.state.log.warning("could not save the %s: %s", parsed.path.rsplit("/", 1)[-1],
                                       exc.__class__.__name__)
                self._json({"ok": False, "problem": f"it could not be saved ({exc.__class__.__name__})"})
            return
        if parsed.path == "/api/forge-seen":
            try:
                self._json(self.state.answer_forge_question(body))
            except (KeyError, ValueError, TypeError) as exc:
                self._json({"error": str(exc)}, 400)
            except NotReady as exc:
                self._json({"error": f"the data is still loading ({exc})"}, 503)
            return
        if parsed.path in ("/api/recipes", "/api/recipes/decide"):
            try:
                self._json(self.state.record_recipe(body) if parsed.path == "/api/recipes"
                           else self.state.decide_recipe(body))
            except (KeyError, ValueError, TypeError) as exc:
                self._json({"error": str(exc)}, 400)
            except NotReady as exc:
                self._json({"error": f"the data is still loading ({exc})"}, 503)
            return
        if parsed.path == "/api/holdback":
            try:
                entry = self.state.set_holdback(int(body["item_id"]), int(body.get("units") or 0), str(body.get("note") or ""))
                self._json({"ok": True, "holdback": entry})
            except (KeyError, ValueError, TypeError) as exc:
                self._json({"error": str(exc)}, 400)
            return
        if parsed.path != "/api/ledger":
            self._json({"error": "not found"}, 404)
            return
        try:
            kind = str(body.get("kind") or "")
            if kind not in MANUAL_KINDS:
                raise ValueError(f"what happened must be one of: {', '.join(MANUAL_KINDS)}")
            quantity = int(body.get("quantity") or 0)
            price = body.get("unit_price")
            price = int(price) if price not in (None, "") else None
            if kind in ("bought", "sold") and price is None:
                raise ValueError("a purchase or a sale needs the price per unit")
            when = _parse_day(str(body.get("when") or "")) or _dt.datetime.now(tz=_dt.timezone.utc)
            row = add_manual(self.state.manual_path, item_id=int(body["item_id"]), kind=kind, quantity=quantity,
                             unit_price=price, when=when, note=str(body.get("note") or ""))
            self.state.reload_ledger()
            self._json({"ok": True, "entry": {k: row[k] for k in ("kind", "quantity", "unit_price", "when", "note")}})
        except (KeyError, ValueError, TypeError) as exc:
            self._json({"error": str(exc)}, 400)


def _parsed(stamp: str) -> _dt.datetime | None:
    """An ISO time, or None."""
    try:
        at = _dt.datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return at if at.tzinfo is not None else at.replace(tzinfo=_dt.timezone.utc)


def _hhmm(stamp: str) -> str:
    """An ISO time on this PC's clock, "22:41"."""
    at = _parsed(stamp)
    return at.astimezone().strftime("%H:%M") if at is not None else "?"


def _mark_of(path: Path) -> str:
    """A file's write time and size, or "-" where there is no file."""
    try:
        found = path.stat()
    except OSError:
        return "-"
    return f"{found.st_mtime_ns}:{found.st_size}"


#: What every POST route answers a request that is not this window's own page (block 26,
#: section 8; it was said of the key and the token alone).
FROM_THIS_WINDOW_ONLY = "only this window's own page may change anything here"

#: What a browser dropping a connection looks like, whichever way it drops it.
#: Windows raises 10054 when the peer resets and 10053 when it aborts; a pipe
#: that has gone is the third.  Named once, so the two places that have to know
#: cannot disagree about it.
DROPPED = (ConnectionResetError, ConnectionAbortedError, BrokenPipeError)


class CompassServer(ThreadingHTTPServer):
    """The local server, with one thing to say about a closed connection.

    A browser that navigates away mid-response drops the socket, and the
    standard library prints the whole stack into the window's log for it.  It is
    not a fault of ours and there is nothing to do about it, so it gets one
    quiet line and the server carries on; anything else still gets its stack.
    """

    log: Any = None
    #: The listen backlog, set on purpose (block 26, section 1): the standard
    #: library's is 5, and a connection past it is refused by Windows - the
    #: page's 18 files, its tiles and its polls at one reload came to more.
    request_queue_size = 128

    def handle_error(self, request: Any, client_address: Any) -> None:
        kind, value = sys.exc_info()[:2]
        if kind is not None and issubclass(kind, DROPPED):
            if self.log is not None:
                self.log.debug("the browser closed a connection before the answer was sent (%s)",
                               kind.__name__)
            return
        super().handle_error(request, client_address)


def make_server(settings: Settings, state: AppState, *, port: int | None = None) -> ThreadingHTTPServer:
    handler = type("BoundHandler", (CompassHandler,), {"state": state})
    server = CompassServer(("127.0.0.1", port if port is not None else settings.window.port), handler)
    server.daemon_threads = True
    server.log = getattr(state, "log", None)
    return server


__all__ = ["AppState", "NotReady", "CalledOff", "make_server", "CompassServer", "DROPPED", "item_payload", "position_payload", "getmore_payload",
           "currencies_paid_in", "history_payload", "trades_payload", "walk", "search",
           "span_bounds", "SPANS", "WEB_DIR"]
