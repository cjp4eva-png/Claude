"""The rules of the diminishing-returns study, in the product (block DR1, section 2).

Every rule here was measured on his data and approved in the picture of 28 September (its fifth
pass, 19:5x): prompts/mockups/diminishing-returns-picture/build/drlib.py.  Each is one function
with the picture's own name, read from the master records instead of the picture's copies
(``compass.karma.sources``), and every computation takes an ``as_of`` moment - the clock by
default - so a truth can pin it.

* A KILL is the add-on's "tagged" line with the killing blow, at the line's own time ("t"), from
  the add-on's first day on (27 Sep 17:41); before that, ArcDPS's saved logs, which hold only the
  creatures on his ArcDPS list (section 3).
* A RUN is one character's kills on one map that drops Karmic Retribution, with no gap over 10
  minutes between two kills.  THE FIVE MAPS THAT DROP KARMIC RETRIBUTION are a known game fact (his
  word, 28 Sep 19:45) - ``KR_MAPS`` below, their ids read from the game's own map list by name; a
  map outside the five with a drop in the record still counts as paying.
* A Karmic Retribution drop goes to the first kill at or after it within 6 s; one that lands
  after the last kill, more than 5 s before the first, or more than 6 s before the next kill is
  UNTIED: it counts for the map, not for any creature.
* Blocks of 25 kills: a block's rate is its drops out of 25, as a percent ("full" = one drop for
  each kill); the first and last FULL block; a run under 25 kills is said in full words.
* Where a character was: its readings, a gap of more than 2 minutes with no reading being logged
  out; a window before a run (or since it) cut into pieces, told as a plain line that counts the
  whole window and a detail of at most three stretches that adds up to it (the fifth pass).
"""

from __future__ import annotations

import bisect
import collections
import datetime as _dt
import re
from typing import Any, Iterable, Mapping, Sequence

from .sources import (KR_ITEM, Drops, Karma, Positions, Reference, character_names, fold_accents, is_placeholder,
                      latest_account_read)
from ..words import counted

#: THE FIVE MAPS THAT DROP KARMIC RETRIBUTION (his word, 28 Sep 19:45: a known game fact; the wiki's
#: page for the item, https://wiki.guildwars2.com/wiki/Karmic_Retribution, "Acquisition").  Their ids
#: are read from the game's own map list in his reference by name, at start and at a game update
#: (``Study.kr_map_ids``), never typed; his 7,289 drops agree (the picture's count).
KR_MAPS: tuple[str, ...] = ("Sandswept Isles", "Domain of Kourna", "Domain of Istan", "Jahai Bluffs", "Dragonfall")
#: The word before a map's name (block DR2, section 4; the picture's THIRD PASS rule 3 had "in" for
#: exactly these two and "on" for every other, so 30 story instances read "on On the Threshold:
#: Camp"): it comes from the map's kind in the game's own list - "on" an open map ("Public"), "in"
#: every other kind (a story instance, a PvP or WvW map, a home instance) - and these two stay "in"
#: whatever the list calls them.
MAP_TAKES_IN = frozenset({"Mistlock Sanctuary", "Armistice Bastion"})
OPEN_MAP = "Public"
#: A run: no gap over this between two kills.
RUN_GAP_SECONDS = 600.0
#: Logged out: more than this with no reading.
LOGGED_OUT_SECONDS = 120.0
#: A drop goes to the first kill at or after it within this...
TIE_SECONDS = 6.0
#: ...and one landing more than this before a window's first kill ties to none.
BEFORE_FIRST_SECONDS = 5.0
#: Kills in a block.
BLOCK = 25
#: THIRD PASS rule 5: ONE scale for every bar on every page - 100% = 50 px, 116% = 58 px.
BAR_PX_PER_PCT = 0.5
#: FIFTH PASS: the detail shows at most this many stretches, the most recent.
MAX_STRETCHES = 3
#: The characters table shows this many rows; the rest are in the fold.
TABLE_SHOWN = 8
#: The creatures shown before the fold.
CREATURES_SHOWN = 15


def prep(map_name: str, map_type: str | None = OPEN_MAP) -> str:
    """"in" for Mistlock Sanctuary and Armistice Bastion and for every map the game does not call open;
    "on" an open map.  ``map_type`` None: no kind to read (no map on record) - "on", as before."""
    if map_name in MAP_TAKES_IN:
        return "in"
    return "on" if map_type in (OPEN_MAP, None) else "in"


def local(t: float) -> str:
    return _dt.datetime.fromtimestamp(t).strftime("%Y-%m-%d %H:%M:%S")


def day_hhmm(t: float) -> str:
    """Every date on a page as "27 Sep 22:37" (the picture's fix list 5)."""
    d = _dt.datetime.fromtimestamp(t)
    return f"{d.day} {d.strftime('%b %H:%M')}"


def day_only(t: float) -> str:
    d = _dt.datetime.fromtimestamp(t)
    return f"{d.day} {d.strftime('%b')}"


def hhmm(t: float) -> str:
    return _dt.datetime.fromtimestamp(t).strftime("%H:%M")


def _join_and(names: Sequence[str]) -> str:
    names = list(dict.fromkeys(names))
    if not names:
        return ""
    if len(names) == 1:
        return names[0]
    if len(names) == 2:
        return names[0] + " and " + names[1]
    return ", ".join(names[:-1]) + " and " + names[-1]


def dur_text(minutes: float) -> str:
    """THIRD PASS rule 2: minutes to the nearest minute; from 60 minutes on, hours to the NEAREST hour."""
    m = int(minutes + 0.5)
    if m >= 60:
        return f"{int(minutes / 60 + 0.5)} h"
    return f"{m} min"


def dur_words(minutes: float) -> str:
    """Hours to the nearest hour, minutes under an hour as minutes, under a minute in words."""
    if minutes < 1.0:
        return "under a minute"
    return dur_text(minutes)


def _unit(minutes: float) -> str:
    return "h" if int(minutes + 0.5) >= 60 else "min"


def _in_unit(minutes: float, unit: str) -> float:
    return minutes / 60 if unit == "h" else minutes


def _plain_number(minutes: float) -> tuple[int, str]:
    unit = _unit(minutes)
    return (int(minutes / 60 + 0.5), "h") if unit == "h" else (int(minutes + 0.5), "min")


def _apportion(values: list[float], target: int) -> tuple[list[int], bool]:
    """Largest remainder: every value rounded down, then the minutes (hours) still missing to reach
    the plain line go, one each, to the values with the largest part cut off (a tie: the longer)."""
    floors = [int(v) for v in values]
    need = target - sum(floors)
    if need < 0 or need > len(values):
        return [int(v + 0.5) for v in values], False
    order = sorted(range(len(values)), key=lambda i: (-(values[i] - floors[i]), -values[i]))
    shown = floors[:]
    for i in order[:need]:
        shown[i] += 1
    return shown, True


def blocks_of_25(kills: Sequence[tuple], kr_of: Sequence[int]) -> list[dict[str, Any]]:
    out = []
    for b in range(0, len(kills), BLOCK):
        n = len(kills[b:b + BLOCK])
        k = sum(kr_of[b:b + BLOCK])
        # A block still filling is drawn at its share of 25 kills, never of its own few.
        out.append({"first": b + 1, "last": b + n, "n": n, "kr": k, "pct": round(100 * k / n) if n else 0,
                    "pct_of_25": round(100 * k / BLOCK),
                    "start": kills[b][0], "end": kills[b + n - 1][0], "filling": n < BLOCK})
    return out


def full_blocks(blocks: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    return [b for b in blocks if not b["filling"]]


def block_summary(run: Mapping[str, Any]) -> dict[str, Any]:
    """The run's first and last FULL block of 25; a run under 25 kills has none, and says its own total."""
    fb = full_blocks(run["blocks"])
    if fb:
        f, l = fb[0], fb[-1]
        return {"under25": False,
                "first_kr": f["kr"], "first_pct": f["pct"], "first_range": [f["first"], f["last"]],
                "last_kr": l["kr"], "last_pct": l["pct"], "last_range": [l["first"], l["last"]]}
    n = len(run["kills"])
    kr = run["kr_total"]
    pct = round(100 * kr / n) if n else 0
    return {"under25": True, "n": n,
            "first_kr": kr, "first_pct": pct, "first_range": [1, n] if n else [0, 0],
            "last_kr": kr, "last_pct": pct, "last_range": [1, n] if n else [0, 0]}


class Study:
    """The study over the records one PC reads (``compass.karma.sources``)."""

    def __init__(self, positions: Positions, karma: Karma, drops: Drops, reference: Reference, *,
                 account_dir: Any = None) -> None:
        self.positions = positions
        self.karma = karma
        self.drops = drops
        self.reference = reference
        self.account_dir = account_dir
        self._first_paid: dict[int, float] | None = None
        self._characters: list[str] | None = None
        #: The latest account read the names were read at (``latest_account_read``).
        self._characters_mark = ""
        #: The moment the entry points work at (``at``): what pays is what the record said by then.
        self._moment = float("inf")

    # ------------------------------------------------------------ the records --

    def refresh(self) -> bool:
        """Every record read as far as it has grown; True when anything moved."""
        moved = bool(self.positions.refresh())
        moved = bool(self.karma.refresh()) or moved
        moved = self.drops.refresh() or moved
        if self.reference.refresh():
            moved = True
        if moved:
            self._first_paid = None
        return moved

    def at(self, as_of: float) -> "Study":
        """Every computation after this works as of ``as_of``: a map pays from the first drop that
        marked it up to then (the entry points below call it themselves)."""
        self._moment = float(as_of)
        return self

    @property
    def addon_since(self) -> float | None:
        """The add-on's first day on record, to the minute ("27 Sep 17:41"): the add-on's kills
        from here on, ArcDPS's saved logs before."""
        first = self.karma.addon_first
        if first is None:
            return None
        d = _dt.datetime.fromtimestamp(first).replace(second=0, microsecond=0)
        return d.timestamp()

    def _since(self) -> float:
        since = self.addon_since
        return since if since is not None else float("inf")

    @property
    def kill_counts_since(self) -> float | None:
        """Since when kills are counted, for the characters table's line (block 36, section 4; the check of
        cef1e4f, Finding 13): the add-on's first day when it has one, else the first kill the imported saved
        logs hold - to the minute, as the add-on's; None while no record holds a kill count at all."""
        since = self.addon_since
        if since is not None:
            return since
        earliest = min((w for rows in self.karma.log_kills.values() for w, *_ in rows), default=None)
        if earliest is None:
            return None
        return _dt.datetime.fromtimestamp(earliest).replace(second=0, microsecond=0).timestamp()

    # ------------------------------------------------------------ maps --

    def map_name(self, map_id: int | None) -> str:
        """The game's name for a map; a map with no name in its list reads "map 1150"."""
        from ..everywhere import NO_MAP

        if map_id is None:
            return NO_MAP
        return self.reference.map_names.get(int(map_id)) or f"map {map_id}"

    def at_map(self, map_id: int | None) -> str:
        """"on Sandswept Isles", "in On the Threshold: Camp", "in Mistlock Sanctuary": the word the
        map's kind in the game's own list asks for, then its name (block DR2, section 4)."""
        name = self.map_name(map_id)
        kind = None if map_id is None else self.reference.map_types.get(int(map_id), "")
        return f"{prep(name, kind)} {name}"

    def maps_phrase(self, map_ids: Sequence[int | None]) -> str:
        """'on Caledon Forest and Inner Nayos'; 'in Mistlock Sanctuary'; mixed: 'on X and in Y'."""
        ids = list(dict.fromkeys(map_ids))
        words = [self.at_map(m).split(" ", 1) for m in ids]
        if len({w[0] for w in words}) == 1:
            return words[0][0] + " " + _join_and([w[1] for w in words])
        return _join_and([f"{w[0]} {w[1]}" for w in words])

    def five_map_ids(self) -> dict[str, list[int]]:
        """The five maps' ids in the game's own list, by name - the open map where a name has more
        than one (Dragonfall is also the name of a story instance)."""
        found: dict[str, list[int]] = {}
        for name in KR_MAPS:
            ids = sorted(i for i, said in self.reference.map_names.items() if said == name)
            public = [i for i in ids if self.reference.map_types.get(i) == "Public"]
            found[name] = public or ids
        return found

    def kr_map_ids(self) -> set[int]:
        """Every map that pays, as of the moment: the five, and any map where a Karmic Retribution
        drop in his record landed while he was on it - in the game there, a reading within two
        minutes before the drop (block DR1's guard: a drop heard while nothing said where he stood
        is put on no map, never on the last map he was seen on days before)."""
        if self._first_paid is None:
            first: dict[int, float] = {}
            for d in self.drops.kr:
                m = self.map_where(d.character, d.t)
                if m is not None and (m not in first or d.t < first[m]):
                    first[m] = d.t
            self._first_paid = first
        ids = {i for said in self.five_map_ids().values() for i in said}
        ids |= {m for m, t in self._first_paid.items() if t <= self._moment}
        return ids

    def map_where(self, character: str, t: float) -> int | None:
        """The map this character was IN THE GAME on at time t: its reading at or just before t when
        that reading is within two minutes of it (the logged-out gap), else None."""
        times, maps, _ = self.positions_for(character)
        i = bisect.bisect_right(times, t) - 1
        return maps[i] if i >= 0 and t - times[i] <= LOGGED_OUT_SECONDS else None

    def maps_that_give_kr(self, *, in_the_game: bool = True) -> list[tuple[int | None, int]]:
        """Every map where a Karmic Retribution drop in his record landed while he was on it, most
        first: by default where he was in the game there (``map_where``); ``in_the_game=False``
        is the picture's own measure (the reading at or before the drop, however old)."""
        counts: dict[int | None, int] = collections.defaultdict(int)
        for d in self.drops.kr:
            counts[self.map_where(d.character, d.t) if in_the_game else self.map_at(d.character, d.t)] += d.q
        return sorted(counts.items(), key=lambda kv: -kv[1])

    # ------------------------------------------------------------ positions --

    def positions_for(self, character: str) -> tuple[list[float], list[int | None], list[bool]]:
        return self.positions.arrays(character)

    def map_at(self, character: str, t: float) -> int | None:
        """The map this character was on at time t: the reading at or just before it."""
        times, maps, _ = self.positions_for(character)
        i = bisect.bisect_right(times, t) - 1
        return maps[i] if i >= 0 else None

    def _readings(self, character: str, start: float, end: float) -> list[tuple[float, int | None, bool]]:
        times, maps, combat = self.positions_for(character)
        a = bisect.bisect_left(times, start)
        b = bisect.bisect_right(times, end)
        return [(times[i], maps[i], combat[i]) for i in range(a, b)]

    def position_stretches(self, character: str, start_t: float, end_t: float,
                           gap_seconds: float = LOGGED_OUT_SECONDS) -> list[dict[str, Any]]:
        """Every reading in [start_t, end_t] cut into stretches at every change of map; a gap of more
        than 2 minutes with no reading is its own stretch, offline (logged out)."""
        rows = self._readings(character, start_t, end_t)
        out: list[dict[str, Any]] = []

        def gap_stretch(a: float, b: float) -> dict[str, Any]:
            return {"map_id": None, "start": a, "end": b, "minutes": (b - a) / 60, "readings": 0,
                    "combat_readings": 0, "offline": True}

        if not rows:
            out.append(gap_stretch(start_t, end_t))
            return out
        if rows[0][0] - start_t > gap_seconds:
            out.append(gap_stretch(start_t, rows[0][0]))
        cur = {"map_id": rows[0][1], "start": rows[0][0], "end": rows[0][0], "readings": 1,
               "combat_readings": int(rows[0][2]), "offline": False}
        for prev, row in zip(rows, rows[1:]):
            gap = row[0] - prev[0]
            if gap > gap_seconds or row[1] != cur["map_id"]:
                cur["minutes"] = (cur["end"] - cur["start"]) / 60
                out.append(cur)
                if gap > gap_seconds:
                    out.append(gap_stretch(prev[0], row[0]))
                cur = {"map_id": row[1], "start": row[0], "end": row[0], "readings": 0, "combat_readings": 0,
                       "offline": False}
            cur["end"] = row[0]
            cur["readings"] += 1
            cur["combat_readings"] += int(row[2])
        cur["minutes"] = (cur["end"] - cur["start"]) / 60
        out.append(cur)
        if end_t - rows[-1][0] > gap_seconds:
            out.append(gap_stretch(rows[-1][0], end_t))
        return out

    # ------------------------------------------------------------ kills --

    def species_name(self, sid: int) -> str:
        """The game's own name for a species: ArcDPS's saved logs first (real names), the add-on's
        name only when ArcDPS never saw it; a species neither names keeps the placeholder."""
        said = self.karma.log_names.get(sid)
        if said is not None and not is_placeholder(said):
            return said
        if sid in self.karma.addon_names:
            return self.karma.addon_names[sid]
        return said or f"creature {sid}"

    def addon_kills(self, character: str, since: float, until: float) -> list[tuple[float, int, str]]:
        kills = self.karma.addon_kills.get(character, [])
        times = [k.t for k in kills]
        a = bisect.bisect_left(times, since)
        b = bisect.bisect_left(times, until)
        return [(k.t, k.species, k.name) for k in kills[a:b]]

    def _log_kills_sorted(self, character: str) -> list[tuple[float, int, str]]:
        rows = self.karma.log_kills.get(character, [])
        return sorted(((w, sid, name) for w, sid, name, _log, _agent in rows), key=lambda r: r[0])

    def arcdps_kills(self, character: str, since: float, until: float) -> list[tuple[float, int, str]]:
        """ArcDPS's saved-log kills of one character in [since, until): one per species and
        second, as the picture read them."""
        seen = set()
        out = []
        for w, sid, name in self._log_kills_sorted(character):
            if since <= w < until and (round(w), sid) not in seen:
                seen.add((round(w), sid))
                out.append((w, sid, name))
        out.sort(key=lambda x: x[0])
        return out

    def kills_for(self, character: str, since: float, until: float) -> list[tuple[float, int, str]]:
        """(t, species, name) oldest first: the add-on's kills from its first day on, ArcDPS's saved
        logs before (split at the add-on's first day when a window straddles it)."""
        cutover = self._since()
        out: list[tuple[float, int, str]] = []
        if since < cutover:
            out += [(t, s, self.species_name(s)) for t, s, _n in self.arcdps_kills(character, since, min(until, cutover))]
        if until > cutover:
            out += [(t, s, n or self.species_name(s)) for t, s, n in
                    self.addon_kills(character, max(since, cutover), until)]
        out.sort(key=lambda x: x[0])
        return out

    def first_kill_count_on_record(self) -> float:
        """The earliest kill any record holds: ArcDPS's earliest saved-log kill, or the add-on's first day;
        infinity while no record holds a kill count at all (``kills_counted``)."""
        earliest = min((w for rows in self.karma.log_kills.values() for w, *_ in rows), default=None)
        return min(x for x in (earliest, self._since()) if x is not None)

    def kills_counted(self) -> bool:
        """Whether any record holds a kill count (block 35, section 7a): before the saved-logs import or the
        add-on's first day file there is none, and there is no run to show - the tab says so in one sentence."""
        return self.first_kill_count_on_record() != float("inf")

    # ------------------------------------------------------------ drops, tied to kills --

    def match_kr(self, character: str, kills: Sequence[tuple], window_start: float, window_end: float) \
            -> tuple[list[int], int]:
        """kr_of[i] for each kill i - a drop goes to the first kill at or after it within 6 s - and the
        drops of the window that went to none."""
        drops = self.drops.kr_of(character)
        times = [d.t for d in drops]
        a = bisect.bisect_left(times, window_start - BEFORE_FIRST_SECONDS)
        b = bisect.bisect_right(times, window_end + BEFORE_FIRST_SECONDS)
        kt = [k[0] for k in kills]
        kr_of = [0] * len(kills)
        unmatched = 0
        for d in drops[a:b]:
            if not kt or d.t < kt[0] - BEFORE_FIRST_SECONDS:
                unmatched += d.q
                continue
            i = bisect.bisect_left(kt, d.t)
            if i < len(kills) and kt[i] - d.t <= TIE_SECONDS:
                kr_of[i] += d.q
            else:
                unmatched += d.q
        return kr_of, unmatched

    def kill_clusters_for(self, character: str, since: float, until: float,
                          gap_seconds: float = RUN_GAP_SECONDS) -> list[dict[str, Any]]:
        """This character's kills on one map with no gap over 10 minutes between two kills, any map."""
        kills = self.kills_for(character, since, until)
        runs: list[dict[str, Any]] = []
        for t, sid, name in kills:
            m = self.map_at(character, t)
            if runs and runs[-1]["map_id"] == m and t - runs[-1]["kills"][-1][0] <= gap_seconds:
                runs[-1]["kills"].append((t, sid, name))
            else:
                runs.append({"character": character, "map_id": m, "kills": [(t, sid, name)]})
        for r in runs:
            r["start"] = r["kills"][0][0]
            r["end"] = r["kills"][-1][0]
            kr_of, unmatched = self.match_kr(character, r["kills"], r["start"], r["end"])
            r["kr_of"] = kr_of
            r["kr_total"] = sum(kr_of)
            r["kr_unmatched"] = unmatched
            r["blocks"] = blocks_of_25(r["kills"], kr_of)
        return runs

    def runs_for(self, character: str, since: float, until: float,
                 gap_seconds: float = RUN_GAP_SECONDS) -> list[dict[str, Any]]:
        """A RUN: one character's kills on one map that pays, with no gap over 10 minutes."""
        kr_maps = self.kr_map_ids()
        return [c for c in self.kill_clusters_for(character, since, until, gap_seconds) if c["map_id"] in kr_maps]

    def karma_in(self, character: str, a: float, b: float) -> int:
        """The Karma that came in to one character in [a, b)."""
        drops = self.drops.karma_of(character)
        times = [d.t for d in drops]
        i = bisect.bisect_left(times, a)
        j = bisect.bisect_left(times, b)
        return sum(d.q for d in drops[i:j])

    # ------------------------------------------------------------ the window before a run, or since it --

    def window_pieces(self, character: str, window_start: float, window_end: float,
                      gap_seconds: float = LOGGED_OUT_SECONDS) -> list[dict[str, Any]]:
        """The window cut into pieces with no gap between them: time on one map, a logged-out piece
        (more than 2 minutes with no reading), and the fighting on maps that drop no Karmic
        Retribution (first kill to last kill of the kills inside one stretch of such maps)."""
        if window_end <= window_start:
            return []
        rows = self._readings(character, window_start, window_end)
        out: list[dict[str, Any]] = []

        def add(kind: str, a: float, b: float, m: int | None) -> None:
            if b < a or (b == a and kind == "out"):
                return
            if out and kind == "in" and out[-1]["kind"] == "in" and out[-1]["map_id"] == m and out[-1]["end"] == a:
                out[-1]["end"] = b
                return
            out.append({"kind": kind, "start": a, "end": b, "map_id": m})

        if not rows:
            add("out", window_start, window_end, self.map_at(character, window_start))
        else:
            first_map = self.map_at(character, window_start)
            if first_map is None:
                first_map = rows[0][1]
            add("out" if rows[0][0] - window_start > gap_seconds else "in", window_start, rows[0][0], first_map)
            for prev, row in zip(rows, rows[1:]):
                add("out" if row[0] - prev[0] > gap_seconds else "in", prev[0], row[0], prev[1])
            add("out" if window_end - rows[-1][0] > gap_seconds else "in", rows[-1][0], window_end, rows[-1][1])
        kr_maps = self.kr_map_ids()
        kills = [(t, self.map_at(character, t)) for t, _s, _n in self.kills_for(character, window_start, window_end)]
        kills = [(t, m) for t, m in kills if m not in kr_maps]
        if kills:
            out = self._cut_fights(out, kills, kr_maps)
        for p in out:
            p["minutes"] = (p["end"] - p["start"]) / 60
            p["own_minutes"] = p["minutes"]
            p["maps"] = p.get("maps") or ([self.map_name(p["map_id"])] if p["kind"] == "in" else [])
        return out

    def _cut_fights(self, pieces: list[dict[str, Any]], kills: list[tuple[float, int | None]],
                    kr_maps: set[int]) -> list[dict[str, Any]]:
        runs, cur = [], []
        for i, p in enumerate(pieces):
            if p["kind"] == "in" and p["map_id"] not in kr_maps:
                cur.append(i)
            else:
                if cur:
                    runs.append(cur)
                cur = []
        if cur:
            runs.append(cur)
        fights = []
        for run in runs:
            a, b = pieces[run[0]]["start"], pieces[run[-1]]["end"]
            inside = [(t, m) for t, m in kills if a <= t <= b]
            if inside:
                fights.append(inside)
        if not fights:
            return pieces
        spans = []
        for g in fights:
            fs, fe = g[0][0], g[-1][0]
            maps = list(dict.fromkeys(self.map_name(m) for _t, m in g))
            ids = list(dict.fromkeys(m for _t, m in g))
            if fe - fs < 60:
                host = next(p for p in pieces if p["kind"] == "in" and p["start"] <= fs <= p["end"])
                fs, fe = host["start"], host["end"]
            spans.append((fs, fe, maps, ids))
        new = []
        for p in pieces:
            segs = [(p["start"], p["end"])]
            for fs, fe, _maps, _ids in spans:
                nxt = []
                for a, b in segs:
                    if fe <= a or fs >= b:
                        nxt.append((a, b))
                        continue
                    if a < fs:
                        nxt.append((a, fs))
                    if fe < b:
                        nxt.append((fe, b))
                segs = nxt
            for a, b in segs:
                if b > a:
                    new.append({"kind": p["kind"], "start": a, "end": b, "map_id": p["map_id"]})
        for fs, fe, maps, ids in spans:
            new.append({"kind": "fight", "start": fs, "end": fe, "map_id": None, "maps": maps, "map_ids": ids})
        new.sort(key=lambda p: p["start"])
        return new

    @staticmethod
    def _main_map(piece: Mapping[str, Any]) -> int | None:
        return piece["map_id"] if piece["kind"] == "in" else None

    @staticmethod
    def _gap_between(a: Mapping[str, Any], b: Mapping[str, Any]) -> float:
        return max(0.0, max(a["start"], b["start"]) - min(a["end"], b["end"]))

    def _pool_stays(self, pieces: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """The stays under a minute join the pieces next to them (the fifth pass's rule)."""
        login, prev_out = -1, True
        for p in pieces:
            if p["kind"] == "out":
                p["login"], prev_out = None, True
            else:
                if prev_out:
                    login += 1
                p["login"], prev_out = login, False
        for p in pieces:
            p["joined"] = []
        merged: list[dict[str, Any]] = []
        i = 0
        while i < len(pieces):
            p = pieces[i]
            if p["kind"] == "out" or p["own_minutes"] >= 1.0:
                merged.append(p)
                i += 1
                continue
            j = i
            while j < len(pieces) and pieces[j]["kind"] != "out" and pieces[j]["own_minutes"] < 1.0:
                j += 1
            group = pieces[i:j]
            if len(group) == 1:
                merged.extend(group)
            else:
                by_map: dict[int | None, float] = collections.defaultdict(float)
                for q in group:
                    if q["kind"] == "in":
                        by_map[q["map_id"]] += q["minutes"]
                kind = "fight" if any(q["kind"] == "fight" for q in group) else "in"
                main = max(by_map, key=by_map.get) if by_map else None
                one = {"kind": kind, "start": group[0]["start"], "end": group[-1]["end"],
                       "map_id": main if kind == "in" else None,
                       "maps": ([self.map_name(main)] if kind == "in" else
                                list(dict.fromkeys(n for q in group if q["kind"] == "fight" for n in q["maps"]))),
                       "map_ids": ([main] if kind == "in" else
                                   list(dict.fromkeys(i for q in group if q["kind"] == "fight"
                                                      for i in q.get("map_ids", [])))),
                       "login": group[0]["login"], "joined": [], "merged_from": [
                           {"map": self.map_name(q["map_id"]) if q["kind"] == "in" else _join_and(q["maps"]),
                            "minutes": round(q["minutes"], 2)} for q in group]}
                one["minutes"] = sum(q["minutes"] for q in group)
                one["own_minutes"] = one["minutes"]
                merged.append(one)
            i = j
        pieces = merged
        for k, p in enumerate(pieces):
            p["big"] = p["kind"] != "out" and p["own_minutes"] >= 1.0
            p["joiner"] = (p["kind"] == "in" and 0 < k < len(pieces) - 1 and pieces[k - 1]["kind"] == "out"
                           and pieces[k + 1]["kind"] == "out")
        big = [p for p in pieces if p["big"]]
        keep = []
        for p in pieces:
            if p["kind"] == "out" or p["big"] or p["joiner"]:
                keep.append(p)
                continue
            same_login = [q for q in big if q["login"] == p["login"]]
            mine = self._main_map(p)
            cand = [q for q in same_login if mine is not None
                    and (self._main_map(q) == mine or self.map_name(mine) in q["maps"])] or same_login
            if not cand and mine is not None:
                cand = [q for q in big if self._main_map(q) == mine or self.map_name(mine) in q["maps"]]
            if cand:
                target = min(cand, key=lambda q: (self._gap_between(p, q), q["start"]))
                target["minutes"] += p["minutes"]
                target["joined"].append({"map": self.map_name(mine) if mine is not None else _join_and(p["maps"]),
                                         "minutes": round(p["minutes"], 2), "from": local(p["start"]),
                                         "to": local(p["end"])})
            else:
                p["edge_stay"] = True
                keep.append(p)
        return keep

    def window_story(self, character: str, window_start: float, window_end: float) -> dict[str, Any]:
        """The plain line's totals and the detail's stretches for one window, so that they add up."""
        total = max(0.0, (window_end - window_start) / 60)
        pieces = self.window_pieces(character, window_start, window_end)
        out_minutes = sum(p["minutes"] for p in pieces if p["kind"] == "out")
        played_minutes = max(0.0, total - out_minutes)
        named = self._pool_stays(pieces) if pieces else []
        stretches = [p for p in named if not p.get("edge_stay")]
        covered = len(stretches) <= MAX_STRETCHES
        notes: list[str] = []
        for p in named:
            p["display"] = None
        final: list[dict[str, Any]] = []
        if covered:
            for kind_is_out, total_minutes in ((False, played_minutes), (True, out_minutes)):
                if total_minutes < 1.0:
                    continue
                members = [p for p in named if (p["kind"] == "out") == kind_is_out
                           and (p["minutes"] >= 1.0 or p.get("edge_stay"))]
                if not members:
                    continue
                number, unit = _plain_number(total_minutes)
                if any(_unit(p["minutes"]) != unit for p in members):
                    notes.append(f"MIXED UNITS: plain {number} {unit}, pieces {[round(p['minutes'], 2) for p in members]}")
                shown, ok = _apportion([_in_unit(p["minutes"], unit) for p in members], number)
                if not ok:
                    notes.append(f"CANNOT ADD UP: plain {number} {unit}, pieces "
                                 f"{[round(p['minutes'], 2) for p in members]}")
                for p, n in zip(members, shown):
                    p["display"] = (n, unit)
            final = [p for p in named if not p.get("edge_stay") or (p["display"] and p["display"][0] >= 1)]
            if len(final) > MAX_STRETCHES:
                covered = False
        if not covered:
            final = stretches[-MAX_STRETCHES:]
            for p in named:
                p["display"] = None
        for p in final:
            if p["display"] is None:
                p["display"] = (None, None)
        if final and not covered:
            final[0]["last_of_it"] = True
        now_id = self.map_at(character, window_end)
        story = {"played_minutes": played_minutes, "out_minutes": out_minutes, "window_minutes": total,
                 "now_map": self.map_name(now_id), "now_map_id": now_id, "now_at": self.at_map(now_id),
                 "parts": final,
                 "all_parts_count": len(stretches), "covered": covered, "notes": notes, "all_pieces": named}
        story["sum_check"] = sum_check(story)
        return story

    def _stretch_clause(self, p: Mapping[str, Any], prev: Mapping[str, Any] | None, verb_form: str) -> str:
        """One shown stretch as words: 'detail' ("31 min on Bitterfrost Frontier without fighting") or
        'panel' (P1's before line: "spent 31 min on Bitterfrost Frontier without fighting")."""
        d = _dur_shown(p)
        panel = verb_form == "panel"
        if p["kind"] == "out":
            parked = self.map_name(p["map_id"])
            where = self.at_map(p["map_id"])
            if prev is not None and not prev.get("joiner") and prev["kind"] != "out" and prev["maps"] == [parked]:
                where = "there"
            return ("was logged out for " if panel else "logged out ") + f"{d} {where}"
        if p.get("joiner"):
            return ("was in the game for " if panel else "") + d + ("" if panel else " in the game")
        spent = "spent " if panel and not (prev is not None and prev["kind"] != "out" and not prev.get("joiner")) else ""
        if p["kind"] == "fight":
            return spent + f"{d} fighting {self.maps_phrase(p.get('map_ids') or [])}"
        tail = " without fighting" if p["start"] >= self._since() else ""
        return spent + f"{d} {self.at_map(p['map_id'])}{tail}"

    def detail_sentence(self, parts: Sequence[Mapping[str, Any]], verb_form: str = "detail") -> str:
        clauses, prev = [], None
        for p in parts:
            clauses.append(self._stretch_clause(p, prev, verb_form))
            prev = p
        if not clauses:
            return ""
        s = ", then ".join(clauses)
        if parts[0].get("last_of_it") and verb_form != "panel":
            return "The last of it: " + s + "."
        return s[0].upper() + s[1:] + "."

    def before_window_start(self, character: str, runs: Sequence[Mapping[str, Any]], idx: int) -> float:
        """Where "before it" starts: the previous run's last kill, or - for a character's first run -
        its first reading ever (no look-back cap of any kind)."""
        if idx > 0:
            return runs[idx - 1]["end"]
        times, _, _ = self.positions_for(character)
        return min(times[0], runs[idx]["start"]) if times else runs[idx]["start"]

    # ------------------------------------------------------------ who, now --

    def all_chars_with_kr(self, as_of: float | None = None) -> list[str]:
        return sorted({d.character for d in self.drops.kr if d.character and (as_of is None or d.t <= as_of)})

    def character_on_now(self, as_of: float, live_seconds: float = LOGGED_OUT_SECONDS) -> dict[str, Any] | None:
        """The character he was on last as of a moment - live when a reading is within 2 minutes."""
        found = self.positions.newest(as_of)
        if found is None:
            return None
        character, t, map_id = found
        return {"character": character, "t": t, "map_id": map_id, "live": (as_of - t) <= live_seconds}

    def characters(self) -> list[str]:
        """His characters record: every name of his latest account read's own list (THE CHARACTERS
        RULE, block 34 section 1), read again whenever a later account read has landed - so a
        character made or deleted shows at the next ask, without a restart."""
        mark = latest_account_read(self.account_dir)
        if self._characters is None or mark != self._characters_mark:
            self._characters = character_names(self.account_dir)
            self._characters_mark = mark
        return list(self._characters)

    def record_name(self, plain: str) -> str | None:
        """The name exactly as his characters record spells it, found by its letters without accents
        ("Don Ramon" -> the record's own spelling); None when not exactly one name reads so."""
        hits = sorted(n for n in self.characters() if fold_accents(n) == fold_accents(plain))
        return hits[0] if len(hits) == 1 else None

    def kr_item_karma(self) -> dict[str, Any]:
        """The karma one Karmic Retribution gives, read from the game's own description of item
        86374 ("Double-click to gain 200 karma.") - never typed."""
        item = self.reference.kr_item()
        said = str(item.get("description") or "")
        found = re.search(r"gain ([0-9,]+) karma", said)
        return {"karma": int(found.group(1).replace(",", "")) if found else None, "description": said,
                "name": str(item.get("name") or ""), "icon": str(item.get("icon") or ""),
                "rarity": str(item.get("rarity") or "")}

    # ------------------------------------------------------------ the top panel --

    def panel_data(self, character: str, run: Mapping[str, Any], as_of: float) -> dict[str, Any]:
        """The top panel's numbers for one character's one run at the moment as_of."""
        self.at(as_of)
        kr_maps = self.kr_map_ids()
        bs = block_summary(run)
        karma = self.karma_in(character, run["start"], run["end"])
        # kills_for's window is half-open, so "as of this run's last kill" looks a hair past it.
        all_runs = self.runs_for(character, 0, as_of + 0.5)
        idx = next((i for i, r in enumerate(all_runs) if r["start"] == run["start"]), len(all_runs) - 1)
        story = self.window_story(character, self.before_window_start(character, all_runs, idx), run["start"])
        panel_words = self.detail_sentence(story["parts"], "panel")
        before_sentence = ("Before this run " + character + " " + panel_words[0].lower() + panel_words[1:]) \
            if panel_words else ""
        item = self.kr_item_karma()
        each = item["karma"] or 0
        return {"character": character, "map": self.map_name(run["map_id"]), "map_id": run["map_id"],
                "map_at": self.at_map(run["map_id"]),
                "before_sentence": before_sentence, "before_story": self.story_facts(story),
                "kr_item_karma": item["karma"], "kr_item_description": item["description"],
                "double_clicked": karma // each if each else 0,
                "map_gives_kr": run["map_id"] in kr_maps,
                "run_start": local(run["start"]), "run_end": local(run["end"]),
                "run_start_hhmm": hhmm(run["start"]),
                "under25": bs["under25"], "n_kills_if_under25": bs.get("n"),
                "headline_kr": bs["last_kr"], "headline_pct": bs["last_pct"], "headline_range": bs["last_range"],
                "totals_kills": len(run["kills"]), "totals_kr": run["kr_total"], "totals_karma": karma,
                "blocks": run["blocks"], "bar_px_per_pct": BAR_PX_PER_PCT}

    def between_runs(self, character: str, as_of: float) -> dict[str, Any]:
        """P1b: the character between runs - the map it stands on, how long it has been there, and
        its last run's last 25 kills."""
        self.at(as_of)
        runs = self.runs_for(character, 0, as_of + 0.5)
        last = runs[-1] if runs else None
        start = last["end"] if last else (self.positions_for(character)[0][0] if self.positions_for(character)[0] else as_of)
        online = [s for s in self.position_stretches(character, start, as_of) if not s["offline"]]
        here = online[-1] if online else None
        data: dict[str, Any] = {"character": character}
        if here is not None:
            minutes = (as_of - here["start"]) / 60
            fights_here = [c for c in self.kill_clusters_for(character, here["start"], as_of)
                           if c["map_id"] == here["map_id"]]
            data.update({"map": self.map_name(here["map_id"]), "map_id": here["map_id"],
                         "map_at": self.at_map(here["map_id"]),
                         "map_gives_kr": here["map_id"] in self.kr_map_ids(),
                         "here_since": local(here["start"]), "logged_in_minutes": int(minutes + 0.5),
                         "logged_in_minutes_exact": round(minutes, 2), "readings_here": here["readings"],
                         "combat_readings_here": here["combat_readings"],
                         "kills_here": sum(len(c["kills"]) for c in fights_here),
                         "fights_known": here["start"] >= self._since()})
        if last is not None:
            bs = block_summary(last)
            data.update({"last_run_start": local(last["start"]), "last_run_start_dh": day_hhmm(last["start"]),
                         "last_run_map": self.map_name(last["map_id"]), "last_run_map_at": self.at_map(last["map_id"]),
                         "last_run_kills": len(last["kills"]), "last_run_kr": last["kr_total"],
                         "last_run_under25": bs["under25"], "last_run_n_kills_if_under25": bs.get("n"),
                         "last_run_headline_kr": bs["last_kr"], "last_run_headline_pct": bs["last_pct"],
                         "last_run_headline_range": bs["last_range"]})
        return data

    # ------------------------------------------------------------ the characters table --

    def table_members(self, as_of: float) -> list[str]:
        """Every character with a Karmic Retribution drop ever, OR a kill counted by the add-on since
        its first day - both up to as_of."""
        since = self._since()
        killers = {character for character, kills in self.karma.addon_kills.items()
                   if any(since <= k.t <= as_of + 0.5 for k in kills)}
        return sorted(set(self.all_chars_with_kr(as_of)) | killers)

    def _count_maps(self, character: str, kills: Iterable[tuple]) -> dict[int | None, int]:
        out: dict[int | None, int] = collections.defaultdict(int)
        for t, _s, _n in kills:
            out[self.map_at(character, t)] += 1
        return dict(out)

    def table_rows(self, as_of: float) -> list[dict[str, Any]]:
        """The characters table at the moment as_of: rows with a run newest first by the run's start,
        then the rows with no run by their latest of last drop or last kill, newest first."""
        self.at(as_of)
        until = as_of + 0.5
        since = self._since()
        first_kill_count = self.first_kill_count_on_record()
        rows = []
        for ch in self.table_members(as_of):
            runs = self.runs_for(ch, 0, until)
            drops = [d for d in self.drops.kr_of(ch) if d.t <= as_of]
            ever_kr = sum(d.q for d in drops)
            last_kr_t = max(d.t for d in drops) if drops else None
            kills_since = self.kills_for(ch, since, until) if until > since else []
            if not runs:
                last_kill_t = kills_since[-1][0] if kills_since else None
                # Its drops since kills were counted, and those no position places on a map (block
                # DR2, section 2): what tells "not counted before 23 Sep" from "no kills or positions".
                after = [d for d in drops if d.t >= first_kill_count]
                placeless = sum(d.q for d in after if self.map_where(ch, d.t) is None)
                all_before = bool(last_kr_t is not None and last_kr_t < first_kill_count)
                kind = ("no_kr_kills" if kills_since and not ever_kr else
                        "old_kr_new_kills" if kills_since else
                        "kr_before_kill_counts" if all_before else
                        "kr_no_kills_or_positions" if placeless and placeless == sum(d.q for d in after) else
                        "kr_no_kills")
                rows.append({"character": ch, "no_kill_data": True, "kind": kind,
                             "kr_since_kill_counts": sum(d.q for d in after), "kr_placeless": placeless,
                             "kills_since_addon": len(kills_since),
                             "kills_since_by_map": {self.map_name(m): n for m, n in self._count_maps(ch, kills_since).items()},
                             "last_kill_day_hhmm": day_hhmm(last_kill_t) if last_kill_t else None,
                             "last_kr_day_hhmm": day_hhmm(last_kr_t) if last_kr_t else None, "last_kr_epoch": last_kr_t,
                             "latest_epoch": max(x for x in (last_kr_t, last_kill_t, 0) if x is not None),
                             "all_kr_before_first_kill_count": all_before,
                             # No kill count on record is no time at all, never a date out of range (block 35, 7a).
                             "first_kill_count_on_record": (local(first_kill_count)
                                                            if first_kill_count != float("inf") else ""),
                             "addon_since_day": day_only(since) if since != float("inf") else "",
                             "kill_counts_from_day": day_only(first_kill_count) if first_kill_count != float("inf") else "",
                             "kr_ever": ever_kr})
                continue
            last = runs[-1]
            bs = block_summary(last)
            story = self.window_story(ch, last["end"], as_of)
            rows.append({"character": ch, "no_kill_data": False,
                         "since_plain": since_plain(story), "since_detail": self.detail_sentence(story["parts"]),
                         "since_story": self.story_facts(story),
                         "last_run_day_hhmm": day_hhmm(last["start"]),
                         "last_run_map": self.map_name(last["map_id"]), "last_run_start_epoch": last["start"],
                         "under25": bs["under25"], "n_kills_if_under25": bs.get("n"),
                         "ended_kr": bs["last_kr"], "ended_pct": bs["last_pct"], "ended_range": bs["last_range"],
                         "run_kills": len(last["kills"]), "run_kr": last["kr_total"],
                         "still_on_this_run": story["played_minutes"] < 1.0 and story["out_minutes"] < 1.0,
                         "kr_ever": ever_kr, "last_kr_epoch": last_kr_t})
        with_run = sorted([r for r in rows if not r["no_kill_data"]], key=lambda r: r["last_run_start_epoch"], reverse=True)
        without = sorted([r for r in rows if r["no_kill_data"]], key=lambda r: r["latest_epoch"], reverse=True)
        return with_run + without

    # ------------------------------------------------------------ one character's runs (P3) --

    def character_runs(self, character: str, as_of: float) -> dict[str, Any]:
        """P3: one character's runs, newest first, each with its "before it" and its blocks."""
        from ..everywhere import NOTHING_BEFORE_THE_RUN

        self.at(as_of)
        runs = self.runs_for(character, 0, as_of)
        kr_maps = self.kr_map_ids()
        since = self._since()
        out_runs = []
        for i, r in enumerate(runs):
            start = self.before_window_start(character, runs, i)
            story = self.window_story(character, start, r["start"])
            bs = block_summary(r)
            # A first run with no reading of the character before it: nothing is on record before it,
            # and "Straight after the run before." would name a run that is not there (block 34, 2).
            first_with_nothing = i == 0 and story["played_minutes"] < 1.0 and story["out_minutes"] < 1.0
            out_runs.append({
                "start": local(r["start"]), "start_day_hhmm": day_hhmm(r["start"]), "end_hhmm": hhmm(r["end"]),
                "map": self.map_name(r["map_id"]), "map_gives_kr": r["map_id"] in kr_maps,
                "before_window_from": local(start),
                "before_plain": NOTHING_BEFORE_THE_RUN if first_with_nothing else before_plain(story),
                "before_detail": self.detail_sentence(story["parts"]),
                "before_story": self.story_facts(story),
                "small_run_text": (f"Only {counted(len(r['kills']), 'kill')}, " + ("no drops." if r["kr_total"] == 0 else
                                   f"{counted(r['kr_total'], 'drop')}.")) if bs["under25"] else None,
                "n_kills": len(r["kills"]), "kr_total": r["kr_total"],
                "under25": bs["under25"], "n_kills_if_under25": bs.get("n"),
                "first25_kr": bs["first_kr"], "first25_pct": bs["first_pct"],
                "last25_kr": bs["last_kr"], "last25_pct": bs["last_pct"],
                "blocks": r["blocks"],
                "before_addon_cutover": r["start"] < since,
            })
        out_runs.reverse()
        return {"character": character, "runs": out_runs, "n_runs": len(out_runs)}

    # ------------------------------------------------------------ by map, by creature (P4) --

    def by_map_and_creature(self, as_of: float) -> dict[str, Any]:
        """P4: every character since the add-on's first day, by map and by creature."""
        self.at(as_of)
        since = self._since()
        kr_maps = self.kr_map_ids()
        item = self.kr_item_karma()
        characters = sorted(ch for ch, kills in self.karma.addon_kills.items()
                            if any(since <= k.t < as_of for k in kills))
        by_map: dict[int | None, dict[str, Any]] = collections.defaultdict(
            lambda: {"kills": 0, "kr": 0, "run_hours": 0.0, "run_karma": 0, "runs": 0})
        by_creature: dict[int, dict[str, int]] = collections.defaultdict(lambda: {"kills": 0, "kr": 0})
        matched_total = 0
        no_species_names: list[str] = []
        clusters: dict[str, list[dict[str, Any]]] = {}
        for ch in characters:
            clusters[ch] = self.kill_clusters_for(ch, since, as_of)
            for c in clusters[ch]:
                m = by_map[c["map_id"]]
                m["kills"] += len(c["kills"])
                matched_total += c["kr_total"]
                if c["map_id"] in kr_maps:
                    m["runs"] += 1
                    m["run_hours"] += (c["end"] - c["start"]) / 3600.0
                    m["run_karma"] += self.karma_in(ch, c["start"], c["end"])
                for (t, sid, name), krq in zip(c["kills"], c["kr_of"]):
                    if not sid:
                        no_species_names.append(name)
                    cr = by_creature[sid]
                    cr["kills"] += 1
                    cr["kr"] += krq
        kr_in_window = [d for d in self.drops.kr if since <= d.t < as_of]
        # A drop is on the map he was IN THE GAME on when it dropped - a reading within the two
        # minutes before it - or on no map at all, never on the last map seen days before (block
        # DR2, section 2): the line counts only the drops its rows count.
        placed: list[Any] = []
        placeless = 0
        for d in kr_in_window:
            m = self.map_where(d.character, d.t)
            if m is None:
                placeless += d.q
                continue
            by_map[m]["kr"] += d.q
            placed.append(d)
        kr_all = sum(d.q for d in placed)
        tied = self._tied_ids(characters, clusters)
        unmatched = sum(d.q for d in placed if id(d) not in tied)
        map_rows = []
        for map_id, v in by_map.items():
            per_kill = v["kr"] / v["kills"] if v["kills"] else 0
            has_runs = v["runs"] > 0
            map_rows.append({"map_id": map_id, "map": self.map_name(map_id), "map_gives_kr": map_id in kr_maps,
                             "kills": v["kills"], "kr": v["kr"], "per_kill": round(per_kill, 4),
                             "runs": v["runs"], "has_runs": has_runs, "run_hours": round(v["run_hours"], 3),
                             "run_karma": v["run_karma"],
                             # A map whose runs are all of one kill has runs with no length: no Karma came in
                             # within them either (karma_in's window is empty), so it reads 0 - never a
                             # division by nothing that took the whole tab down (block DR2, section 3).
                             "karma_per_hour": (round(v["run_karma"] / v["run_hours"]) if v["run_hours"] else 0)
                             if has_runs else None})
        kr_rows = sorted([m for m in map_rows if m["map_gives_kr"]], key=lambda m: (-m["kr"], -m["kills"]))
        no_kr_rows = sorted([m for m in map_rows if not m["map_gives_kr"]], key=lambda m: (-m["kills"], m["map"]))
        no_species = by_creature.pop(0, {"kills": 0, "kr": 0})
        all_names = {sid: self.species_name(sid) for sid in by_creature}
        placeholder = {sid: (n.startswith("ch") or n.startswith("creature ")) for sid, n in all_names.items()}
        real = [n for sid, n in all_names.items() if not placeholder[sid]]
        dup_names = {n for n in real if real.count(n) > 1}
        creature_rows = []
        for sid, v in sorted(by_creature.items(), key=lambda kv: (-kv[1]["kills"], -kv[1]["kr"], kv[0])):
            name = all_names[sid]
            creature_rows.append({"species": sid, "name": None if placeholder[sid] else name,
                                  "raw_name": name, "unnamed": placeholder[sid], "show_id": name in dup_names,
                                  "kills": v["kills"], "kr": v["kr"],
                                  "per_kill": round(v["kr"] / v["kills"], 4) if v["kills"] else 0})
        totals = {"kills": sum(m["kills"] for m in map_rows), "kr_all": kr_all, "kr_matched": matched_total,
                  "kr_unmatched": unmatched, "kr_placeless": placeless,
                  "creature_kills": sum(c["kills"] for c in creature_rows),
                  "creature_kr": sum(c["kr"] for c in creature_rows),
                  "no_species_kills": no_species["kills"], "no_species_kr": no_species["kr"],
                  "species_count": len(creature_rows)}
        return {"since": day_hhmm(since) if since != float("inf") else "", "until": day_hhmm(as_of),
                "characters": characters,
                "by_map": kr_rows + no_kr_rows, "by_creature": creature_rows, "totals": totals,
                "shown_creatures": CREATURES_SHOWN,
                "kr_item_karma": item["karma"], "kr_item_description": item["description"],
                "unmatched_drops": self.untied_drops(characters, placed, clusters, as_of),
                "no_species_names": [("an " if (n or "?")[0].lower() in "aeiou" else "a ") + (n or "creature with no name")
                                     for n in no_species_names]}

    def _tied_ids(self, characters: Sequence[str], clusters: Mapping[str, list[dict[str, Any]]]) -> set[int]:
        """The drops the rule tied to a kill (match_kr's rule, drop by drop)."""
        tied: set[int] = set()
        for ch in characters:
            drops = self.drops.kr_of(ch)
            times = [d.t for d in drops]
            for c in clusters.get(ch, []):
                kt = [k[0] for k in c["kills"]]
                a = bisect.bisect_left(times, c["start"] - BEFORE_FIRST_SECONDS)
                b = bisect.bisect_right(times, c["end"] + BEFORE_FIRST_SECONDS)
                for d in drops[a:b]:
                    if d.t < kt[0] - BEFORE_FIRST_SECONDS:
                        continue
                    i = bisect.bisect_left(kt, d.t)
                    if i < len(kt) and kt[i] - d.t <= TIE_SECONDS:
                        tied.add(id(d))
        return tied

    def untied_drops(self, characters: Sequence[str], kr_in_window: Sequence[Any],
                     clusters: Mapping[str, list[dict[str, Any]]], as_of: float) -> list[dict[str, Any]]:
        """Every Karmic Retribution drop the rule tied to no kill, with the map it counts for and the
        seconds to the kill before it and to the kill after it (the same character's)."""
        since = self._since()
        tied = self._tied_ids(characters, clusters)
        out = []
        for d in kr_in_window:
            if id(d) in tied:
                continue
            kt = [k[0] for k in self.kills_for(d.character, since, as_of + 0.5)]
            i = bisect.bisect_left(kt, d.t)
            out.append({"character": d.character, "at": local(d.t), "q": d.q,
                        "map": self.map_name(self.map_where(d.character, d.t)),
                        "kill_before_s": round(d.t - kt[i - 1], 2) if i > 0 else None,
                        "kill_after_s": round(kt[i] - d.t, 2) if i < len(kt) else None})
        return out

    # ------------------------------------------------------------ the report's facts of a story --

    def story_facts(self, story: Mapping[str, Any]) -> dict[str, Any]:
        def piece(p: Mapping[str, Any]) -> dict[str, Any]:
            d = {"kind": "joiner" if p.get("joiner") else p["kind"], "own_minutes": round(p["own_minutes"], 2),
                 "minutes_with_joined": round(p["minutes"], 2), "from": local(p["start"]), "to": local(p["end"]),
                 "map": self.map_name(p["map_id"]) if p["kind"] in ("in", "out") else _join_and(p.get("maps", [])),
                 "shown": _dur_shown(p) if p.get("display") is not None else None}
            if p.get("joined"):
                d["joined"] = p["joined"]
            if p.get("merged_from"):
                d["merged_from"] = p["merged_from"]
            if p.get("edge_stay"):
                d["edge_stay"] = True
            return d
        return {"played_minutes": round(story["played_minutes"], 2), "out_minutes": round(story["out_minutes"], 2),
                "window_minutes": round(story["window_minutes"], 2), "now_map": story["now_map"],
                "detail": self.detail_sentence(story["parts"]), "covered": story["covered"], "notes": story["notes"],
                "sum_check": story["sum_check"],
                "stretches_shown": [piece(p) for p in story["parts"]],
                "all_pieces": [piece(p) for p in story["all_pieces"]]}


def study_for(settings: Any, *, item: Any = None, currency: Any = None) -> Study:
    """The study over the records THIS PC reads (block DR1, sections 1 and 2): the positions - on
    DEDICATED-PC its own record and the tracks merged into it, on a viewer DEDICATED-PC's as its copy
    keeps them (the mirror's when it keeps none) with its own live track after the copy's last line
    (block DR2, section 1); the master karma record - DEDICATED-PC's own, or on a viewer its copy of
    it - and, on the PC he plays on, the add-on's own day files; the drop record as the Drops tab
    reads it, and Black Box's archive; the game's lists in its reference.
    ``item`` and ``currency``: the window's own loaded reference rows, by id, when it has them."""
    from pathlib import Path

    from ..droprecord import record_path
    from ..local_copy import copy_root
    from ..published_parts import DROPS_PUBLISHED, KARMA_PUBLISHED, POSITIONS_PUBLISHED
    from ..publish import published_root
    from ..processes import machine_name
    from ..viewer import is_viewer
    from .record import addon_folder, master_folder

    state = Path(settings.storage.state_directory)
    viewer = is_viewer(settings)
    records = [record_path(state)]
    positions = None
    if viewer:
        root = copy_root(settings) or published_root(settings)
        master = Path(root) / KARMA_PUBLISHED if root is not None else None
        if root is not None:
            records.append(Path(root) / DROPS_PUBLISHED)
            positions = Path(root) / POSITIONS_PUBLISHED
        addon, _ = addon_folder(settings)
    else:
        master = master_folder(state)
        addon = None
    return Study(Positions(state, record=positions), Karma(master, addon=addon, machine=machine_name()),
                 Drops(records, settings.drops.archive_path),
                 Reference(settings.reference.directory, item=item, currency=currency),
                 account_dir=Path(settings.storage.directory) / "market" / "account")


def _dur_shown(p: Mapping[str, Any]) -> str:
    n, unit = p.get("display") or (None, None)
    if n is None:
        return dur_words(p["minutes"])
    if n == 0:
        return "under a minute"
    return f"{n} {unit}"


def since_plain(story: Mapping[str, Any]) -> str:
    """The plain line in front of "Since then"."""
    p, o = story["played_minutes"], story["out_minutes"]
    if p < 1.0 and o < 1.0:
        return "Still on this run."
    bits = ["not played" if p < 1.0 else f"played {dur_text(p)}"]
    if o >= 1.0:
        bits.append(f"logged out {dur_text(o)}")
    now_at = story.get("now_at") or f"{prep(story['now_map'])} {story['now_map']}"
    return "Since the run: " + ", ".join(bits) + f". Now {now_at}."


def before_plain(story: Mapping[str, Any]) -> str:
    """The plain line in front of P3's "Before it"."""
    p, o = story["played_minutes"], story["out_minutes"]
    if p < 1.0 and o < 1.0:
        return "Straight after the run before."
    if p < 1.0:
        return f"Not played, logged out {dur_text(o)} before it."
    if o < 1.0:
        return f"Played {dur_text(p)} before it."
    return f"Played {dur_text(p)}, logged out {dur_text(o)} before it."


def sum_check(story: Mapping[str, Any]) -> dict[str, Any]:
    """The plain line's played and logged out against the detail's own sum (the report's check)."""
    def plain(minutes: float) -> str:
        return "0" if minutes < 1.0 else "%d %s" % _plain_number(minutes)

    def detail(kind_is_out: bool) -> tuple[str, list[str]]:
        terms: list[str] = []
        by_unit: dict[str, int] = collections.defaultdict(int)
        for p in story["parts"]:
            if (p["kind"] == "out") != kind_is_out:
                continue
            n, u = p.get("display") or (None, None)
            if n is None:
                if p["minutes"] < 1.0:
                    terms.append("under a minute")
                    continue
                n, u = _plain_number(p["minutes"])
            if n == 0:
                terms.append("under a minute")
                continue
            terms.append(f"{n} {u}")
            by_unit[u] += n
        total = " + ".join(f"{v} {u}" for u, v in by_unit.items()) if by_unit else "0"
        return total, terms

    pl, po = plain(story["played_minutes"]), plain(story["out_minutes"])
    (dl, tl), (do, to) = detail(False), detail(True)
    if not story["parts"] and story["window_minutes"] < 1.0:
        verdict = "equal (window under a minute)"
    elif not story["covered"]:
        verdict = '"The last of it:" (plain line larger)'
    else:
        verdict = "equal" if (pl == dl and po == do) else "NOT EQUAL"
    return {"plain_played": pl, "plain_out": po, "detail_played": dl, "detail_out": do,
            "detail_played_terms": tl, "detail_out_terms": to, "verdict": verdict}


__all__ = ["Study", "study_for", "KR_MAPS", "MAP_TAKES_IN", "OPEN_MAP", "BAR_PX_PER_PCT", "TABLE_SHOWN", "CREATURES_SHOWN", "KR_ITEM",
           "prep", "local", "day_hhmm", "day_only", "hhmm", "dur_text", "dur_words", "blocks_of_25", "full_blocks",
           "block_summary", "since_plain", "before_plain", "sum_check"]
