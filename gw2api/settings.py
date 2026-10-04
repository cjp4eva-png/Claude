"""Configuration from a file, not constants in the source.

One table of :class:`Option` rows below is the single source of truth for every
setting.  It drives three things that would otherwise drift apart:

* validation, including the human-readable error when a setting is misspelled
  or the wrong type,
* ``config.example.json``,
* the settings table in the README.

The API key never appears in source code.  It is read from the config file, an
environment variable, or a file containing just the key - and it is redacted to
its last four characters anywhere it might be printed.
"""

from __future__ import annotations

import difflib
import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping

from .config import (
    CacheConfig,
    Config,
    KeyHealthConfig,
    RateLimitConfig,
    RetryConfig,
)
from .errors import ConfigError

#: What the CLI looks for when no path is given.
DEFAULT_CONFIG_FILENAME = "config.local.json"
EXAMPLE_CONFIG_FILENAME = "config.example.json"
#: Environment variable naming an alternative config file.
CONFIG_PATH_ENV = "GW2_CONFIG"
#: Default environment variable holding the key itself.
DEFAULT_KEY_ENV = "GW2_API_KEY"
#: Where everything this program writes goes by default.  Deliberately *not*
#: next to the settings file: the operator asked for that, and it keeps the
#: program's output out of whatever folder the config happens to live in.
#: ``%UserProfile%`` is expanded at load time; see :func:`expand_path`.
#:
#: Why the user profile and not ``%LocalAppData%``: on the operator's machine
#: the tooling that builds and runs Compass executes inside a sandbox that
#: redirects writes under AppData to a private copy of the disk, so files
#: written there are invisible outside it.  ``C:\Users\<you>\GW2Compass`` is
#: not redirected, is visible in Explorer, and is still Compass-specific and
#: shared with nothing else - which is what the scope spec actually requires.
DEFAULT_DATA_ROOT = "%UserProfile%/GW2Compass"
DEFAULT_ARCHIVE_DIR = f"{DEFAULT_DATA_ROOT}/archive"
DEFAULT_GAP_DATABASE = f"{DEFAULT_ARCHIVE_DIR}/gaps.sqlite"
DEFAULT_STATE_DIR = f"{DEFAULT_DATA_ROOT}/state"
DEFAULT_LOG_DIR = f"{DEFAULT_DATA_ROOT}/logs"
#: The reference store (curated and static datasets) and the config folder,
#: laid out as the external-data-layer spec §2.2 asks.
DEFAULT_REFERENCE_DIR = f"{DEFAULT_DATA_ROOT}/reference"
#: Where the map keeps ArenaNet's tiles.  Its own setting rather than a folder
#: inside whatever ``reference.directory`` happens to be: a window pointed at
#: another PC's reference data for the sake of real data would otherwise write
#: its tiles into that PC's store, and twice it did (block 8, section 8).  The
#: default is the same folder as before, so a PC that produces its own reference
#: data changes nothing.
DEFAULT_TILES_DIR = f"{DEFAULT_REFERENCE_DIR}/tiles"
DEFAULT_CONFIG_DIR = f"{DEFAULT_DATA_ROOT}/config"
DEFAULT_WATCHLIST_FILE = f"{DEFAULT_CONFIG_DIR}/watchlist.json"
#: How many levels of each side of a book are recorded (block 18, sections 1 and
#: 2): twice the deepest walk Compass's own readers make on his data, rounded up
#: to the next ten, never under 20 and never over 200.  Measured by
#: tools/measure_book_walk.py; its words say when and what set it.
DEFAULT_BOOK_LEVELS = 200
#: His decision of 24 September 2026: "14 days is fine" (block 18, section 4).
DEFAULT_RAW_DAYS = 14
BOOK_LEVELS_MEASURED = ("Measured 2026-09-24 on his own books with tools/measure_book_walk.py: the deepest walk "
                        "was 265 levels, buying 935 Reclaimed Torch for Astralaria; twice that is 530, past the "
                        "cap of 200 - so 200.")
#: How many rows one answer of the phone's door carries - a page (block 42, section 3; THE list item 190): the most
#: trade rows that fit one answer with room, measured on his own trades by tools/measure_rows_per_answer.py; its words
#: say when and what set it.  door.rows_per_answer overrides it.
DEFAULT_ROWS_PER_ANSWER = 500
ROWS_PER_ANSWER_MEASURED = ("Measured 2026-10-02 on a copy of his own trades with tools/measure_rows_per_answer.py: "
                            "28,647 buys over 730 days, every page of the walk serialised as the protocol does - a "
                            "page of 500 rows is at most 52,244 characters a copy (the first page 43,254, about 81 "
                            "a row), under 54,000, the protocol's 60,000 a copy less 10% room; 550 rows came to "
                            "55,111 - so 500.  Twice over, as an answer travels: 104,488 of the client's 150,000.")
#: Where the hand-obtained files (Mystic Crafting DB, wardrobe JSON, event
#: schedule) live.  The operator keeps them on the NAS; note the space.
DEFAULT_LOCAL_FILES_DIR = "N:/GW2 Compass"
#: Where the recorder's raw order books and prices go once they are more than
#: seven days old: the same drive and path form as the hand-obtained files, which
#: the scheduled tasks already read.
DEFAULT_NAS_ARCHIVE_DIR = "N:/GW2 Compass/archive/market"
#: Where the programs that produce data keep a mirror of what a window on another
#: PC needs.  Empty turns publishing off.
DEFAULT_PUBLISHED_DIR = "N:/GW2 Compass/published"
#: Where the recorder keeps, for ever, every record Compass cannot make again (block 34, section 12): the NAS
#: archive - named by the settings, or none (block 36, section 5; the check of cef1e4f, Finding 15; his 56): a
#: settings file that named no folder pointed the keeper at his real archive on the NAS.  The example settings
#: file shows DEDICATED-PC's line; the default is no keeper.
KEEPER_DIR_ON_DEDICATED_PC = "N:/GW2 Compass/archive"
#: On a PC that only views: where the window keeps its copy of what it reads from
#: the mirror, on its own disk.  Empty reads the mirror directly.
DEFAULT_LOCAL_COPY_DIR = f"{DEFAULT_DATA_ROOT}/copy"

#: Reference-data sources the data layer knows how to load.  The per-source
#: maps under ``reference.*`` are validated against this list, and a test
#: asserts that ``compass.sources`` registers exactly these names.
KNOWN_REFERENCE_SOURCES: tuple[str, ...] = (
    "mysticcrafting", "estreya", "wardrobe", "wiki-drop-rates", "wiki-salvage-rates",
    "wiki-requirements", "wiki-acquisition", "wiki-promotions", "wiki-events", "wiki-spots",
    "wiki-metas", "wiki-unlocks", "wiki-ranks", "wiki-achievement-parts",
    "legendaries", "blacklion-odds", "gemstore", "gemstore-catalogue", "wiki-gemstore-history",
    "peu-research",
    "map-icons", "maps-without-tiles", "snowcrows-rotations",
    # The three other build sites, read once at a game update (block 49): their builds offered beside Snow Crows'.
    "metabattle-rotations", "guildjen-rotations", "aw2-rotations",
    # The route over known ground (block 44, section 2): his own marker packs, read from Blish's folders, and the
    # walked network built from them - local files, never a download.
    "blish-packs", "routes",
)
#: Sources Compass no longer loads: the refresh job's weekly gw2app-psna pull went in block 40 (section 5; the
#: agents come from the wiki's own table on disk and the game's map data), and gw2efficiency's commerce blacklist in
#: block 43 (section 5: its package and repository are gone; the copy of 10 September stays on disk and is read).  A
#: settings file that still names one - in reference.web_sources, reference.urls or a per-source map - is read as
#: before and the name passed over, never refused: a file copied from an older example must not stop a program at
#: its next start.
RETIRED_REFERENCE_SOURCES: tuple[str, ...] = ("gw2app-psna", "gw2efficiency-blacklist")
#: The sources above that are downloaded from websites; ``reference.web_sources``
#: says which of them to load.  Everything else in the list is copied from the
#: hand-obtained files folder.
WEB_REFERENCE_SOURCES: tuple[str, ...] = (
    "estreya", "wardrobe", "wiki-drop-rates", "wiki-salvage-rates", "wiki-requirements", "wiki-acquisition",
    "wiki-promotions", "wiki-events", "wiki-spots", "wiki-metas", "wiki-unlocks",
    "wiki-ranks", "wiki-achievement-parts",
    "legendaries", "blacklion-odds", "gemstore", "gemstore-catalogue", "wiki-gemstore-history",
    "peu-research", "map-icons", "maps-without-tiles",
    "metabattle-rotations", "guildjen-rotations", "aw2-rotations",
    "snowcrows-rotations",
)
#: Black Box's combined drop archive, as it is published to the NAS.  Compass
#: reads it and never writes it; see compass/blackbox.py for why this copy and
#: not the one under %LocalAppData%.
DEFAULT_DROP_ARCHIVE = r"\\192.168.1.88\NAZ\GW2BlackBox-rebuild\archives\DEDICATED-PC\archive.db"
#: Where GW2 Black Box keeps the archive it is writing right now, on the machine
#: it is running on.  Where this file exists, the Drops tab reads this PC's own
#: rows from it as they land (block 10, section 9); where it does not, nothing
#: changes and the combined copy above is the whole feed.
DEFAULT_LIVE_DROP_ARCHIVE = r"%LocalAppData%\BlackBoxArchive\archive.db"
DEFAULT_DROP_BACKUPS = r"\\192.168.1.88\NAZ\GW2BlackBox-rebuild\archives"
DEFAULT_USER_AGENT = "GW2Compass/0.1 (+https://github.com/cjp4eva-png/Claude)"
DEFAULT_WIKI_API_URL = "https://wiki.guildwars2.com/api.php"
#: ArenaNet datasets the reference store can load.  Build-triggered rather than
#: calendar-triggered, so they have no cadence entry; ``reference.arenanet_sources``
#: says which of them to load at all.
ARENANET_REFERENCE_SOURCES: tuple[str, ...] = (
    "api-items",
    "api-recipes",
    "api-skins",
    "api-minis",
    "api-achievements",
    "api-achievement-categories",
    "api-achievement-groups",
    "api-currencies",
    "api-continents",
    "api-maps",
    "api-professions",
    "api-specializations",
    "api-traits",
    "api-skills",
    "api-masteries",
    "api-itemstats",
    "api-materials",
    "api-legendaryarmory",
    "api-quests",
    "api-stories",
    "api-story-seasons",
    "api-dailycrafting",
    "api-mapchests",
    "api-worldbosses",
    "api-dungeons",
    "api-raids",
    "api-wizardsvault-listings",
    "api-wizardsvault-objectives",
    "api-wizardsvault",
    "api-worlds",
    "api-outfits",
    "api-gliders",
    "api-mailcarriers",
    "api-finishers",
    "api-novelties",
    "api-emotes",
    "api-jadebots",
    "api-skiffs",
    "api-mount-skins",
    "api-mount-types",
    "api-colors",
    "api-titles",
    "api-pvp-heroes",
    "api-home-cats",
    "api-home-nodes",
    "api-homestead-decorations",
    "api-homestead-glyphs",
    # The revenant's legends (block 43, section 3): a revenant build page writes its bar as two legends.
    "api-legends",
)


def expand_path(text: str, env: Mapping[str, str] | None = None) -> str:
    """Expand ``%UserProfile%``-style and ``$VAR`` references and ``~``.

    Variables are looked up case-insensitively so the default works however
    Windows happens to spell them.  Off Windows, where ``%UserProfile%`` and
    ``%LocalAppData%`` do not exist, they fall back to the home folder and
    ``~/.local/share`` so the defaults still resolve to a sensible per-user
    folder instead of being left as a literal ``%UserProfile%`` directory name.
    """
    if not text.strip():
        # "off" stays off: Path("").expanduser() is ".", which would make the mirror
        # the folder the program happens to be running in.
        return ""
    env = os.environ if env is None else env
    lowered = {k.lower(): v for k, v in env.items()}

    out = []
    i = 0
    while i < len(text):
        ch = text[i]
        if ch == "%":
            end = text.find("%", i + 1)
            if end > i + 1:
                name = text[i + 1:end]
                value = lowered.get(name.lower())
                if value is None and name.lower() == "userprofile":
                    value = str(Path.home())
                if value is None and name.lower() == "localappdata":
                    value = str(Path.home() / ".local" / "share")
                if value is not None:
                    out.append(value)
                    i = end + 1
                    continue
        out.append(ch)
        i += 1
    expanded = "".join(out)
    if "$" in expanded:
        expanded = os.path.expandvars(expanded)
    return str(Path(expanded).expanduser())


class SettingsError(ConfigError):
    """A configuration problem, phrased for the person who has to fix it.

    Every instance carries a ``problem`` (what is wrong) and a ``remedy`` (what
    to do about it), because a stack trace is not an instruction.
    """

    def __init__(self, problem: str, remedy: str = "", *, path: str | os.PathLike[str] | None = None) -> None:
        self.problem = problem
        self.remedy = remedy
        self.path = str(path) if path else None
        message = problem if not remedy else f"{problem}\n\nWhat to do: {remedy}"
        super().__init__(message)


# --------------------------------------------------------------------------- #
# The option table                                                            #
# --------------------------------------------------------------------------- #

# Phrased so they read correctly inside "the setting X must be ...".
TEXT = "some text"
TEXT_OR_NULL = "some text, or left empty"
WHOLE = "a whole number"
WHOLE_OR_NULL = "a whole number, or left empty"
NUMBER = "a number"
YESNO = "true or false"
YESNO_OR_NULL = "true or false, or left empty"
TEXT_LIST = "a list of text in [square brackets]"
NUMBER_LIST = "a list of whole numbers in [square brackets]"
RESERVE_MAP = "a group of reserves, one per kind of job"
SOURCE_NUMBER_MAP = "a group of numbers, one per data source"
SOURCE_YESNO_MAP = "a group of true/false values, one per data source"
SOURCE_TEXT_MAP = "a group of web addresses, one per data source"
CURRENCY_NUMBER_MAP = "a group of numbers, one per currency name (copper per unit)"


@dataclass(frozen=True)
class Option:
    """One setting: where it lives, what it accepts, and what changing it does."""

    path: str
    kind: str
    default: Any
    description: str

    @property
    def section(self) -> str:
        return self.path.split(".")[0] if "." in self.path else ""

    @property
    def name(self) -> str:
        return self.path.split(".")[-1]


OPTIONS: tuple[Option, ...] = (
    Option("api_key", TEXT_OR_NULL, None,
           "Your Guild Wars 2 API key. Leave it out and the key is read from the "
           "environment variable named by api_key_env instead."),
    Option("api_key_env", TEXT, DEFAULT_KEY_ENV,
           "Name of the environment variable to read the key from when api_key is not set."),
    Option("api_key_file", TEXT_OR_NULL, None,
           "Path to a file containing only the key, if you would rather keep it "
           "outside this config file entirely."),
    Option("features", TEXT_LIST, ["account_sync"],
           "Which features you intend to use. At startup the key is checked against "
           "the permissions these need, so a missing permission is reported "
           "immediately instead of failing hours later."),

    Option("api.schema_version", TEXT, Config().schema_version,
           "The API schema version to pin. Do not lower this below 2022-03-23: "
           "older versions silently hide every recipe that uses a currency "
           "ingredient. Changing it means newly stored data is not directly "
           "comparable with older data."),
    Option("api.base_url", TEXT, "https://api.guildwars2.com",
           "The web address of the Guild Wars 2 API. There is no reason to change "
           "this unless ArenaNet moves it or you are testing against a stand-in server."),
    Option("api.language", TEXT_OR_NULL, None,
           "Language for names and descriptions (en, de, fr, es, zh). "
           "Leave empty for the API default."),
    Option("api.timeout_seconds", NUMBER, 30,
           "How long to wait for a single request before treating it as a timeout "
           "and retrying. Raise it on a slow connection."),

    Option("rate_limit.burst", WHOLE, 300,
           "How many requests can be made back-to-back before throttling begins. "
           "300 is the published limit; lowering it is polite, raising it will "
           "get you rate limited."),
    Option("rate_limit.refill_per_second", NUMBER, 5,
           "How many requests per second are allowed once the burst above is used "
           "up. 5 is the published limit; going higher will get you rate limited."),
    Option("rate_limit.max_wait_seconds", NUMBER, 300,
           "How long a job will queue for a free request slot before giving up "
           "and recording a gap."),
    Option("rate_limit.reserves", RESERVE_MAP,
           {"interactive": 0, "account_sync": 30, "market_sweep": 60, "backfill": 120},
           "How many requests each kind of job must leave unspent for more "
           "important jobs. Raising a number makes that job yield sooner; "
           "interactive should stay at 0 so your own questions never queue."),

    Option("retry.max_attempts", WHOLE, 5,
           "How many times a failing request is tried before it is recorded as a gap."),
    Option("retry.first_delay_seconds", NUMBER, 1,
           "How long to wait before trying a failed request again. Each further "
           "retry waits longer, up to max_delay_seconds."),
    Option("retry.delay_multiplier", NUMBER, 2,
           "How much longer each retry waits than the one before (2 gives 1s, 2s, 4s, 8s...)."),
    Option("retry.max_delay_seconds", NUMBER, 16,
           "The longest wait between retries, however many times a request has "
           "already failed."),
    Option("retry.jitter", YESNO, True,
           "Adds a little randomness to retry timing so several jobs do not all "
           "retry at the same instant. Turn it off only when reproducing a problem."),

    Option("key_health.failures_before_failed", WHOLE, 3,
           "How many consecutive failures it takes before the key is considered "
           "dead rather than merely flaky."),
    Option("key_health.window_minutes", NUMBER, 15,
           "Those failures must also be spread over at least this long. Together "
           "these two stop a brief outage from retiring a perfectly good key."),
    Option("key_health.recheck_after_seconds", NUMBER, 60,
           "How long to wait before re-testing a key that has started failing."),

    Option("cache.build_poll_seconds", NUMBER, 60,
           "How often to ask which game build is live. A new build is what makes "
           "stored item and recipe data suspect, so this is checked regularly."),
    Option("cache.transactions_cache_seconds", NUMBER, 300,
           "The trading post history endpoint is cached by ArenaNet for five "
           "minutes; asking more often spends requests for identical data."),
    Option("cache.disabled_reprobe_days", NUMBER, 7,
           "How often to re-test endpoints that ArenaNet has switched off."),
    Option("cache.enabled", YESNO, True,
           "Whether to reuse item and recipe data between runs. Turning this off "
           "makes everything slower and spends far more requests."),

    Option("sweep.interval_minutes", NUMBER, 5,
           "How long to wait between price sweeps when running continuously."),
    Option("sweep.endpoints", TEXT_LIST, ["commerce/prices"],
           "Which endpoints each sweep collects. commerce/listings is much heavier "
           "per item - use a watchlist if you add it."),
    Option("sweep.watchlist", NUMBER_LIST, [],
           "Item ids to sweep. Leave empty to sweep every tradable item "
           "(about 27,000 items, roughly 135 requests, under a minute)."),
    Option("sweep.ids_per_request", WHOLE, 200,
           "How many ids go in one request. 200 is the API maximum and there is "
           "no reason to lower it."),
    Option("sweep.resume_interrupted", YESNO, True,
           "If a sweep is interrupted, continue it on the next run instead of "
           "starting over."),

    Option("storage.directory", TEXT, DEFAULT_ARCHIVE_DIR,
           "Folder where collected data is written, as one file per sweep. "
           "%UserProfile% is filled in automatically (on Windows it is "
           "C:/Users/<you>). Forward slashes are fine in a path. "
           "Point this at a drive with room to grow if you sweep the whole market."),
    Option("storage.gap_database", TEXT, DEFAULT_GAP_DATABASE,
           "File recording every hole in the data - what was missing, when, and why."),
    Option("storage.state_directory", TEXT, DEFAULT_STATE_DIR,
           "Folder holding progress and health files. Deleting these loses the "
           "ability to resume an interrupted sweep, nothing more."),
    Option("storage.nas_directory", TEXT, DEFAULT_NAS_ARCHIVE_DIR,
           "Only while storage.raw_days is empty: where the market recorder moves its raw "
           "order books and prices (listings, "
           "listings-watch, prices) once a day folder is more than seven days old. Every "
           "file is copied and its size and hash checked before the folder on this PC is "
           "removed; while this folder cannot be reached nothing is removed. The price "
           "series, the gap database and the account files stay on this PC."),
    Option("storage.published_directory", TEXT_OR_NULL, DEFAULT_PUBLISHED_DIR,
           "Where the market recorder, the gw2.app puller and the refresh job keep a mirror "
           "of what a Compass window on another PC needs: the reference data, the newest "
           "snapshots, the price series, the position and their health. Only changed files "
           "are copied, each one whole. Empty turns publishing off. On a PC that only views "
           "(no recorder, puller or refresh job), point this at the same folder and point "
           "storage.directory and reference.directory inside it: the window then reads "
           "everything from there and writes nothing of the other PC's."),
    Option("storage.keeper_directory", TEXT_OR_NULL, None,
           "Where the market recorder keeps, for ever, every record Compass cannot make again: the positions "
           "and the other PCs' tracks, the game's sessions, the drop record, the karma record, his trails, "
           "projects and Command Center files, and what he wears and holds, the gem exchange and his trades. "
           "Each file is copied when it changed, whole, and checked (its size and sha256) after; nothing there "
           "is ever removed or made shorter. Not named, or empty: no keeper - nothing is kept on the NAS, and "
           "the recorder, the health window and 'check' say so. DEDICATED-PC's names N:/GW2 Compass/archive."),
    Option("storage.raw_days", WHOLE_OR_NULL, DEFAULT_RAW_DAYS,
           "How many days of raw order books and prices (listings, listings-watch, prices) "
           "the market recorder keeps on this PC. Every hour, between sweeps, each whole day "
           "folder more than this many days old is removed - a listings day only once the "
           "fold has folded every book in it, a prices day once the price series has. The "
           "price series, the index, holdings, account, transactions and exchange stay for "
           "ever; nothing moves to the NAS while this is set and nothing on the NAS is "
           "touched. What went is written to archive-diet.json in the state folder. Empty "
           "keeps every day and moves days older than seven to storage.nas_directory, as "
           "before 24 September 2026."),
    Option("storage.retention_days", WHOLE_OR_NULL, None,
           "How many days of collected data to keep. Empty means keep everything "
           "forever. Nothing is ever deleted automatically - see allow_delete."),
    Option("storage.allow_delete", YESNO, False,
           "Must be turned on before the 'prune' command will delete anything. "
           "Left off, old data is only ever listed, never removed."),

    Option("logging.directory", TEXT, DEFAULT_LOG_DIR,
           "Folder where log files are written. This is the first place to look "
           "when something has gone wrong overnight."),
    Option("logging.level", TEXT, "INFO",
           "How much detail to log: DEBUG, INFO, WARNING or ERROR. INFO records "
           "every request; WARNING records only problems."),
    Option("logging.console", YESNO, True,
           "Also print log lines to the screen while running. Turn this off when "
           "running in the background; the log file still records everything."),
    Option("logging.max_file_size_mb", NUMBER, 5,
           "How large one log file grows before a fresh one is started. Older "
           "files are kept according to keep_files below."),
    Option("logging.keep_files", WHOLE, 7,
           "How many older log files to keep before the oldest is discarded. "
           "Seven files of five megabytes covers a normal week."),
    Option("logging.log_response_bodies", YESNO, False,
           "Log the full contents of every response. Off by default: the files "
           "are enormous and can contain your account data."),

    Option("drops.archive_path", TEXT, DEFAULT_DROP_ARCHIVE,
           "GW2 Black Box's drop archive, which Compass reads and never writes. "
           "The default is the combined copy Black Box publishes to the NAS, which "
           "is a few hours behind; point this at the archive on the computer you "
           "play on and the drop feed becomes live."),
    Option("drops.live_archive_path", TEXT, DEFAULT_LIVE_DROP_ARCHIVE,
           "GW2 Black Box's live archive on this computer - the file it is writing as "
           "you play. Where it exists, the Drops tab shows this computer's own drops "
           "from it within a few seconds, and everything other computers recorded from "
           "the combined copy above. Read, never written."),
    Option("drops.backups_directory", TEXT, DEFAULT_DROP_BACKUPS,
           "The NAS folder GW2 Black Box backs each computer's archive up into, one "
           "folder per computer. The health window reads it to say when each computer "
           "last backed its drops up. Read, never written."),

    Option("reference.directory", TEXT, DEFAULT_REFERENCE_DIR,
           "Folder holding the local copy of every reference dataset (vendors, "
           "Mystic Forge recipes, unlock pools, event schedules) plus the manifest "
           "that records which version of each is loaded and when. Replaceable: if "
           "it were deleted, a refresh rebuilds it."),
    Option("reference.tiles_directory", TEXT, DEFAULT_TILES_DIR,
           "Folder holding the map tiles fetched from ArenaNet's tile service, and the "
           "note of which zoom each floor is really drawn at. Its own setting, not a "
           "folder inside reference.directory: a window whose reference.directory points "
           "at another PC's data must not write its tiles into that PC's store. Set it "
           "somewhere of this PC's own whenever reference.directory is not this PC's own. "
           "Replaceable: if it were deleted, the map fetches the tiles again."),
    Option("reference.local_files_directory", TEXT, DEFAULT_LOCAL_FILES_DIR,
           "Folder holding the files you obtained by hand - the Mystic Crafting "
           "database, the wardrobe unlock file and the event schedule. A refresh "
           "copies them from here. If the folder is unreachable (the NAS is off), "
           "the copies already loaded keep serving and the manifest marks them stale."),
    Option("reference.cadence_days", SOURCE_NUMBER_MAP, {},
           "How many days between automatic refreshes of each data source, for any source "
           "you want to differ from the built-in clock. Leave it out and every source uses "
           "its own: the gem store daily, the Pact agents and the Black Lion odds weekly, "
           "the wardrobe and the drop-rate research monthly, the ArenaNet datasets when the "
           "game build changes. 0 means a source is only refreshed by 'refresh --force'."),
    Option("reference.auto_adopt", SOURCE_YESNO_MAP, {},
           "Whether a changed dataset is put into use automatically, for any source you want "
           "to differ from the built-in answer. Leave it out and every source adopts itself "
           "under its data contract and its golden questions. Set one to false and its new "
           "copy is held aside as 'needs review' until you run 'adopt' - which under an "
           "automatic refresh means it is never put into use at all."),
    Option("reference.web_sources", TEXT_LIST, list(WEB_REFERENCE_SOURCES),
           "Which datasets to download from websites and the wiki. Leave it out to load every "
           "one, including any added later; list them to pin the set, and then a name added to "
           "the code will not load until you add it here too."),
    Option("market.gw2app_enabled", YESNO, True,
           "Run the gw2.app puller: its own program, a slow background queue that copies each item's "
           "acquisition and use page from gw2.app into reference/gw2app, once, and again after each game "
           "update. false: that program pulls nothing and the health window says \"switched off in the "
           "settings\"; it still keeps the refresh job running. No price history comes from gw2.app: an "
           "item's prices over time are Compass's own history store and the recorder's series."),
    Option("market.gw2app_rate_per_second", NUMBER, 1.5,
           "How many requests a second the gw2.app puller may make. The site is one person's "
           "project: keep this between 1 and 2. It backs off on its own when the site says so."),
    Option("window.browser", TEXT_OR_NULL, None,
           "Leave empty to open the Compass window through the Windows web engine (the "
           "WebView2 runtime, which Windows keeps updated on its own; the Edge browser is not "
           "needed). To use an installed browser in app mode instead, put its full path here, "
           "for example C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe."),
    Option("window.position_port", NUMBER, 41327,
           "Compass's own position port (block 16): the window on the PC you play on sends the "
           "game's position there once a second while the game runs, and the recorder listens on it "
           "beside Black Box's 41326. The same number on both PCs."),
    Option("window.position_send_to", TEXT, "255.255.255.255",
           "Where the window sends the game's position: the home network's broadcast address, as "
           "Black Box does, or the recording PC's name or address."),
    Option("window.port", NUMBER, 0,
           "The port the local server listens on, on this computer only (127.0.0.1). 0 lets "
           "Windows pick a free one each time; set a number if you want the address to stay "
           "the same."),
    Option("drf.token", TEXT_OR_NULL, None,
           "Your DRF token (drf.rs, the page that shows your own live feed). With it, the "
           "recorder and the window on the PC you play on listen to your drops themselves "
           "(block 17). Leave it empty and Compass does not listen: the health window says "
           "so, and looks again every 30 seconds. Never logged, never printed."),
    Option("viewer.local_copy_directory", TEXT_OR_NULL, DEFAULT_LOCAL_COPY_DIR,
           "On a PC that only views what another PC publishes (storage.published_directory and "
           "reference.directory point at the mirror): a copy, on this PC's own disk, of exactly what "
           "the window reads from the mirror - the reference data, the gw2.app bundles, the newest "
           "snapshots, the price series, the health files - and the window reads only the copy. It "
           "is refreshed from the NAS once a minute, only where something was published since, and "
           "stays about 1.1 GB: a snapshot leaves it when a newer one takes its place. Empty turns it "
           "off and the window reads the mirror on the NAS directly, which is much slower. Not used "
           "on a PC that records."),
    Option("karma.addon_directory", TEXT_OR_NULL, None,
           "The folder the karma add-on (arcdps_karma.dll) writes its day files in, on the PC you play "
           "on. Leave it empty and the window finds it the way the add-on does: Guild Wars 2\\addons\\karma "
           "under your Documents folder. The window copies each new line to the NAS once a minute, and "
           "DEDICATED-PC keeps them in the karma record for the Diminishing returns tab. Read, never "
           "written."),
    Option("karma.arcdps_ini", TEXT_OR_NULL, None,
           "ArcDPS's own settings file on the PC you play on, whose creature list decides which fights it "
           "saves a log of. Leave it empty for the game's usual place: C:\\Program Files\\Guild Wars "
           "2\\addons\\arcdps\\arcdps.ini. When the game closes, the window adds to that list every creature "
           "you killed that day and ArcDPS does not know yet (see add_new_creatures)."),
    Option("karma.add_new_creatures", YESNO_OR_NULL, None,
           "Whether the window adds the creatures you killed that day to ArcDPS's list when the game "
           "closes - never while it runs, a backup kept (the newest two), the file read back after the "
           "write. Leave it empty: on where you play (a PC that views), off on DEDICATED-PC. false turns "
           "it off; true turns it on."),
    Option("door.rows_per_answer", WHOLE, DEFAULT_ROWS_PER_ANSWER,
           "How many rows one answer of the phone's door carries at most - a page. Every question takes "
           "'start' and 'rows' to read the rest page by page, and an answer that leaves rows out always says "
           "so, for example: 'Rows 1 to 500 of 1,234; ask again with start=501 for the next.' Totals are always worked "
           "out over every row, never a page. The default is the most trade rows that fit one answer the "
           "phone's assistant takes, measured on your own trades; a smaller number gives shorter answers, a "
           "larger one is still cut to fit (and the answer says so)."),
    Option("graph.currency_values", CURRENCY_NUMBER_MAP, {},
           "Manual gold values for wallet currencies, in copper per unit, by currency name "
           "(for example {\"Karma\": 0.02}). Overrides the rate the program derives from the "
           "vendors; nothing is pre-filled, so a currency with no derived rate and no entry here "
           "stays unknown rather than being guessed."),
    Option("reference.urls", SOURCE_TEXT_MAP,
           {"estreya": "https://files.estreya.de/blish-hud/event-table/v1/events.json",
            "wardrobe": "https://immortius.xyz/wardrobe-unlock-analyser/data/content.json",
            "blacklion-odds": "https://help.guildwars2.com/hc/en-us/articles/26106005230611-Disclosure-of-Odds",
            "gemstore-catalogue": "https://www.thatshaman.com/tools/gemstore/gemstore.json"},
           "Where each downloaded dataset comes from. Change one only if the site moves. "
           "Set one to an empty string to stop downloading it; a copy in the hand-obtained "
           "files folder is then used instead, if there is one."),
    Option("reference.wiki_api_url", TEXT, DEFAULT_WIKI_API_URL,
           "The Guild Wars 2 wiki's API address, used for drop rates, salvage rates and "
           "the gem store listing. There is no reason to change this."),
    Option("reference.throttle_seconds", NUMBER, 1,
           "The minimum gap between two requests to the same website. One second is "
           "polite for the wiki; lowering it gains nothing and risks being blocked."),
    Option("reference.http_timeout_seconds", NUMBER, 60,
           "How long to wait for a website to answer one request before giving up on "
           "that attempt. Downloads are retried a few times before failing."),
    Option("reference.user_agent", TEXT, DEFAULT_USER_AGENT,
           "How this program introduces itself to websites. The wiki asks for a real, "
           "identifiable name here rather than a browser's."),
    Option("reference.arenanet_sources", TEXT_LIST, list(ARENANET_REFERENCE_SOURCES),
           "Which datasets to load from the Guild Wars 2 API itself (items, recipes, skins, "
           "maps and so on). They refresh when the game build changes, not on a calendar. "
           "Leave it out to load every one, including any added later; list them to pin the "
           "set, and then a dataset added to the code will not load until you add it here too."),
    Option("reference.refresh_interval_minutes", NUMBER, 60,
           "How often the refresh job wakes to ask whether the game has updated and whether "
           "any source is overdue. One request an hour answers the first question; the second "
           "costs nothing. Lower it and you ask the same question more often for the same answer."),
    Option("reference.refresh_requests_per_second", NUMBER, 1.5,
           "How fast the refresh job may ask the Guild Wars 2 API, in requests a second. Well "
           "under the recorder's five, on purpose: whatever the job is loading, the five-minute "
           "price sweep must never find the budget empty when it starts."),
    Option("reference.check_contracts", YESNO, True,
           "Refuse to adopt a dataset that does not satisfy its data contract, or that no longer "
           "answers the golden questions written about it. The contract counts what must be "
           "present; the questions ask what it is for, because a count can hold while the answer "
           "quietly changes. On by default and meant to stay on - with the refresh running by "
           "itself, these two are the only things standing between a bad pull and the plans. "
           "Turn it off only to load a deliberately small dataset, as the tests do."),
    Option("reference.collapse_threshold", NUMBER, 0.8,
           "A refreshed dataset whose record counts fall below this fraction of the "
           "copy already loaded is rejected as broken instead of adopted. 0.8 means "
           "a drop of more than a fifth is treated as a failure, not an update."),

    Option("market.prices_interval_minutes", NUMBER, 5,
           "How often to snapshot the best buy and sell price of every tradable item "
           "(about 27,000 items, 135 requests). Five minutes is comfortable within the "
           "rate limit; going below two starts to crowd out the other jobs."),
    Option("market.listings_interval_minutes", NUMBER, 60,
           "How often to snapshot the full order book (every buy and sell tier) of every "
           "tradable item. Heavier per item than prices, and the biggest use of disk. "
           "Hourly was chosen so a year fits comfortably on the NAS; check "
           "'python -m compass market status' after a week and adjust."),
    Option("market.watchlist_interval_minutes", NUMBER, 5,
           "How often to snapshot the full order book for the fast lane: the watchlist "
           "plus everything the account currently holds. These go first whenever the "
           "rate-limit budget is contested."),
    Option("market.book_levels", WHOLE_OR_NULL, DEFAULT_BOOK_LEVELS,
           "How many price levels of each side of an order book are recorded, best price "
           "first (both lanes, the hourly full book and the five-minute one). What lies deeper "
           "is kept as a count - how many more levels and how many units - and a screen whose "
           "walk reaches that edge says so. Empty (or 0) keeps every level, as before. "
           + BOOK_LEVELS_MEASURED),
    Option("market.holdings_interval_minutes", NUMBER, 10,
           "How often to read what the account holds - material storage, the bank, the "
           "shared slots, every character's bags - and the wallet, in minutes. These move "
           "with every hour he plays, and a plan built on a half-hour-old bank offers to "
           "buy things he is already carrying. The game's API updates bags and the bank "
           "about every five minutes, so reading more often than that spends requests for "
           "identical data. Needs a key with the account, inventories, characters and wallet "
           "permissions; without one, the watchlist is the manual list only."),
    Option("market.account_interval_minutes", NUMBER, 30,
           "How often to read what the account has unlocked, trained and finished - story "
           "progress, hero points, masteries, achievements and collections, known recipes, "
           "the Legendary Armory - in minutes. These move a few times a week, and story and "
           "hero points cost two requests per character, so they are read on their own "
           "slower cycle rather than with the holdings."),
    Option("market.transactions_interval_minutes", NUMBER, 6,
           "How often to read your own trading-post activity: completed buys and sells "
           "(the API only keeps 90 days of these, so they are recorded from day one), open "
           "orders, and the delivery box. The server refreshes these every five minutes, so "
           "six means every fetch lands after a refresh and none is wasted; below five "
           "changes nothing. Needs the tradingpost permission."),
    Option("market.record_transactions", YESNO, True,
           "Whether to record your own trading-post transactions at all. They are what the "
           "cost basis on the item screen is built from; without them it stays empty."),
    Option("market.record_holdings", YESNO, True,
           "Whether to read and snapshot holdings at all. Turn off only if you never "
           "want the recorder touching account data."),
    Option("market.compress", YESNO, True,
           "Compress each finished snapshot (gzip). Roughly a tenth of the size; the "
           "cost is a moment of CPU when a sweep ends. There is no reason to turn it off."),
    Option("market.watchlist_file", TEXT, DEFAULT_WATCHLIST_FILE,
           "The file holding the items you added to the watchlist by hand. Edit it "
           "with 'python -m compass watch add' and 'watch remove' rather than directly."),
)

OPTIONS_BY_PATH: Mapping[str, Option] = {o.path: o for o in OPTIONS}
SECTIONS: tuple[str, ...] = tuple(dict.fromkeys(o.section for o in OPTIONS if o.section))
VALID_LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")


# --------------------------------------------------------------------------- #
# Validation                                                                  #
# --------------------------------------------------------------------------- #

def _is_whole(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _describe(value: Any) -> str:
    if isinstance(value, str):
        return f'"{value}"'
    if value is None:
        return "nothing"
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _check(option: Option, value: Any, source: str) -> Any:
    """Validate one setting, or raise a message the operator can act on."""
    kind = option.kind
    problem = f"{source}: the setting '{option.path}' must be {kind}, but it is {_describe(value)}."
    remedy = f"{option.description}"

    if kind == TEXT:
        if not isinstance(value, str) or not value.strip():
            raise SettingsError(problem, remedy, path=source)
        return value
    if kind == TEXT_OR_NULL:
        if value is None or (isinstance(value, str) and not value.strip()):
            return None
        if not isinstance(value, str):
            raise SettingsError(problem, remedy, path=source)
        return value
    if kind == WHOLE:
        if not _is_whole(value) or value < 0:
            raise SettingsError(problem, remedy, path=source)
        return value
    if kind == WHOLE_OR_NULL:
        if value is None:
            return None
        if not _is_whole(value) or value < 0:
            raise SettingsError(problem, remedy, path=source)
        return value
    if kind == NUMBER:
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
            raise SettingsError(problem, remedy, path=source)
        return float(value)
    if kind == YESNO_OR_NULL:
        if value is None:
            return None
        if not isinstance(value, bool):
            raise SettingsError(
                f"{source}: the setting '{option.path}' must be true or false, or left empty, "
                f"but it is {_describe(value)}.",
                remedy, path=source,
            )
        return value
    if kind == YESNO:
        if not isinstance(value, bool):
            raise SettingsError(
                f"{source}: the setting '{option.path}' must be true or false, "
                f"but it is {_describe(value)}.",
                remedy, path=source,
            )
        return value
    if kind == TEXT_LIST:
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            raise SettingsError(problem, remedy, path=source)
        return list(value)
    if kind == NUMBER_LIST:
        if not isinstance(value, list) or not all(_is_whole(v) for v in value):
            raise SettingsError(problem, remedy, path=source)
        return list(value)
    if kind == RESERVE_MAP:
        known = ("interactive", "account_sync", "market_sweep", "backfill")
        if not isinstance(value, dict):
            raise SettingsError(problem, remedy, path=source)
        for name, amount in value.items():
            if name not in known:
                raise SettingsError(
                    f"{source}: '{option.path}' has an entry called '{name}', which is not a "
                    f"kind of job. The kinds are: {', '.join(known)}.",
                    remedy, path=source,
                )
            if not _is_whole(amount) or amount < 0:
                raise SettingsError(
                    f"{source}: the reserve for '{name}' must be a whole number, "
                    f"but it is {_describe(amount)}.",
                    remedy, path=source,
                )
        merged = dict(OPTIONS_BY_PATH["rate_limit.reserves"].default)
        merged.update(value)
        return merged
    if kind in (SOURCE_NUMBER_MAP, SOURCE_YESNO_MAP):
        if not isinstance(value, dict):
            raise SettingsError(problem, remedy, path=source)
        value = {name: item for name, item in value.items() if name not in RETIRED_REFERENCE_SOURCES}
        for name, item in value.items():
            if name not in KNOWN_REFERENCE_SOURCES:
                raise SettingsError(
                    f"{source}: '{option.path}' has an entry called '{name}', which is not a "
                    f"data source. The sources are: {', '.join(KNOWN_REFERENCE_SOURCES)}.",
                    remedy, path=source,
                )
            if kind == SOURCE_NUMBER_MAP and (
                isinstance(item, bool) or not isinstance(item, (int, float)) or item < 0
            ):
                raise SettingsError(
                    f"{source}: the value for '{name}' in '{option.path}' must be a number, "
                    f"but it is {_describe(item)}.",
                    remedy, path=source,
                )
            if kind == SOURCE_YESNO_MAP and not isinstance(item, bool):
                raise SettingsError(
                    f"{source}: the value for '{name}' in '{option.path}' must be true or "
                    f"false, but it is {_describe(item)}.",
                    remedy, path=source,
                )
        merged = dict(option.default)
        merged.update(value)
        return merged
    if kind == CURRENCY_NUMBER_MAP:
        if not isinstance(value, dict):
            raise SettingsError(problem, remedy, path=source)
        for name, item in value.items():
            if not isinstance(name, str) or not name.strip():
                raise SettingsError(f"{source}: '{option.path}' has an entry with an empty name.", remedy, path=source)
            if isinstance(item, bool) or not isinstance(item, (int, float)) or item < 0:
                raise SettingsError(
                    f"{source}: the value for '{name}' in '{option.path}' must be a number of copper "
                    f"per unit, but it is {_describe(item)}.", remedy, path=source,
                )
        return {str(k): float(v) for k, v in value.items()}
    if kind == SOURCE_TEXT_MAP:
        if not isinstance(value, dict):
            raise SettingsError(problem, remedy, path=source)
        value = {name: item for name, item in value.items() if name not in RETIRED_REFERENCE_SOURCES}
        for name, item in value.items():
            if name not in KNOWN_REFERENCE_SOURCES:
                raise SettingsError(
                    f"{source}: '{option.path}' has an entry called '{name}', which is not a "
                    f"data source. The sources are: {', '.join(KNOWN_REFERENCE_SOURCES)}.",
                    remedy, path=source,
                )
            if item is not None and not isinstance(item, str):
                raise SettingsError(
                    f"{source}: the value for '{name}' in '{option.path}' must be a web address "
                    f"in quotes (or an empty string), but it is {_describe(item)}.",
                    remedy, path=source,
                )
        merged = dict(option.default)
        merged.update({k: ("" if v is None else v) for k, v in value.items()})
        return merged
    raise AssertionError(f"unhandled option kind {kind!r}")  # pragma: no cover


def _unknown_setting(name: str, valid: Iterable[str], source: str, where: str) -> SettingsError:
    valid = sorted(valid)
    suggestion = difflib.get_close_matches(name, valid, n=1, cutoff=0.6)
    hint = f" Did you mean '{suggestion[0]}'?" if suggestion else ""
    return SettingsError(
        f"{source}: '{name}' is not a setting{where}.{hint}",
        f"Remove it, or use one of: {', '.join(valid)}.",
        path=source,
    )


def _validate(raw: Mapping[str, Any], source: str) -> dict[str, Any]:
    """Turn the parsed file into validated values, defaults filled in."""
    top_level = {o.name for o in OPTIONS if not o.section}
    for name in raw:
        if name not in top_level and name not in SECTIONS:
            raise _unknown_setting(name, set(top_level) | set(SECTIONS), source, "")

    values: dict[str, Any] = {}
    for option in OPTIONS:
        if option.section:
            section = raw.get(option.section, {})
            if not isinstance(section, dict):
                raise SettingsError(
                    f"{source}: '{option.section}' must be a group of settings in "
                    f"{{ curly braces }}, but it is {_describe(section)}.",
                    f"See {EXAMPLE_CONFIG_FILENAME} for the expected shape.",
                    path=source,
                )
            present = option.name in section
            value = section.get(option.name, option.default)
        else:
            present = option.name in raw
            value = raw.get(option.name, option.default)
        values[option.path] = _check(option, value, source) if present else option.default

    for section_name in SECTIONS:
        section = raw.get(section_name, {})
        if isinstance(section, dict):
            valid = {o.name for o in OPTIONS if o.section == section_name}
            for name in section:
                if name not in valid:
                    raise _unknown_setting(name, valid, source, f" in the '{section_name}' group")

    level = str(values["logging.level"]).upper()
    if level not in VALID_LOG_LEVELS:
        raise SettingsError(
            f"{source}: logging.level is \"{values['logging.level']}\", which is not a "
            f"logging level.",
            f"Use one of: {', '.join(VALID_LOG_LEVELS)}.",
            path=source,
        )
    values["logging.level"] = level

    for name in values["reference.arenanet_sources"]:
        if name not in ARENANET_REFERENCE_SOURCES:
            raise _unknown_setting(
                name, ARENANET_REFERENCE_SOURCES, source, " in reference.arenanet_sources"
            )
    values["reference.web_sources"] = [name for name in values["reference.web_sources"]
                                       if name not in RETIRED_REFERENCE_SOURCES]
    for name in values["reference.web_sources"]:
        if name not in WEB_REFERENCE_SOURCES:
            raise _unknown_setting(name, WEB_REFERENCE_SOURCES, source, " in reference.web_sources")
    return values


# --------------------------------------------------------------------------- #
# Settings                                                                    #
# --------------------------------------------------------------------------- #

def redact(secret: str | None) -> str:
    """Anything a key might be printed into goes through here first."""
    if not secret:
        return "(not set)"
    tail = secret[-4:] if len(secret) >= 4 else ""
    return f"****{tail}"


@dataclass(frozen=True)
class LoggingSettings:
    directory: str = DEFAULT_LOG_DIR
    level: str = "INFO"
    console: bool = True
    max_file_size_mb: float = 5.0
    keep_files: int = 7
    log_response_bodies: bool = False


@dataclass(frozen=True)
class StorageSettings:
    directory: str = DEFAULT_ARCHIVE_DIR
    gap_database: str = DEFAULT_GAP_DATABASE
    state_directory: str = DEFAULT_STATE_DIR
    retention_days: int | None = None
    allow_delete: bool = False
    #: Days of raw books and prices kept on this PC (block 18, section 4); None keeps
    #: them all and the mover takes days older than seven to the NAS, as before.
    raw_days: int | None = DEFAULT_RAW_DAYS
    nas_directory: str = DEFAULT_NAS_ARCHIVE_DIR
    published_directory: str = DEFAULT_PUBLISHED_DIR
    #: The NAS archive the keeper writes (block 34, section 12); "" - the default since block 36 - turns it off.
    keeper_directory: str = ""


@dataclass(frozen=True)
class SweepSettings:
    interval_minutes: float = 5.0
    endpoints: tuple[str, ...] = ("commerce/prices",)
    watchlist: tuple[int, ...] = ()
    ids_per_request: int = 200
    resume_interrupted: bool = True

    @property
    def interval_seconds(self) -> float:
        return self.interval_minutes * 60.0


@dataclass(frozen=True)
class DropsSettings:
    """Where Black Box's archive is.  Read-only, always."""

    archive_path: str = DEFAULT_DROP_ARCHIVE
    live_archive_path: str = DEFAULT_LIVE_DROP_ARCHIVE
    backups_directory: str = DEFAULT_DROP_BACKUPS


@dataclass(frozen=True)
class DrfSettings:
    """DRF's live feed (block 17, section 4).  The token is his alone: never in a
    printout of the settings, a log line or an error."""

    token: str | None = field(default=None, repr=False)


@dataclass(frozen=True)
class ReferenceSettings:
    """The reference store: where curated datasets live and how they refresh."""

    directory: str = DEFAULT_REFERENCE_DIR
    tiles_directory: str = DEFAULT_TILES_DIR
    local_files_directory: str = DEFAULT_LOCAL_FILES_DIR
    cadence_days: Mapping[str, float] = field(
        default_factory=lambda: dict(OPTIONS_BY_PATH["reference.cadence_days"].default)
    )
    auto_adopt: Mapping[str, bool] = field(
        default_factory=lambda: dict(OPTIONS_BY_PATH["reference.auto_adopt"].default)
    )
    arenanet_sources: tuple[str, ...] = ARENANET_REFERENCE_SOURCES
    web_sources: tuple[str, ...] = WEB_REFERENCE_SOURCES
    urls: Mapping[str, str] = field(
        default_factory=lambda: dict(OPTIONS_BY_PATH["reference.urls"].default)
    )
    wiki_api_url: str = DEFAULT_WIKI_API_URL
    throttle_seconds: float = 1.0
    http_timeout_seconds: float = 60.0
    user_agent: str = DEFAULT_USER_AGENT
    check_contracts: bool = True
    refresh_interval_minutes: float = 60.0
    refresh_requests_per_second: float = 1.5
    collapse_threshold: float = 0.8


@dataclass(frozen=True)
class MarketSettings:
    """The market recorder: two speeds sharing one rate-limit budget."""

    prices_interval_minutes: float = 5.0
    listings_interval_minutes: float = 60.0
    watchlist_interval_minutes: float = 5.0
    #: The levels of each side of a book that are recorded; None keeps them all.
    book_levels: int | None = DEFAULT_BOOK_LEVELS
    holdings_interval_minutes: float = 10.0
    account_interval_minutes: float = 30.0
    transactions_interval_minutes: float = 6.0
    record_holdings: bool = True
    record_transactions: bool = True
    compress: bool = True
    watchlist_file: str = DEFAULT_WATCHLIST_FILE
    gw2app_enabled: bool = True
    gw2app_rate_per_second: float = 1.5


@dataclass(frozen=True)
class GraphSettings:
    """The conversion graph: what the operator chooses to override."""

    currency_values: dict[str, float] = field(default_factory=dict)


@dataclass(frozen=True)
class WindowSettings:
    """The Compass window: a local page in the Windows web engine, or a browser in app mode."""

    browser: str = ""
    port: int = 0
    #: Compass's own position port and where the window sends to (block 16, section 5).
    position_port: int = 41327
    position_send_to: str = "255.255.255.255"


@dataclass(frozen=True)
class ViewerSettings:
    """A PC that only views another PC's mirror, and the copy of it it keeps."""

    local_copy_directory: str = DEFAULT_LOCAL_COPY_DIR
    #: Filled in when the window reads a local copy: where the mirror's reference and
    #: archive folders are, as the settings file named them.  ``reference.directory``
    #: and ``storage.directory`` then name the same folders inside the copy.
    mirror_reference_directory: str = ""
    mirror_archive_directory: str = ""

    @property
    def reads_copy(self) -> bool:
        return bool(self.mirror_reference_directory)


@dataclass(frozen=True)
class KarmaSettings:
    """The karma add-on's files on the PC he plays on (block DR1, section 1).  Empty: found
    the way the add-on finds its own folder, under his Documents."""

    addon_directory: str = ""
    #: ArcDPS's settings file (section 6); empty: the game's usual place.
    arcdps_ini: str = ""
    #: New creatures onto ArcDPS's list when the game closes (section 6); None: on where he plays
    #: (a PC that views), off on DEDICATED-PC.
    add_new_creatures: bool | None = None


@dataclass(frozen=True)
class DoorSettings:
    """The phone's door (block 42, section 3): how many rows one answer carries - a page."""

    rows_per_answer: int = DEFAULT_ROWS_PER_ANSWER


def _inside_by_text(path: str, folder: str) -> bool:
    """By the paths as written, never a look at the disk: a share that does not
    answer must not hang reading a settings file."""
    inner = os.path.normcase(os.path.abspath(path)).rstrip("\\/")
    outer = os.path.normcase(os.path.abspath(folder)).rstrip("\\/")
    return inner == outer or inner.startswith(outer + os.sep)


def _in_the_copy(path: str, mirror: str, copy: str) -> str:
    """The same folder inside the copy: ``N:/GW2 Compass/published/reference`` ->
    ``C:/Users/<you>/GW2Compass/copy/reference``."""
    rel = os.path.relpath(os.path.abspath(path), os.path.abspath(mirror))
    return str(Path(copy) / rel) if rel != "." else str(Path(copy))


@dataclass(frozen=True)
class Settings:
    """Everything the application needs, already validated."""

    client: Config
    features: tuple[str, ...] = ("account_sync",)
    logging: LoggingSettings = field(default_factory=LoggingSettings)
    storage: StorageSettings = field(default_factory=StorageSettings)
    sweep: SweepSettings = field(default_factory=SweepSettings)
    reference: ReferenceSettings = field(default_factory=ReferenceSettings)
    drops: DropsSettings = field(default_factory=DropsSettings)
    drf: DrfSettings = field(default_factory=DrfSettings)
    market: MarketSettings = field(default_factory=MarketSettings)
    graph: GraphSettings = field(default_factory=GraphSettings)
    window: WindowSettings = field(default_factory=WindowSettings)
    viewer: ViewerSettings = field(default_factory=ViewerSettings)
    karma: KarmaSettings = field(default_factory=KarmaSettings)
    door: DoorSettings = field(default_factory=DoorSettings)
    #: Never logged, never printed, never included in an error message.
    api_key: str | None = None
    #: Where the key came from, for the status line.  Not the key itself.
    api_key_source: str = "not set"
    config_path: str | None = None

    def __post_init__(self) -> None:
        # While the tests run, settings that reach outside the test's own folder are
        # refused here too - a test that builds its settings in code rather than
        # reading a file is exactly how the accident of 17 September happened.
        _only_under_the_test_folder(self, self.config_path or "these settings")

    @property
    def has_key(self) -> bool:
        return bool(self.api_key)

    @property
    def redacted_key(self) -> str:
        return redact(self.api_key)

    def describe(self) -> dict[str, Any]:
        """A safe summary for the status line - no secrets in it."""
        return {
            "config file": self.config_path or "(defaults)",
            "API key": (f"{self.redacted_key} (from {self.api_key_source})"
                        if self.has_key else "not set (public data only)"),
            "features": ", ".join(self.features) or "(none)",
            "schema version": self.client.schema_version,
            "requests per second": self.client.rate_limit.refill_per_second,
            "sweep every": f"{self.sweep.interval_minutes:g} minutes",
            "sweeping": ", ".join(self.sweep.endpoints),
            "items swept": f"{len(self.sweep.watchlist)} watchlist items"
                           if self.sweep.watchlist else "every tradable item",
            "data folder": self.storage.directory,
            "log folder": self.logging.directory,
            "reference folder": self.reference.directory,
            "hand-loaded files": self.reference.local_files_directory,
        }


def _resolve_key(values: Mapping[str, Any], env: Mapping[str, str], source: str) -> tuple[str | None, str]:
    """Find the key without ever putting it in a message."""
    if values["api_key"]:
        key = str(values["api_key"]).strip()
        if key.upper().startswith("PASTE") or key.upper().startswith("YOUR-"):
            raise SettingsError(
                f"{source}: api_key is still the placeholder from "
                f"{EXAMPLE_CONFIG_FILENAME}.",
                "Replace it with your own key from https://account.arena.net/applications, "
                "or delete the line and set the GW2_API_KEY environment variable instead.",
                path=source,
            )
        return key, "the config file"

    key_file = values["api_key_file"]
    if key_file:
        path = Path(str(key_file)).expanduser()
        if not path.is_file():
            raise SettingsError(
                f"{source}: api_key_file points at {path}, which does not exist.",
                "Create that file containing only your API key, or remove the "
                "api_key_file setting and put the key in the config file instead.",
                path=source,
            )
        return path.read_text(encoding="utf-8").strip(), f"the file {path}"

    env_name = str(values["api_key_env"])
    from_env = env.get(env_name)
    if from_env:
        return from_env.strip(), f"the {env_name} environment variable"
    return None, "not set"


def settings_from_values(
    values: Mapping[str, Any],
    *,
    env: Mapping[str, str] | None = None,
    source: str = "(defaults)",
    config_path: str | None = None,
) -> Settings:
    env = os.environ if env is None else env
    api_key, key_source = _resolve_key(values, env, source)

    client = Config(
        schema_version=values["api.schema_version"],
        base_url=values["api.base_url"],
        language=values["api.language"],
        timeout=values["api.timeout_seconds"],
        max_ids_per_request=values["sweep.ids_per_request"],
        rate_limit=RateLimitConfig(
            capacity=values["rate_limit.burst"],
            refill_per_second=values["rate_limit.refill_per_second"],
            reserves=values["rate_limit.reserves"],
            max_wait_seconds=values["rate_limit.max_wait_seconds"],
        ),
        retry=RetryConfig(
            max_attempts=values["retry.max_attempts"],
            base_delay=values["retry.first_delay_seconds"],
            factor=values["retry.delay_multiplier"],
            max_delay=values["retry.max_delay_seconds"],
            jitter=values["retry.jitter"],
        ),
        key_health=KeyHealthConfig(
            failure_threshold=values["key_health.failures_before_failed"],
            window_seconds=values["key_health.window_minutes"] * 60.0,
            suspect_retry_seconds=values["key_health.recheck_after_seconds"],
        ),
        cache=CacheConfig(
            build_poll_seconds=values["cache.build_poll_seconds"],
            transactions_server_cache_seconds=values["cache.transactions_cache_seconds"],
            disabled_reprobe_seconds=values["cache.disabled_reprobe_days"] * 24 * 3600,
            enabled=values["cache.enabled"],
        ),
    )

    # A PC that only views, with a local copy: the window reads the reference and the
    # archive out of the copy, and the copy is kept from the mirror (compass.local_copy).
    published = expand_path(str(values["storage.published_directory"] or ""), env)
    reference_dir = expand_path(str(values["reference.directory"]), env)
    archive_dir = expand_path(str(values["storage.directory"]), env)
    copy_dir = expand_path(str(values["viewer.local_copy_directory"] or ""), env)         if str(values["viewer.local_copy_directory"] or "").strip() else ""
    viewer = ViewerSettings(local_copy_directory=copy_dir)
    if published.strip() and copy_dir and _inside_by_text(reference_dir, published):
        viewer = ViewerSettings(local_copy_directory=copy_dir, mirror_reference_directory=reference_dir,
                                mirror_archive_directory=archive_dir if _inside_by_text(archive_dir, published) else "")
        reference_dir = _in_the_copy(reference_dir, published, copy_dir)
        if viewer.mirror_archive_directory:
            archive_dir = _in_the_copy(archive_dir, published, copy_dir)

    settings = Settings(
        client=client,
        features=tuple(values["features"]),
        logging=LoggingSettings(
            directory=expand_path(str(values["logging.directory"]), env),
            level=values["logging.level"],
            console=values["logging.console"],
            max_file_size_mb=values["logging.max_file_size_mb"],
            keep_files=values["logging.keep_files"],
            log_response_bodies=values["logging.log_response_bodies"],
        ),
        storage=StorageSettings(
            directory=archive_dir,
            gap_database=expand_path(str(values["storage.gap_database"]), env),
            state_directory=expand_path(str(values["storage.state_directory"]), env),
            retention_days=values["storage.retention_days"],
            allow_delete=values["storage.allow_delete"],
            raw_days=values["storage.raw_days"],
            nas_directory=expand_path(str(values["storage.nas_directory"]), env),
            published_directory=expand_path(str(values["storage.published_directory"] or ""), env),
            keeper_directory=expand_path(str(values["storage.keeper_directory"] or ""), env),
        ),
        sweep=SweepSettings(
            interval_minutes=values["sweep.interval_minutes"],
            endpoints=tuple(values["sweep.endpoints"]),
            watchlist=tuple(values["sweep.watchlist"]),
            ids_per_request=values["sweep.ids_per_request"],
            resume_interrupted=values["sweep.resume_interrupted"],
        ),
        drops=DropsSettings(
            archive_path=expand_path(str(values["drops.archive_path"]), env),
            live_archive_path=expand_path(str(values["drops.live_archive_path"]), env),
            backups_directory=expand_path(str(values["drops.backups_directory"]), env),
        ),
        drf=DrfSettings(token=str(values["drf.token"]).strip() or None if values["drf.token"] else None),
        reference=ReferenceSettings(
            directory=reference_dir,
            # Never folded into the copy the way reference.directory is: the tiles
            # are this PC's own, on this PC's own disk, whoever's reference data
            # the window is reading.
            tiles_directory=expand_path(str(values["reference.tiles_directory"]), env),
            local_files_directory=expand_path(str(values["reference.local_files_directory"]), env),
            cadence_days=dict(values["reference.cadence_days"]),
            auto_adopt=dict(values["reference.auto_adopt"]),
            arenanet_sources=tuple(values["reference.arenanet_sources"]),
            web_sources=tuple(values["reference.web_sources"]),
            urls=dict(values["reference.urls"]),
            wiki_api_url=str(values["reference.wiki_api_url"]),
            throttle_seconds=float(values["reference.throttle_seconds"]),
            http_timeout_seconds=float(values["reference.http_timeout_seconds"]),
            user_agent=str(values["reference.user_agent"]),
            check_contracts=bool(values["reference.check_contracts"]),
            refresh_interval_minutes=float(values["reference.refresh_interval_minutes"]),
            refresh_requests_per_second=float(values["reference.refresh_requests_per_second"]),
            collapse_threshold=float(values["reference.collapse_threshold"]),
        ),
        market=MarketSettings(
            prices_interval_minutes=float(values["market.prices_interval_minutes"]),
            listings_interval_minutes=float(values["market.listings_interval_minutes"]),
            watchlist_interval_minutes=float(values["market.watchlist_interval_minutes"]),
            book_levels=(int(values["market.book_levels"]) or None) if values["market.book_levels"] is not None else None,
            holdings_interval_minutes=float(values["market.holdings_interval_minutes"]),
            account_interval_minutes=float(values["market.account_interval_minutes"]),
            record_holdings=bool(values["market.record_holdings"]),
            transactions_interval_minutes=float(values["market.transactions_interval_minutes"]),
            record_transactions=bool(values["market.record_transactions"]),
            compress=bool(values["market.compress"]),
            watchlist_file=expand_path(str(values["market.watchlist_file"]), env),
            gw2app_enabled=bool(values["market.gw2app_enabled"]),
            gw2app_rate_per_second=float(values["market.gw2app_rate_per_second"]),
        ),
        graph=GraphSettings(currency_values=dict(values["graph.currency_values"])),
        viewer=viewer,
        window=WindowSettings(browser=expand_path(str(values["window.browser"]), env) if values["window.browser"] else "",
                              port=int(values["window.port"]),
                              position_port=int(values["window.position_port"]),
                              position_send_to=str(values["window.position_send_to"] or "255.255.255.255")),
        karma=KarmaSettings(addon_directory=expand_path(str(values["karma.addon_directory"]), env)
                            if values["karma.addon_directory"] else "",
                            arcdps_ini=expand_path(str(values["karma.arcdps_ini"]), env)
                            if values["karma.arcdps_ini"] else "",
                            add_new_creatures=values["karma.add_new_creatures"]),
        door=DoorSettings(rows_per_answer=_rows_per_answer(values["door.rows_per_answer"], source)),
        api_key=api_key,
        api_key_source=key_source,
        config_path=config_path,
    )
    return settings


def _rows_per_answer(value: Any, source: str) -> int:
    """door.rows_per_answer: a page of at least one row."""
    if int(value) < 1:
        raise SettingsError(f"{source}: door.rows_per_answer is {value}; a page holds at least 1 row.",
                            f"Set it to a whole number of 1 or more, or leave it out for {DEFAULT_ROWS_PER_ANSWER}.",
                            path=source)
    return int(value)


#: While this names a folder, every path a settings file resolves to must lie inside it,
#: or the settings refuse to load.  The test suite sets it to the temporary folder: on
#: 17 September a test of mine wrote fourteen bytes over the owner's own Black Box
#: archive on the NAS, because its settings never named one and the default was his.
PATHS_ONLY_UNDER_ENV = "COMPASS_PATHS_ONLY_UNDER"

#: Every path in the settings that something reads or writes, by the name a person
#: would use for it.  window.browser is left out: it names a program, not data.
PATHS_IN_SETTINGS: tuple[tuple[str, str], ...] = (
    ("storage.directory", "the archive"),
    ("storage.state_directory", "the state folder"),
    ("storage.gap_database", "the gap database"),
    ("storage.nas_directory", "where the archive moves after seven days"),
    ("storage.published_directory", "the mirror"),
    ("storage.keeper_directory", "the NAS archive"),
    ("logging.directory", "the log folder"),
    ("reference.directory", "the reference data"),
    ("reference.tiles_directory", "the map's tile cache"),
    ("reference.local_files_directory", "the hand-loaded files"),
    ("drops.archive_path", "Black Box's archive"),
    ("drops.live_archive_path", "Black Box's live archive on this PC"),
    ("drops.backups_directory", "Black Box's backups"),
    ("market.watchlist_file", "the watchlist"),
    ("viewer.local_copy_directory", "the local copy"),
    ("karma.addon_directory", "the karma add-on's folder"),
    ("karma.arcdps_ini", "ArcDPS's settings file"),
)


def _said_at(settings: "Settings", path: str) -> str:
    where: Any = settings
    for part in path.split("."):
        where = getattr(where, part, None)
        if where is None:
            return ""
    return str(where or "")


#: While this names a file, every path every settings object carries is appended to it,
#: whether the guard is on or not.  Nothing sets it in normal use: it is how a whole
#: test run can be greped afterwards for the owner's own folders (block 4, section 0).
PATHS_LOG_ENV = "COMPASS_PATHS_LOG"


def _write_them_down(settings: "Settings", source: str) -> None:
    where = os.environ.get(PATHS_LOG_ENV)
    if not where:
        return
    lines = [f"{source}\t{path}\t{_said_at(settings, path)}\n" for path, _ in PATHS_IN_SETTINGS]
    try:
        with open(where, "a", encoding="utf-8") as handle:
            handle.writelines(lines)
    except OSError:                                   # an audit never stops a program
        pass


def _only_under_the_test_folder(settings: "Settings", source: str) -> None:
    """Refuse settings that reach outside the folder the tests are allowed to touch."""
    guard = os.environ.get(PATHS_ONLY_UNDER_ENV)
    if not guard:
        _write_them_down(settings, source)
        return
    escaped = []
    for path, what in PATHS_IN_SETTINGS:
        said = _said_at(settings, path)
        if said and not _inside_by_text(said, guard):
            escaped.append(f"{path} ({what}) is {said}")
    if escaped:
        raise SettingsError(
            f"{source}: these settings reach outside {guard}, and this program may not: "
            + "; ".join(escaped),
            "A test must keep every path inside its own folder.  Name them in the test's "
            "settings (tests.compass_support.make_settings does it for you), or unset "
            f"{PATHS_ONLY_UNDER_ENV} if this is not a test.",
            path=source,
        )
    _write_them_down(settings, source)


def find_config_file(
    path: str | os.PathLike[str] | None = None,
    *,
    env: Mapping[str, str] | None = None,
    start: str | os.PathLike[str] | None = None,
) -> Path | None:
    env = os.environ if env is None else env
    if path:
        return Path(path).expanduser()
    from_env = env.get(CONFIG_PATH_ENV)
    if from_env:
        return Path(from_env).expanduser()
    here = Path(start or Path.cwd())
    candidate = here / DEFAULT_CONFIG_FILENAME
    if candidate.is_file():
        return candidate
    # The Compass config folder is where 'python -m compass init' puts the
    # file, so both programs find the same settings without a --config flag.
    # Only when the environment actually names a profile folder: an empty
    # environment (tests, unusual launchers) must not wander into the real one.
    if any(key.lower() in ("userprofile", "home") for key in env):
        shared = Path(expand_path(DEFAULT_CONFIG_DIR, env)) / DEFAULT_CONFIG_FILENAME
        if shared.is_file():
            return shared
    return None


def load_settings(
    path: str | os.PathLike[str] | None = None,
    *,
    env: Mapping[str, str] | None = None,
    require_file: bool = True,
    start: str | os.PathLike[str] | None = None,
) -> Settings:
    """Load and validate the config file.

    Refuses to run on silent defaults: a missing or malformed file stops
    startup with a message naming the file and the fix.
    """
    env = os.environ if env is None else env
    config_path = find_config_file(path, env=env, start=start)

    if config_path is None or not config_path.is_file():
        if require_file:
            wanted = config_path or Path(start or Path.cwd()) / DEFAULT_CONFIG_FILENAME
            raise SettingsError(
                f"No configuration file was found at {wanted}.",
                f"Copy {EXAMPLE_CONFIG_FILENAME} to {DEFAULT_CONFIG_FILENAME} and put your "
                f"API key in it. Run 'python3 -m gw2api init' to do that for you.",
                path=wanted,
            )
        return settings_from_values(_validate({}, "(defaults)"), env=env)

    source = str(config_path)
    try:
        text = config_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise SettingsError(
            f"The configuration file {source} could not be read ({exc.strerror}).",
            "Check the file permissions, or the spelling of the path.",
            path=source,
        ) from exc

    try:
        raw = json.loads(text)
    except json.JSONDecodeError as exc:
        raise SettingsError(
            f"{source} is not valid JSON: {exc.msg} at line {exc.lineno}, column {exc.colno}.",
            "The usual causes are a missing or extra comma, a missing quote mark, or a "
            f"stray comment. Compare the file with {EXAMPLE_CONFIG_FILENAME}.",
            path=source,
        ) from exc

    if not isinstance(raw, dict):
        raise SettingsError(
            f"{source} must contain a single group of settings in {{ curly braces }}.",
            f"Compare it with {EXAMPLE_CONFIG_FILENAME}.",
            path=source,
        )

    values = _validate(raw, source)
    return settings_from_values(values, env=env, source=source, config_path=source)


def example_config() -> dict[str, Any]:
    """The contents of ``config.example.json``, built from the option table."""
    out: dict[str, Any] = {}
    for option in OPTIONS:
        default = option.default
        if option.path == "api_key":
            default = "PASTE-YOUR-API-KEY-HERE"
        if option.path == "storage.keeper_directory":
            # DEDICATED-PC's line, shown in the example; the default is no keeper (block 36, section 5).
            default = KEEPER_DIR_ON_DEDICATED_PC
        if option.section:
            out.setdefault(option.section, {})[option.name] = default
        else:
            out[option.name] = default
    return out


def write_example_config(path: str | os.PathLike[str]) -> Path:
    target = Path(path)
    target.write_text(json.dumps(example_config(), indent=2) + "\n", encoding="utf-8")
    return target


def options_table() -> list[tuple[str, str, str]]:
    """(setting, default, plain-English description) for the README."""
    rows = []
    for option in OPTIONS:
        default = option.default
        shown = "empty" if default is None else (
            "true" if default is True else "false" if default is False else
            json.dumps(default) if isinstance(default, (list, dict)) else str(default)
        )
        rows.append((option.path, shown, option.description))
    return rows


__all__ = [
    "Settings", "LoggingSettings", "StorageSettings", "SweepSettings", "ReferenceSettings", "MarketSettings", "GraphSettings",
    "ViewerSettings",
    "KarmaSettings",
    "expand_path", "KNOWN_REFERENCE_SOURCES", "ARENANET_REFERENCE_SOURCES", "WEB_REFERENCE_SOURCES",
    "RETIRED_REFERENCE_SOURCES",
    "DEFAULT_DATA_ROOT", "DEFAULT_REFERENCE_DIR", "DEFAULT_TILES_DIR",
    "DEFAULT_CONFIG_DIR", "DEFAULT_LOCAL_FILES_DIR", "DEFAULT_NAS_ARCHIVE_DIR", "DEFAULT_PUBLISHED_DIR", "DEFAULT_LOCAL_COPY_DIR",
    "SettingsError", "Option", "OPTIONS", "load_settings", "settings_from_values",
    "PATHS_ONLY_UNDER_ENV", "PATHS_IN_SETTINGS", "PATHS_LOG_ENV",
    "find_config_file", "example_config", "write_example_config", "options_table",
    "redact", "DEFAULT_CONFIG_FILENAME", "EXAMPLE_CONFIG_FILENAME", "DEFAULT_KEY_ENV",
]
