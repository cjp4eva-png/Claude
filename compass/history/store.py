"""The price history store: every price row that cannot be recreated, kept per item.

    <root>/daily/<item id>.jsonl.gz      one line per UTC day
    <root>/hourly/<item id>.jsonl.gz     one line per hour
    <root>/minute/<item id>.jsonl.gz     one line per minute
    <root>/raw/<item id>.jsonl.gz        one line per reading
    <root>/manifest.json                 the store's own index

Compass's own price history is the folded series (series.py), which starts on 10
September 2026, the day the recorder did.  Everything before that exists only
outside it: GW2EI's eight weeks (28 Jul to 23 Sep 2026) at day, hour, minute and
reading, and DataWars2's daily rows back to 12 Oct 2012.  Neither can be asked
for again once it is gone - GW2EI no longer runs, and a site can close - so both
are written here once and kept (THE list items 184 and 185).

Each line is one moment of one item from one source:

    {"at": "2026-07-28" | "2026-07-28T18:00:00Z", "source": "gw2ei" | "datawars2",
     "buy": ..., "sell": ..., "buy_qty": ..., "sell_qty": ..., "sold": ..., "bought": ...,
     ...every field the source gave, under the source's own name, with its own value}

The first eight are the store's own words for what every chart needs; they are
filled from the source's fields by the tool that reads it and are null where the
source says nothing.  Everything after them is the source's row as it came:
nothing thrown away, nothing invented.  A day DataWars2 answered twice keeps the
row it read more often and carries the other under "twins", whole.

A file holds its lines sorted by moment, one line per ("at", "source"): the two
sources sit side by side on the days both hold.  Writing again replaces a line
only with an equal or a richer one (as many source fields or more), never with
fewer, and a file whose lines did not change is not written at all - a second run
over the same source leaves every file byte for byte as it was.

The manifest says, per item, kind and source, the first and last moment, the
lines, the source's row count when it was read, and when; per file, its bytes and
sha256.  It is saved whole every two thousand items, and every write between two
saves is appended to manifest.journal.jsonl first, so a run stopped at any moment
loses nothing it wrote and continues where it was.

A file is forced to the disk before it takes its name, and its journal line comes
after that, so even a power cut leaves every named file whole (history 1b).  A stop
between the two leaves the entry with the old file's size and sha256: the same line
again brings the same lines, and a write whose lines did not change takes the file's
own size and sha256, so the manifest and the NAS copy follow the file (history 1d).  As a
second net, a tool opening the store checks the files the journal names against
their sha256, and a tool about to write into a file that does not read - named by the
journal or saved long ago (history 1c) - meets it there: either way the file is set
aside beside itself as <name>.damaged-<UTC time>, its bytes kept, the manifest forgets
the item for every source whose lines it held, and the item is read again into a fresh
file while the run goes on.  The manifest keeps a record of each file set aside, and
``status`` names it, with the line to run, until the item is whole again.  A look never
moves a file and never stops on one.

With a NAS folder named, every file is copied there as it is finished, beside a
manifest of its own (with its own list of field names), both checked by size and
sha256, and never removed or replaced by a file holding less (item 184: the NAS
is the permanent record) - nor by one lacking a source whose lines its copy holds,
however many more lines it has (history 1e), nor by one holding fewer lines of any
one source than its copy (block 38): such a file waits, named by ``status`` as not
there yet, until the other tool's line puts those lines back.  A damaged file's NAS
copy is left as it is.
"""

from __future__ import annotations

import datetime as _dt
import gzip
import hashlib
import io
import json
import os
import re
import shutil
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping

from gw2api.errors import GW2Error

from ..words import counted

#: The four resolutions, finest last.
KINDS = ("daily", "hourly", "minute", "raw")
#: Where the lines come from.
SOURCES = ("datawars2", "gw2ei")
#: The store's own words on every line, in the order they are written.
COMMON = ("at", "source", "buy", "sell", "buy_qty", "sell_qty", "sold", "bought")
#: A day DataWars2 answered more than once: the rows not kept as the line, whole.
TWINS = "twins"

MANIFEST = "manifest.json"
JOURNAL = "manifest.journal.jsonl"
#: How many item writes the journal holds before the manifest is saved whole: every write is in the
#: journal the moment it is made, so this only sets how often 30 MB of manifest is rewritten.
CHECKPOINT_EVERY = 2000
#: A file being written; never ".tmp", which the programs' leftover sweeps take away.
WRITING = ".writing"
#: A file on its way to the NAS.
COPYING = ".copying"

GUARD_ENV = "COMPASS_PATHS_ONLY_UNDER"


class OutsideTheTestFolder(PermissionError):
    """A history path outside the folder the tests may touch, while they run."""


def refuse_outside_the_guard(path: str | os.PathLike[str], what: str) -> Path:
    """The path, or a refusal while COMPASS_PATHS_ONLY_UNDER names a folder it is not in.

    The history tools write only where they are told: ``--into`` and ``--nas`` have no
    default.  While the tests run, even a told path must lie inside their folder - a test
    of 17 September wrote over the real Black Box archive on the NAS through a default
    nobody had named (tests-refuse-every-real-path).
    """
    path = Path(path)
    guard = os.environ.get(GUARD_ENV)
    if guard:
        inside = os.path.normcase(os.path.abspath(path))
        folder = os.path.normcase(os.path.abspath(guard))
        if inside != folder and not inside.startswith(folder.rstrip("\\/") + os.sep):
            raise OutsideTheTestFolder(f"{what} outside {guard} is refused while the tests run: {path}")
    return path


# ------------------------------------------------------------------ moments --

_STAMP = re.compile(r"^(\d{4}-\d{2}-\d{2})(?:[T ](\d{2}:\d{2}:\d{2})(?:\.(\d+))?)?\s*(Z|[+-]\d{2}:?\d{2})?$")


def moment(text: str, *, day: bool = False) -> str:
    """A source's time as the store's "at": the UTC day for daily lines, else ISO UTC.

    "2026-08-01T03:15:54.6709377+00:00" -> "2026-08-01T03:15:54.6709377Z" (every digit
    the source gave kept, trailing zeros dropped); "2012-10-13T00:00:01.000Z" with
    ``day`` -> "2012-10-13".  A time off UTC is moved to UTC first.
    """
    text = str(text).strip()
    found = _STAMP.match(text)
    if found is None:
        raise ValueError(f"not a time the history store knows: {text!r}")
    date, clock, fraction, zone = found.groups()
    if zone not in (None, "Z", "+00:00", "+0000", "-00:00", "-0000"):
        parsed = _dt.datetime.fromisoformat(f"{date}T{clock or '00:00:00'}{'.' + fraction[:6] if fraction else ''}"
                                            f"{zone if ':' in zone else zone[:3] + ':' + zone[3:]}")
        parsed = parsed.astimezone(_dt.timezone.utc)
        date, clock = parsed.strftime("%Y-%m-%d"), parsed.strftime("%H:%M:%S")
        fraction = f"{parsed.microsecond:06d}" if parsed.microsecond else None
    if day:
        return date
    fraction = (fraction or "").rstrip("0")
    return f"{date}T{clock or '00:00:00'}{'.' + fraction if fraction else ''}Z"


def at_key(at: str) -> tuple[str, str]:
    """The order of two moments of one kind: a plain string sort puts "54Z" after "54.5Z"."""
    base, _, fraction = str(at).rstrip("Z").partition(".")
    return base, fraction.ljust(9, "0")


def source_fields(line: Mapping[str, Any]) -> list[str]:
    """The names the source gave on this line: everything but the store's own words."""
    return [name for name in line if name not in COMMON and name != TWINS]


def richness(line: Mapping[str, Any]) -> int:
    return len(source_fields(line))


# -------------------------------------------------------------------- files --

def encode(line: Mapping[str, Any]) -> bytes:
    return (json.dumps(line, separators=(",", ":"), ensure_ascii=False) + "\n").encode("utf-8")


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def write_lines(path: Path, lines: Iterable[Mapping[str, Any]]) -> tuple[str, int]:
    """The lines into ``path``, compressed, whole or not at all.  (sha256, bytes).

    The gzip header carries no time, so the same lines always make the same bytes: a
    second run that changes nothing can be told apart from one that does by the hash.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + WRITING)
    digest = hashlib.sha256()
    with open(temporary, "wb") as raw:
        with gzip.GzipFile(filename="", mode="wb", fileobj=_Hashing(raw, digest), compresslevel=6,
                           mtime=0) as packed:
            chunk: list[bytes] = []
            held = 0
            for line in lines:
                text = encode(line)
                chunk.append(text)
                held += len(text)
                if held >= 1024 * 1024:
                    packed.write(b"".join(chunk))
                    chunk, held = [], 0
            if chunk:
                packed.write(b"".join(chunk))
        size = raw.tell()
        raw.flush()
        os.fsync(raw.fileno())                     # on the disk before it takes its name (history 1b)
    from gw2api.storage import replace_patiently

    replace_patiently(temporary, path)
    return digest.hexdigest(), size


class _Hashing(io.RawIOBase):
    """A file that hashes what passes through it on the way to the disk."""

    def __init__(self, raw: Any, digest: Any) -> None:
        super().__init__()
        self.raw = raw
        self.digest = digest

    def writable(self) -> bool:
        return True

    def write(self, data: Any) -> int:
        self.digest.update(data)
        return self.raw.write(data)


class UnreadableFile(GW2Error):
    """A history file that is not what the store writes.  A writer sets it aside itself and reads
    its item again (history 1c); nothing tells anyone to do that by hand."""

    def __init__(self, path: Path, why: str) -> None:
        super().__init__(f"The history file {path} cannot be read ({why}).")
        self.path = Path(path)
        self.why = why


def read_what_it_can(path: Path) -> tuple[list[dict[str, Any]], str]:
    """(the lines one file holds, "" or why the rest cannot be read).  No file is no lines.

    A file that is not what the store writes - zeros, half a file, an empty file, bad bytes -
    gives the lines before the damage and the reason: "not a gzip file", "it ends too soon",
    "it is empty", "its packed bytes are damaged", "a line in it is not whole".  The store never
    writes an empty file: even no lines have a gzip header."""
    lines: list[dict[str, Any]] = []
    if not path.is_file():
        return lines, ""
    try:
        if path.stat().st_size == 0:
            return lines, "it is empty"
        with gzip.open(path, "rt", encoding="utf-8") as handle:
            for text in handle:
                if text.strip():
                    lines.append(json.loads(text))
        return lines, ""
    except gzip.BadGzipFile as exc:
        return lines, "not a gzip file" if "Not a gzipped file" in str(exc) else "its packed bytes are damaged"
    except EOFError:
        return lines, "it ends too soon"
    except zlib.error:
        return lines, "its packed bytes are damaged"
    except (ValueError, UnicodeDecodeError):
        return lines, "a line in it is not whole"


def read_lines(path: Path) -> list[dict[str, Any]]:
    """Every line of one file; no file is no lines; a file that is not what the store writes
    raises UnreadableFile, a sentence naming it (never a bare traceback)."""
    lines, why = read_what_it_can(path)
    if why:
        raise UnreadableFile(path, why)
    return lines


# ----------------------------------------------------------------- manifest --

def _now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


class Manifest:
    """The store's index: manifest.json, saved whole, plus the journal of writes since.

    ``items[item][kind]`` = {"file", "sha256", "bytes", "lines", "fields", "written_at",
    "sources": {source: {"first", "last", "lines", "rows", "field_set", "written_at"}}};
    ``field_sets`` = the lists of field names the lines carry, shared by index, so 28,000
    items of one shape cost one list; ``runs`` = what each tool's runs measured.
    """

    WHAT = ("The price history store's index (compass/history/store.py): per item, kind and source the first "
            "and last moment, the lines, the source's row count when it was read and when; per file its bytes "
            "and sha256.")

    def __init__(self, root: Path, *, log: Any = None) -> None:
        self.root = Path(root)
        self.log = log
        self.path = self.root / MANIFEST
        self.journal_path = self.root / JOURNAL
        self.data: dict[str, Any] = {"what": self.WHAT, "written_at": None, "items": {}, "field_sets": [],
                                     "runs": {}}
        self._sets: dict[tuple[str, ...], int] = {}
        self.pending = 0
        self.broken = ""
        #: manifest.json did not read and its last-good copy was used: set it aside at the next save.
        self._read_from_a_copy = False
        #: The (item, kind) entries the journal gave back: written since the last save, so
        #: the ones a power cut could have left behind their files (see ``HistoryStore``).
        self.from_journal: list[tuple[str, str]] = []
        self._load()

    # -- reading --

    def _load(self) -> None:
        if self.path.is_file() or self.path.with_name(MANIFEST + ".last-good").is_file():
            from ..wholefile import read_whole

            read = read_whole(self.path, what="the price history store's manifest", log=self.log)
            if isinstance(read.data, dict):
                self.data.update(read.data)
                self._read_from_a_copy = bool(read.broken)
            elif read.broken:
                self.broken = read.broken
        for index, names in enumerate(self.data.get("field_sets") or ()):
            self._sets[tuple(names)] = index
        if self.journal_path.is_file():
            with open(self.journal_path, encoding="utf-8") as handle:
                for text in handle:
                    try:
                        said = json.loads(text)
                    except ValueError:
                        continue                   # a line cut by a stop mid-write: the write it names is redone
                    self._apply(said)
                    if "item" in said:
                        self.from_journal.append((str(said["item"]), str(said["kind"])))

    def _apply(self, said: Mapping[str, Any]) -> None:
        if "field_set" in said:
            names = list(said["field_set"])
            if tuple(names) not in self._sets:
                self._sets[tuple(names)] = len(self.data["field_sets"])
                self.data["field_sets"].append(names)
        elif "run" in said:
            self.data["runs"][str(said["run"])] = said.get("value")
        elif "item" in said:
            self.data["items"].setdefault(str(said["item"]), {})[str(said["kind"])] = said["entry"]
        elif "forget" in said:
            self._drop(said["forget"]["item"], said["forget"]["kind"])
        elif "set_aside" in said:
            self.data.setdefault("set_aside", []).append(dict(said["set_aside"]))

    def _drop(self, item: int | str, kind: str) -> None:
        kinds = self.data["items"].get(str(item)) or {}
        kinds.pop(kind, None)
        if not kinds:
            self.data["items"].pop(str(item), None)

    def entry(self, item: int | str, kind: str) -> dict[str, Any] | None:
        return (self.data["items"].get(str(item)) or {}).get(kind)

    def source(self, item: int | str, kind: str, source: str) -> dict[str, Any] | None:
        entry = self.entry(item, kind)
        return (entry or {}).get("sources", {}).get(source)

    def fields_of(self, index: int | None) -> list[str]:
        sets = self.data.get("field_sets") or []
        return list(sets[index]) if index is not None and 0 <= index < len(sets) else []

    def run(self, name: str) -> dict[str, Any]:
        return dict(self.data["runs"].get(name) or {})

    def forget(self, item: int | str, kind: str, *, lasting: bool = False) -> None:
        """An entry whose file is not what it says: the item is read again.  ``lasting``: a writer's
        forgetting, written to the journal first, so a run that dies before the manifest's next save
        never brings the entry back (history 1c: an entry saved long ago would call the set-aside
        item done again).  A look forgets in memory only: it writes nothing."""
        if lasting:
            self._journal({"forget": {"item": str(item), "kind": kind}})
        self._drop(item, kind)
        self.pending += 1

    def note_set_aside(self, record: Mapping[str, Any]) -> None:
        """A file a writer set aside: kept in the manifest, so ``status`` names it until its item is whole."""
        said = {"set_aside": dict(record)}
        self._journal(said)
        self._apply(said)
        self.pending += 1

    def set_aside_files(self) -> list[dict[str, Any]]:
        return list(self.data.get("set_aside") or ())

    # -- writing --

    def _journal(self, said: Mapping[str, Any]) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        with open(self.journal_path, "ab") as handle:
            handle.write(encode(said))

    def field_set(self, names: Iterable[str]) -> int:
        names = tuple(names)
        index = self._sets.get(names)
        if index is None:
            said = {"field_set": list(names)}
            self._journal(said)
            self._apply(said)
            index = self._sets[names]
        return index

    def set_entry(self, item: int | str, kind: str, entry: Mapping[str, Any]) -> None:
        said = {"item": str(item), "kind": kind, "entry": dict(entry)}
        self._journal(said)
        self._apply(said)
        self.pending += 1

    def set_run(self, name: str, value: Mapping[str, Any]) -> None:
        said = {"run": name, "value": dict(value)}
        self._journal(said)
        self._apply(said)

    def checkpoint(self) -> tuple[int, str]:
        """The whole manifest saved, a last-good copy beside it, and the journal it now holds emptied;
        (bytes, sha256) of what was written.

        Written compact, not indented: with every item's four kinds it is tens of megabytes,
        saved twice every two thousand items and again on the NAS.  A cut file is never read
        as the whole of it (wholefile.read_whole takes the last-good copy).
        """
        from ..wholefile import LAST_GOOD, set_aside

        self.data["written_at"] = _now()
        self.root.mkdir(parents=True, exist_ok=True)
        text = json.dumps(self.data, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        if self._read_from_a_copy:
            set_aside(self.path, log=self.log)            # the cut file kept, every byte, before the save
            self._read_from_a_copy = False
        for target in (self.path, self.path.with_name(self.path.name + LAST_GOOD)):
            temporary = target.with_name(target.name + WRITING)
            with open(temporary, "wb") as out:
                out.write(text)
                out.flush()
                os.fsync(out.fileno())
            from gw2api.storage import replace_patiently

            replace_patiently(temporary, target)
        if self.journal_path.is_file():
            self.journal_path.unlink()
        self.pending = 0
        return len(text), hashlib.sha256(text).hexdigest()


# ---------------------------------------------------------------------- NAS --

@dataclass
class NasCopy:
    """The NAS's copy of the store: every finished file, never removed, never given less - fewer lines, a
    file lacking a source its copy holds, or fewer lines of any one source."""

    root: Path
    log: Any = None
    #: The store's own manifest, whose field-name lists the entries point into.
    local: Manifest | None = None
    manifest: Manifest = field(init=False)
    copied: int = 0
    refused: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    down: str = ""
    #: The files refused in this run: a refusal is said once per file per run (history 1c), however many
    #: times the file is offered - by its write and again by the catch-up at the end.
    refused_files: set[str] = field(default_factory=set)

    #: Set in a NAS manifest whose entries point into its own list of field names.
    OWN_FIELD_SETS = "field_sets_are_its_own"

    def __post_init__(self) -> None:
        self.root = Path(self.root)
        self.manifest = Manifest(self.root, log=self.log)
        self._repair_field_sets()

    def _say(self, level: str, message: str) -> None:
        if self.log is not None:
            getattr(self.log, level)("%s", message)

    def own(self, entry: Mapping[str, Any]) -> dict[str, Any]:
        """A store entry as the NAS manifest keeps it: its field-name list numbered in the NAS's own list.

        The store's entries say "field_set": <number> into the store manifest's list, which
        28,000 items share.  History 1 copied the numbers but not the list, so the NAS copy
        alone could not name a single field (the check of caffc04, Finding 3).
        """
        mine = dict(entry)
        sources = {}
        for source, said in (entry.get("sources") or {}).items():
            said = dict(said)
            if said.get("field_set") is not None and self.local is not None:
                said["field_set"] = self.manifest.field_set(self.local.fields_of(said["field_set"]))
            sources[source] = said
        mine["sources"] = sources
        return mine

    def _repair_field_sets(self) -> None:
        """A NAS manifest made before its entries had their own field lists: numbered again from the store's
        manifest where the file is the same file (the same sha256); an entry whose file differs is copied again
        by the catch-up, which writes it anew."""
        data = self.manifest.data
        if data.get(self.OWN_FIELD_SETS) or self.local is None:
            return
        if data["items"]:
            for item, kinds in data["items"].items():
                for kind, entry in list(kinds.items()):
                    local = self.local.entry(item, kind) or {}
                    if local.get("sha256") == entry.get("sha256"):
                        kinds[kind] = {**self.own(local), "copied_at": entry.get("copied_at")}
                    else:
                        kinds[kind] = {**entry, "sources": {s: {**v, "field_set": None}
                                                            for s, v in (entry.get("sources") or {}).items()}}
            self.manifest.pending += 1
        data[self.OWN_FIELD_SETS] = True

    def held(self, kind: str, item: int | str, target: Path) -> tuple[int, int, dict[str, int]] | None:
        """(lines, fields, {source: lines}) of the NAS's file, from its manifest while the size agrees and
        the entry names each source's lines, else read from the file and counted per source.

        A NAS file that does not read is set aside beside itself (<name>.damaged-<UTC time>,
        every byte kept) and counts as not there: the NAS is never left holding less than a
        good copy, and nothing on it is ever deleted."""
        if not target.is_file():
            return None
        entry = self.manifest.entry(item, kind)
        if entry and int(entry.get("bytes") or -1) == target.stat().st_size:
            sources = self._source_lines(entry)
            if sources is not None:
                return int(entry.get("lines") or 0), int(entry.get("fields") or 0), sources
        try:
            lines = read_lines(target)
        except UnreadableFile:
            from gw2api.storage import replace_patiently

            aside = HistoryStore._aside_name(target)
            replace_patiently(target, aside)
            self._say("warning", f"The NAS copy of {kind}/{target.name} could not be read: it was set aside as "
                                 f"{kind}/{aside.name} and a good copy takes its place.")
            return None
        by_source: dict[str, int] = {}
        for line in lines:
            by_source[str(line.get("source"))] = by_source.get(str(line.get("source")), 0) + 1
        return len(lines), sum(richness(line) for line in lines), by_source

    @staticmethod
    def _source_lines(entry: Mapping[str, Any]) -> dict[str, int] | None:
        """{source: lines} as a NAS entry says it; None when it does not say it whole - a source without its
        lines, or sources whose lines do not add up to the entry's - and the NAS's file is read instead."""
        sources = entry.get("sources")
        if not isinstance(sources, Mapping) or not sources:
            return None
        said: dict[str, int] = {}
        for source, value in sources.items():
            if not isinstance(value, Mapping) or not isinstance(value.get("lines"), int):
                return None
            said[str(source)] = int(value["lines"])
        return said if sum(said.values()) == int(entry.get("lines") or 0) else None

    def copy(self, kind: str, item: int | str, local: Path, entry: Mapping[str, Any]) -> bool:
        """One finished file to the NAS: refused when the NAS holds more, or holds a source's lines this file
        lacks (history 1e), or holds more lines of any one source than this file (block 38); checked before it
        takes the name."""
        if self.down:
            return False
        name = f"{kind}/{item}.jsonl.gz"
        target = self.root / kind / f"{item}.jsonl.gz"
        try:
            there = self.held(kind, item, target)
            if there is not None:
                lines, fields, sources = there
                mine = {str(s): int((v or {}).get("lines") or 0) for s, v in (entry.get("sources") or {}).items()}
                # A file with more lines can still lack a source: after a disk fault the pull's DataWars2-only
                # file would have replaced the NAS's only good copy of GW2EI's days (the check of e981048,
                # Finding 1).  Whose lines are compared, not only how many.
                lacking = sorted(s for s, n in sources.items() if n > 0 and mine.get(s, 0) <= 0)
                # ...and a file holding every source can still hold fewer lines of one of them: a later pull's file
                # with more DataWars2 days than the copy and fewer of GW2EI's (block 38, section 3; the check of
                # fd67704, his 60).  Checked after the two rules above, so a file is refused by one sentence only.
                fewer = sorted(s for s, n in sources.items() if 0 < mine.get(s, 0) < n)
                said = ""
                if int(entry["lines"]) < lines or int(entry["fields"]) < fields:
                    said = (f"refused: the NAS copy of {name} holds {counted(lines, 'line')} and "
                            f"{counted(fields, 'source field')}; this file holds {counted(int(entry['lines']), 'line')} "
                            f"and {counted(int(entry['fields']), 'source field')}. The NAS is never given a shorter "
                            f"file.")
                elif lacking:
                    said = (f"refused: the NAS copy of {name} holds {whose_lines(lacking)} and this file does not. "
                            f"The NAS is never given a file that lacks a source its copy holds.")
                elif fewer:
                    source = fewer[0]
                    said = (f"refused: the NAS copy of {name} holds {sources[source]:,} "
                            f"{SOURCE_WORDS.get(source, source)} lines and this file {mine[source]:,}. The NAS is never "
                            f"given a file that holds fewer lines of a source than its copy.")
                if said:
                    if name in self.refused_files:
                        return False                   # said once already in this run
                    self.refused_files.add(name)
                    self.refused.append(said)
                    self._say("warning", said)
                    return False
                if (lines, fields) == (int(entry["lines"]), int(entry["fields"])) and \
                        (self.manifest.entry(item, kind) or {}).get("sha256") == entry.get("sha256"):
                    return True                    # already there, the same bytes
            target.parent.mkdir(parents=True, exist_ok=True)
            moving = target.with_name(target.name + COPYING)
            shutil.copyfile(local, moving)
            size, digest = moving.stat().st_size, sha256_of(moving)
            if size != int(entry["bytes"]) or digest != entry["sha256"]:
                said = (f"the copy of {name} did not match on the NAS ({size:,} bytes, sha256 {digest[:12]}; "
                        f"wanted {int(entry['bytes']):,}, {str(entry['sha256'])[:12]}): the NAS's file is untouched")
                self.failed.append(said)
                self._say("error", said)
                moving.unlink(missing_ok=True)
                return False
            from gw2api.storage import replace_patiently

            replace_patiently(moving, target)
            if target.stat().st_size != size:
                said = f"the NAS's {name} is {target.stat().st_size:,} bytes after the copy, not {size:,}"
                self.failed.append(said)
                self._say("error", said)
                return False
        except OSError as exc:
            self.down = f"the NAS at {self.root} did not take {name}: {exc}"
            self._say("warning", self.down + "; the copies wait for the catch-up at the end of the run")
            return False
        self.manifest.set_entry(item, kind, {**self.own(entry), "copied_at": _now()})
        self.copied += 1
        return True

    def checkpoint(self) -> None:
        """The NAS's manifest saved whole - its own field lists in it - and checked like every other file:
        both copies read back, their size and sha256 the bytes written."""
        if self.down or not self.manifest.pending:
            return
        self.manifest.data[self.OWN_FIELD_SETS] = True
        try:
            size, digest = self.manifest.checkpoint()
            for path in (self.manifest.path, self.manifest.path.with_name(MANIFEST + ".last-good")):
                if path.stat().st_size != size or sha256_of(path) != digest:
                    said = (f"the NAS's {path.name} did not read back as written ({path.stat().st_size:,} bytes; "
                            f"wanted {size:,})")
                    self.failed.append(said)
                    self._say("error", said)
        except OSError as exc:
            self.down = f"the NAS at {self.root} did not take the manifest: {exc}"
            self._say("warning", self.down)


# -------------------------------------------------------------------- store --

@dataclass
class Written:
    """What one write did to one file."""

    added: int = 0
    replaced: int = 0
    #: Lines a poorer row did not replace.
    kept: int = 0
    same: int = 0
    changed: bool = False
    lines: int = 0


#: The mark of the one tool writing a store.
LOCK = "writing.lock"
#: The tool that writes each source's lines, and the source's name, as a sentence says them.
TOOL_OF = {"gw2ei": "the GW2EI import", "datawars2": "the DataWars2 pull"}
SOURCE_WORDS = {"gw2ei": "GW2EI", "datawars2": "DataWars2"}
#: The line he runs to put a source's lines back.
LINE_OF = {"gw2ei": "the GW2EI import line", "datawars2": "the DataWars2 pull line"}


def whose_lines(sources: Iterable[str]) -> str:
    """"GW2EI's lines", "DataWars2's and GW2EI's lines"."""
    return " and ".join(f"{SOURCE_WORDS.get(s, s)}'s" for s in sources) + " lines"


def lines_to_run(sources: Iterable[str]) -> str:
    """"the GW2EI import line", "the DataWars2 pull line and the GW2EI import line"."""
    return " and ".join(LINE_OF.get(s, s) for s in sources)


class StoreBusy(RuntimeError):
    """Another tool is writing this store: two would save their manifests over each other."""


class HistoryStore:
    """The store at one root, and its NAS copy when one is named."""

    def __init__(self, root: str | os.PathLike[str], *, nas: str | os.PathLike[str] | None = None,
                 log: Any = None, now: Callable[[], str] = _now, writer: str = "",
                 say: Callable[[str], None] | None = None) -> None:
        """The store at ``root``.  ``writer`` names the tool that will write it: the store is
        marked as that tool's before anything is read, and only a writer sets damaged files
        aside (a look such as ``status`` changes nothing).  ``say`` puts a sentence on the
        screen and in the tool's log; without it, sentences go to ``log``."""
        self.root = refuse_outside_the_guard(root, "a history store")
        nas_root = refuse_outside_the_guard(nas, "a NAS copy of the history store") if nas else None
        self.log = log
        self.now = now
        self.say = say
        #: The source whose lines the writing tool reads ("gw2ei", "datawars2"; "" for a look).
        self.writer_source = next((s for s, tool in TOOL_OF.items() if tool == writer), "")
        self._locked: Path | None = None
        if writer:
            self.lock(writer)
        try:
            self.manifest = Manifest(self.root, log=log)
            if self.manifest.broken:
                raise ValueError(f"the manifest of the history store at {self.root} does not read and has no "
                                 f"whole copy ({self.manifest.broken}); nothing is written over it")
            #: The files set aside by this store: [(kind/item, the name they were given)].
            self.set_aside: list[tuple[str, str]] = []
            #: What a look found not holding what the journal says: named by status, never renamed by a look.
            self.unreadable: list[dict[str, Any]] = []
            self.redo = self._files_behind_their_journal()
            self.nas = NasCopy(nas_root, log=log, local=self.manifest) if nas_root else None
        except BaseException:
            self.unlock()
            raise

    def _tell(self, sentence: str) -> None:
        if self.say is not None:
            self.say(sentence)
        elif self.log is not None:
            self.log.warning("%s", sentence)

    def lock(self, tool: str) -> None:
        """One tool writes a store at a time.

        Each tool holds the manifest in memory and saves it whole: the import and the pull
        run together on one store would save over each other's writes.  The mark is a file
        holding the tool, its process and when it started; one left by a run that has ended
        (its process gone, or the number now another program's) is taken over.
        """
        from ..processes import look_at

        self.root.mkdir(parents=True, exist_ok=True)
        path = self.root / LOCK
        for _ in range(3):
            try:
                handle = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                try:
                    held = json.loads(path.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    held = {}
                running = look_at(held.get("pid")) if isinstance(held, dict) else None
                since = _dt.datetime.fromisoformat(str(held.get("since")).replace("Z", "+00:00")) \
                    if isinstance(held, dict) and held.get("since") else None
                if running is not None and not (running.started_at and since
                                                and running.started_at > since + _dt.timedelta(seconds=2)):
                    raise StoreBusy(f"{held.get('tool') or 'another tool'} is writing this store (process "
                                    f"{held.get('pid')}, since {held.get('since')}): one tool at a time. Run this "
                                    f"again when it has finished.")
                path.unlink(missing_ok=True)                   # a mark left by a run that has ended
                continue
            with os.fdopen(handle, "w", encoding="utf-8") as out:
                json.dump({"tool": tool, "pid": os.getpid(), "since": _now()}, out)
            self._locked = path
            return
        raise StoreBusy(f"could not mark the store at {self.root} as being written")

    def unlock(self) -> None:
        if self._locked is not None:
            self._locked.unlink(missing_ok=True)
            self._locked = None

    def _files_behind_their_journal(self) -> list[str]:
        """The files written since the last manifest save that do not hold what the journal says.

        A stop - Ctrl+C, a closed window, a crash of the program - loses nothing: every file
        is on the disk and renamed into place before its journal line is written.  Should a
        power cut or a failing disk still leave a file that does not hold what its journal
        line says, the entries the journal gave back (at most one save's worth) are checked
        against their files' sha256 when a store opens.  A writer sets such a file aside
        (``_set_aside``) and its item is read again into a fresh file.  A look (no writer)
        renames nothing: it leaves the item out of what it counts and names it (``not_whole``).
        """
        redo: list[str] = []
        for item, kind in dict.fromkeys(self.manifest.from_journal):
            entry = self.manifest.entry(item, kind) or {}
            if not entry.get("sha256"):
                continue
            path = self.root / entry["file"]
            if path.is_file() and path.stat().st_size == int(entry.get("bytes") or -1) \
                    and sha256_of(path) == entry["sha256"]:
                continue
            redo.append(f"{kind}/{item}")
            if self._locked is None:
                self.unreadable.append({"kind": kind, "item": str(item), "sources": self._held(entry),
                                        "aside": None, "why": "it does not hold what the manifest's journal says"})
                self.manifest.forget(item, kind)
                continue
            self._set_aside(kind, item, path, "did not hold what the manifest's journal says (a power cut or a "
                                              "stopped run)")
        return redo

    @staticmethod
    def _held(entry: Mapping[str, Any]) -> list[str]:
        """The sources whose lines a file held, by its manifest entry."""
        sources = entry.get("sources") or {}
        held = sorted(s for s, v in sources.items() if int((v or {}).get("lines") or 0) > 0)
        return held or sorted(sources)

    def _set_aside(self, kind: str, item: int | str, path: Path, how: str) -> None:
        """A writer's answer to a file that does not hold what the store says, or does not read at all.

        The file is moved aside beside itself as <name>.damaged-<UTC time>, every byte kept, never
        deleted; the manifest forgets the item - for every source whose lines the file held, so no
        tool calls it "already there" - and keeps a record of it, which ``status`` names until the
        item is whole again.  The forgetting and the record reach the journal before the rename: a
        run that dies between the two finds the item not read, and meets the file again - whose lines it
        held then comes from the earlier records (history 1d).  The sentence names the file, where it
        went, whose lines it held and which tool's line puts them back (history 1c: any file, named by
        the journal or not; nobody is ever told to set a file aside by hand).
        """
        entry = self.manifest.entry(item, kind) or {}
        held = self._held(entry)
        if not any(int((value or {}).get("lines") or 0) > 0 for value in (entry.get("sources") or {}).values()):
            # The entry names no source with lines: the item was forgotten already - a run stopped between the
            # record and the rename left the file under its name (the check of 36f4a6e, Finding 3).  Whose lines
            # it held is what the earlier records say is still missing, so the sentence and the new record say it.
            held = self._still_missing(kind, item) or held
        name = f"{kind}/{item}"
        aside = self._aside_name(path) if path.is_file() else None
        self.manifest.forget(item, kind, lasting=True)
        self.manifest.note_set_aside({"kind": kind, "item": str(item), "sources": held, "at": _now(),
                                      "aside": f"{kind}/{aside.name}" if aside else None, "why": how})
        if aside is not None:
            from gw2api.storage import replace_patiently

            replace_patiently(path, aside)
            self.set_aside.append((name, f"{kind}/{aside.name}"))
            said = f"The history file {name} {how}: it was set aside as {kind}/{aside.name} and the item is read again."
        else:
            said = (f"The history file {name} that the manifest's journal names is not there (a power cut or a "
                    f"stopped run): the item is read again.")
        mine = [s for s in held if s == self.writer_source]
        others = [s for s in held if s != self.writer_source]
        if mine:
            said += f" It held {whose_lines(mine)}: {TOOL_OF.get(mine[0], mine[0])} reads them again."
        if others:
            said += (f" It held {whose_lines(others)}{' too' if mine else ''}: run {lines_to_run(others)} again to put "
                     f"them back (it skips every item already whole, so the rerun is quick).")
        self._tell(said)

    def _records(self) -> dict[tuple[str, str], list[dict[str, Any]]]:
        """Every record of a file set aside, and a look's own finds, by (kind, item), oldest to newest."""
        records: dict[tuple[str, str], list[dict[str, Any]]] = {}
        for record in self.manifest.set_aside_files() + self.unreadable:
            records.setdefault((str(record["kind"]), str(record["item"])), []).append(record)
        return records

    def _still_missing(self, kind: str, item: int | str, records: list[dict[str, Any]] | None = None) -> list[str]:
        """The sources any record of this item held whose lines are not back yet (``done``)."""
        if records is None:
            records = self._records().get((kind, str(item)), [])
        held = {source for record in records for source in record.get("sources") or ()}
        return sorted(source for source in held if not self.done(kind, item, source))

    def not_whole(self) -> list[dict[str, Any]]:
        """The files set aside (or, to a look, not holding what the journal says) whose items still lack
        some source's lines: {"kind", "item", "aside", "missing": [sources]}, the newest record of each.

        ``missing`` is the union over ALL the item's records, oldest to newest, of the sources not back yet:
        an item is named until every source any record held is back (history 1d: a newer record that held
        no source - the file met again after a stop between the record and the rename - hid an older one's)."""
        found = []
        for (kind, item), records in self._records().items():
            missing = self._still_missing(kind, item, records)
            if missing:
                found.append({**records[-1], "missing": missing})
        return found

    @staticmethod
    def _aside_name(path: Path) -> Path:
        stamp = _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        aside = path.with_name(f"{path.name}.damaged-{stamp}")
        n = 1
        while aside.exists():
            n += 1
            aside = path.with_name(f"{path.name}.damaged-{stamp}-{n}")
        return aside

    def file(self, kind: str, item: int | str) -> Path:
        if kind not in KINDS:
            raise ValueError(f"not a kind of the history store: {kind}")
        return self.root / kind / f"{int(item)}.jsonl.gz"

    def lines(self, kind: str, item: int | str) -> list[dict[str, Any]]:
        return read_lines(self.file(kind, item))

    def done(self, kind: str, item: int | str, source: str, rows: int | None = None) -> bool:
        """Whether the manifest shows this item read from this source (with ``rows`` rows)."""
        said = self.manifest.source(item, kind, source)
        return said is not None and (rows is None or int(said.get("rows", -1)) == int(rows))

    def write(self, kind: str, item: int | str, source: str, lines: Iterable[Mapping[str, Any]], *,
              rows: int, extra: Mapping[str, Any] | None = None) -> Written:
        """One source's lines for one item into its file; the manifest and the NAS copy after.

        ``rows`` is how many rows the source held for this item when it was read: the next
        run compares it with the source's count to know the item is done.  ``extra`` is kept
        on this source's manifest entry until its next write (the pull's "asked" count); the
        other sources' entries keep theirs.
        """
        path = self.file(kind, item)
        try:
            merged: list[dict[str, Any]] = read_lines(path)
        except UnreadableFile as exc:
            if self._locked is None:
                raise                                  # only a writer moves files; a bare store says why
            self._set_aside(kind, item, path, f"could not be read ({exc.why})")
            merged = []
        where = {(line["at"], line["source"]): index for index, line in enumerate(merged)}
        said = Written()
        for line in lines:
            line = dict(line)
            if line.get("source") != source:
                raise ValueError(f"a {line.get('source')!r} line handed in as {source!r}")
            key = (line["at"], source)
            index = where.get(key)
            if index is None:
                where[key] = len(merged)
                merged.append(line)
                said.added += 1
            elif merged[index] == line:
                said.same += 1
            elif richness(line) >= richness(merged[index]):
                merged[index] = line
                said.replaced += 1
            else:
                said.kept += 1
        said.changed = bool(said.added or said.replaced)
        said.lines = len(merged)
        before = self.manifest.entry(item, kind) or {}
        now = self.now()
        if said.changed:
            merged.sort(key=lambda line: (at_key(line["at"]), line["source"]))
            digest, size = write_lines(path, merged)
            written_at = now
        elif merged:
            # The lines did not change, so the file on the disk says its own size and sha256, never the entry
            # (history 1d; the check of 36f4a6e, Finding 1).  A stop between a file's rename and its journal
            # line - Ctrl+C, a kill, a power cut, about 18 ms of every item written - leaves the whole new file
            # under its name and the entry with the old file's size and sha256; the same line again brings the
            # same lines, and without this the entry kept the old ones for good and the NAS refused the file.
            # A stat and one sha256 of this one file: reached only by an item a stopped run had already
            # written, and by the pull's empty answer for an item whose file holds GW2EI's lines alone (a few
            # KB, asked twice) - never by an item written in the ordinary way, so the cost is nothing.
            digest, size = sha256_of(path), path.stat().st_size
            same = digest == before.get("sha256") and size == int(before.get("bytes") or 0)
            written_at = before.get("written_at") if same else now
        else:
            digest, size, written_at = before.get("sha256"), int(before.get("bytes") or 0), before.get("written_at")
        sources: dict[str, Any] = {}
        prior = before.get("sources") or {}
        for name in sorted({*prior, source, *(line["source"] for line in merged)}):
            was = prior.get(name) or {}
            summary = self._summary(merged, name)
            fresh = name == source and (said.changed or not was or int(was.get("rows", -1)) != int(rows))
            kept = dict(extra or {}) if name == source else {k: v for k, v in was.items() if k not in summary
                                                                and k not in ("rows", "written_at")}
            sources[name] = {**summary, "rows": int(rows) if name == source else was.get("rows"),
                             "written_at": now if fresh else was.get("written_at"), **kept}
        entry = {"file": f"{kind}/{int(item)}.jsonl.gz" if merged else None,
                 "sha256": digest if merged else None, "bytes": size if merged else 0, "lines": len(merged),
                 "fields": sum(richness(line) for line in merged), "written_at": written_at if merged else None,
                 "sources": sources}
        if entry != before:
            self.manifest.set_entry(item, kind, entry)
        if self.nas is not None and entry["sha256"]:
            self.nas.copy(kind, item, path, entry)
        if self.manifest.pending >= CHECKPOINT_EVERY:
            self.checkpoint()
        return said

    def _summary(self, merged: list[dict[str, Any]], source: str) -> dict[str, Any]:
        mine = [line for line in merged if line["source"] == source]
        names: dict[str, None] = {}
        for line in mine:
            for name in line:
                names.setdefault(name, None)
        return {"first": mine[0]["at"] if mine else None, "last": mine[-1]["at"] if mine else None,
                "lines": len(mine), "field_set": self.manifest.field_set(names) if mine else None}

    def checkpoint(self) -> None:
        self.manifest.checkpoint()
        if self.nas is not None:
            self.nas.checkpoint()

    def catch_up_the_nas(self) -> int:
        """Every file the NAS lacks or holds older, copied (never a shorter one).  Returns how many."""
        if self.nas is None:
            return 0
        self.nas.down = ""
        copied = 0
        for item, kinds in list(self.manifest.data["items"].items()):
            for kind, entry in kinds.items():
                if not entry.get("sha256"):
                    continue
                there = self.nas.manifest.entry(item, kind) or {}
                if there.get("sha256") == entry["sha256"]:
                    continue
                if self.nas.copy(kind, item, self.root / entry["file"], entry):
                    copied += 1
                if self.nas.down:
                    return copied
        self.nas.checkpoint()
        return copied

    def waiting_for_the_nas(self) -> int:
        if self.nas is None:
            return 0
        return sum(1 for item, kinds in self.manifest.data["items"].items() for kind, entry in kinds.items()
                   if entry.get("sha256") and (self.nas.manifest.entry(item, kind) or {}).get("sha256")
                   != entry["sha256"])


__all__ = ["KINDS", "SOURCES", "COMMON", "TWINS", "HistoryStore", "Manifest", "NasCopy", "Written", "moment",
           "at_key", "source_fields", "richness", "read_lines", "write_lines", "encode", "sha256_of",
           "refuse_outside_the_guard", "OutsideTheTestFolder", "CHECKPOINT_EVERY", "MANIFEST", "JOURNAL"]
