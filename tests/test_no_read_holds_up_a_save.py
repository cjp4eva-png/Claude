"""Step 6, block 6, section 3.1: no read of a file somebody else writes holds up their save.

Block 3 (7.3) routed the mirror's reads through ``compass.shared``, which opens a
file so that a rename over it still goes through.  Three readers were missed, and
the recorder went on logging "save retried":

* the publisher's own copy of a file it publishes - ``shutil.copyfile`` - which
  is how ``state/positions/latest.json``, written about once a second and
  published every five, made 25 saves retry between 00:02 and 03:10 on 18
  September;
* the publisher's read of every ``parts/<name>.json`` on the mirror, which is how
  "save retried file=position.json" happened at 02:44:02 on 18 September - one
  program's publisher rebuilding published.json while another replaced its part;
* the health window's read of a health file, which is how "save retried
  file=market-health.json" happened at 13:40:06 on 17 September.

None of the three the block named was the fault: the window's own position read
has gone through ``shared`` since block 3, and so has the viewer's copy refresh.
"""

from __future__ import annotations

import datetime as _dt
import json
import unittest
from pathlib import Path
from unittest import mock

from compass import health, nas, shared
from compass.publish import PARTS_DIRNAME, PUBLISHED_FILENAME, Part, Publisher, tree

from tests.compass_support import make_settings, temp_root


class Heard:
    def __init__(self) -> None:
        self.lines: list[str] = []

    def info(self, message: str, *args, **kw) -> None:  # noqa: ANN001
        self.lines.append(message % args if args else message)

    warning = error = debug = info


class WatchedShared:
    """Records every path opened the way a file somebody else may replace is opened."""

    def __init__(self) -> None:
        self.opened: list[str] = []

    def __enter__(self) -> "WatchedShared":
        self._open = shared.open_shared
        self._read = shared.read_bytes
        self._patches = [
            mock.patch.object(shared, "open_shared",
                              side_effect=lambda p: self.opened.append(str(p)) or self._open(p)),
            mock.patch.object(shared, "read_bytes",
                              side_effect=lambda p, **kw: self.opened.append(str(p)) or self._read(p, **kw)),
        ]
        for patch in self._patches:
            patch.start()
        return self

    def __exit__(self, *exc: object) -> None:
        for patch in self._patches:
            patch.stop()

    def held(self, name: str) -> bool:
        return any(str(name) in path for path in self.opened)


class ThePublisherReadsThatWay(unittest.TestCase):
    def setUp(self) -> None:
        nas.forget()
        self.root = temp_root()
        self.mirror = self.root / "published"
        self.local = self.root / "state" / "positions"
        self.local.mkdir(parents=True, exist_ok=True)
        (self.local / "latest.json").write_text('{"position": {}}', encoding="utf-8")

    def tearDown(self) -> None:
        nas.forget()

    def publisher(self) -> Publisher:
        return Publisher(self.mirror, self.root / "state", program="recorder", log=Heard(),
                         machine="DEDICATED-PC")

    def test_the_file_it_copies_is_opened_so_a_save_over_it_goes_through(self) -> None:
        part = Part("position", lambda: tree(self.local, "state/positions"))
        with WatchedShared() as watched:
            self.publisher().publish(part)
        self.assertTrue(watched.held("latest.json"),
                        f"the recorder writes this one every second: {watched.opened}")
        self.assertEqual('{"position": {}}',
                         (self.mirror / "state" / "positions" / "latest.json").read_text(encoding="utf-8"),
                         "and it still copies what it read")

    def test_the_part_files_on_the_mirror_are_read_that_way(self) -> None:
        part = Part("position", lambda: tree(self.local, "state/positions"))
        publisher = self.publisher()
        publisher.publish(part)                      # writes parts/position.json once
        with WatchedShared() as watched:
            publisher._write_part("position", force=True)
        self.assertTrue(watched.held(f"{PARTS_DIRNAME}"), watched.opened)
        said = json.loads((self.mirror / PUBLISHED_FILENAME).read_text(encoding="utf-8"))
        self.assertIn("position", said["parts"], "and published.json is still written from them")

    @unittest.skipUnless(__import__("sys").platform == "win32",
                         "only Windows refuses a rename over an open file")
    def test_a_plain_copy_would_have_refused_the_save(self) -> None:
        """Why it matters, on the same file: the old way holds the recorder off."""
        from gw2api.storage import replace_patiently

        path = self.local / "latest.json"
        newer = self.local / "latest.json.tmp"
        newer.write_text('{"position": {"map_id": 1}}', encoding="utf-8")
        with open(path, "rb"):                       # as shutil.copyfile opens it
            with self.assertRaises(PermissionError):
                newer.replace(path)
        with shared.open_shared(path):               # as the publisher opens it now
            replace_patiently(newer, path)
        self.assertEqual('{"position": {"map_id": 1}}', path.read_text(encoding="utf-8"))


class TheHealthFilesAreReadThatWay(unittest.TestCase):
    def test_a_health_file_is_read_so_its_writer_can_replace_it(self) -> None:
        root = temp_root()
        path = root / "state" / "market" / "market-health.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"written_at": "2026-09-18T00:00:00+00:00"}), encoding="utf-8")
        with WatchedShared() as watched:
            found, problem = health._read_json(path)
        self.assertEqual("", problem)
        self.assertEqual("2026-09-18T00:00:00+00:00", found["written_at"])
        self.assertTrue(watched.held("market-health.json"), watched.opened)

    def test_another_pcs_peer_file_is_read_that_way(self) -> None:
        from compass.publish import PEERS_DIRNAME

        root = temp_root()
        settings = make_settings(root)
        folder = Path(settings.storage.published_directory) / PEERS_DIRNAME / "CHINO-DESKTOP"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / health.PEER_FILENAME).write_text(
            json.dumps({"machine": "CHINO-DESKTOP", "written_at": "2026-09-18T00:00:00+00:00"}),
            encoding="utf-8")
        nas.forget()
        with WatchedShared() as watched:
            said = health.read_peers(settings)
        self.assertEqual(["CHINO-DESKTOP"], [row["machine"] for row in said])
        self.assertTrue(watched.held(health.PEER_FILENAME), watched.opened)


class NoPlainReadIsLeft(unittest.TestCase):
    """A reader per file always misses the next reader, so the four modules that
    read files another program writes are checked as a whole."""

    #: Every module of a program that reads a file one of the others writes: the
    #: publisher and the copy on both sides of the mirror, the health rows, and
    #: the three programs' own health and pace files, which the window and the
    #: health window read every minute while their writers replace them.
    MODULES = ("compass/publish.py", "compass/health.py", "compass/viewer.py",
               "compass/local_copy.py", "compass/market.py", "compass/refresh.py",
               "compass/gw2app.py")

    def test_none_of_them_copies_or_reads_a_path_plainly(self) -> None:
        for name in self.MODULES:
            source = Path(name).read_text(encoding="utf-8")
            self.assertNotIn("shutil.copyfile", source,
                             f"{name}: a plain copy holds the file open without allowing a delete")
            for line in source.splitlines():
                said = line.strip()
                if said.startswith("#"):
                    continue
                self.assertNotIn('path.read_text(encoding="utf-8")', said,
                                 f"{name}: {said} - read it through compass.shared")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
