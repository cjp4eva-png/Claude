"""Step 6, block 7, section 6: a merge that changes nothing writes nothing.

CHINO-DESKTOP's window logged "reloaded projects in 0.0 s" every minute of 18
September - 06:44:42, 06:45:20, 06:46:51 and on - while the mirror's
owner/projects/projects.json had not changed since 17 September 18:18:27 and no
record of his had.  merge_from_the_master applies every record of every published
file once a minute, and apply_line wrote the file at the end whether or not the
record had changed; the window keys its plans on that file's time, so every plan
was thrown away and rebuilt (2.4 seconds a time) every minute, for nothing.
"""

from __future__ import annotations

import datetime as _dt
import json
import unittest
from pathlib import Path

from compass import records
from compass.server import AppState

from tests.compass_support import make_settings, temp_root
from tests.test_graph import build_world

AT = _dt.datetime(2026, 9, 18, 6, 44, tzinfo=_dt.timezone.utc)


class Heard:
    def __init__(self) -> None:
        self.lines: list[str] = []

    def info(self, message: str, *args, **kw) -> None:  # noqa: ANN001
        self.lines.append(message % args if args else message)

    warning = error = debug = info


def a_projects_file(state: Path, *, priority: str = "High") -> Path:
    path = records.KINDS["projects"].path(state)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({
        "what": "your projects",
        "written_at": AT.isoformat(),
        "projects": [{"id": "p1", "name": "Conflux", "priority": priority, "what": "item",
                      "started": "2026-09-11", "changed_at": AT.isoformat(),
                      "changed_on": "DEDICATED-PC"}],
    }, indent=2) + "\n", encoding="utf-8")
    return path


def a_line(*, priority: str = "High", at: _dt.datetime = AT) -> dict:
    return {"kind": "projects", "file": "projects/projects.json", "id": "p1",
            "record": {"id": "p1", "name": "Conflux", "priority": priority, "what": "item",
                       "started": "2026-09-11", "changed_at": at.isoformat(),
                       "changed_on": "DEDICATED-PC"},
            "changed_at": at.isoformat(), "changed_on": "DEDICATED-PC"}


class NothingChangedNothingWritten(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.state = self.root / "state"
        self.settings = make_settings(self.root)
        self.path = a_projects_file(self.state)
        # One merge to settle the file into the shape a merge writes - a record
        # carries pinned, said_done and chosen once it has been through one - so
        # that "the same record again" really is the same record.
        records.apply_line(self.state, a_line(), settings=self.settings, log=Heard())
        self.before = (self.path.read_bytes(), self.path.stat().st_mtime_ns)

    def apply(self, line: dict) -> str:
        return records.apply_line(self.state, line, settings=self.settings, log=Heard())

    def now(self) -> tuple[bytes, int]:
        return self.path.read_bytes(), self.path.stat().st_mtime_ns

    def test_the_same_record_again_leaves_the_file_alone(self) -> None:
        said = self.apply(a_line())
        self.assertEqual("", said, "nothing to say, because nothing changed")
        self.assertEqual(self.before, self.now(), "the bytes and the time are as they were")

    def test_a_minute_of_them_leaves_the_file_alone(self) -> None:
        for _ in range(60):
            self.apply(a_line())
        self.assertEqual(self.before, self.now())

    def test_one_changed_record_is_written_once(self) -> None:
        said = self.apply(a_line(priority="Low", at=AT + _dt.timedelta(minutes=1)))
        self.assertIn("Conflux", said)
        after = self.now()
        self.assertNotEqual(self.before, after, "a real change is written")
        payload = records.read_payload(self.path, "projects")
        self.assertEqual("Low", payload["projects"][0]["priority"])
        # ...and the next identical line changes nothing again.
        self.apply(a_line(priority="Low", at=AT + _dt.timedelta(minutes=1)))
        self.assertEqual(after, self.now(), "written once, not once a minute")

    def test_a_record_the_file_has_not_got_is_written(self) -> None:
        line = a_line()
        line["record"] = {**line["record"], "id": "p2", "name": "Coalescence"}
        line["id"] = "p2"
        self.assertIn("Coalescence", self.apply(line))
        self.assertNotEqual(self.before, self.now())

    def test_a_removal_is_written(self) -> None:
        line = {"kind": "projects", "file": "projects/projects.json", "id": "p1",
                "tombstone": {"id": "p1", "removed_at": (AT + _dt.timedelta(minutes=1)).isoformat(),
                              "removed_on": "DEDICATED-PC"},
                "changed_at": (AT + _dt.timedelta(minutes=1)).isoformat(),
                "changed_on": "DEDICATED-PC"}
        self.assertIn("removed", self.apply(line))
        self.assertNotEqual(self.before, self.now())
        self.assertEqual([], records.read_payload(self.path, "projects")["projects"])

    def test_save_merged_with_nothing_new_leaves_the_file_alone(self) -> None:
        payload = records.read_payload(self.path, "projects")
        result = records.save_merged(self.path, payload, kind="projects", settings=self.settings,
                                     journal=False, machine="CHINO-DESKTOP")
        self.assertEqual([], result.changed)
        self.assertEqual(self.before, self.now(), "lock, read, merge - and no write")

    def test_save_merged_with_a_change_writes_once(self) -> None:
        payload = records.read_payload(self.path, "projects")
        payload["projects"][0]["priority"] = "Low"
        records.save_merged(self.path, payload, kind="projects", settings=self.settings,
                            journal=False, machine="CHINO-DESKTOP")
        after = self.now()
        self.assertNotEqual(self.before, after)
        records.save_merged(self.path, records.read_payload(self.path, "projects"), kind="projects",
                            settings=self.settings, journal=False, machine="CHINO-DESKTOP")
        self.assertEqual(after, self.now())

    def test_a_record_with_no_id_yet_is_still_stamped(self) -> None:
        """The id pass must not be read as "nothing changed": it changes the
        record's id and its stamps, which is exactly what has to reach the other
        PC (block 4, section 1.2)."""
        self.path.write_text(json.dumps({
            "what": "your projects", "written_at": AT.isoformat(),
            "projects": [{"name": "Conflux", "priority": "High"}]}, indent=2) + "\n",
            encoding="utf-8")
        before = self.now()
        payload = records.read_payload(self.path, "projects")
        result = records.save_merged(self.path, payload, kind="projects", settings=self.settings,
                                     journal=False, machine="CHINO-DESKTOP")
        self.assertTrue(result.gave_ids)
        self.assertNotEqual(before, self.now(), "the ids and the stamps are a change")
        row = records.read_payload(self.path, "projects")["projects"][0]
        self.assertTrue(row.get("id") and row.get("changed_at") and row.get("changed_on"))


class TheMarksAreJudgedByContent(unittest.TestCase):
    """And the window's side of it: a file rewritten unchanged by any program
    still moves nothing, the way block 6 judges the manifest."""

    def setUp(self) -> None:
        self.root = temp_root()
        build_world(self.root)
        self.settings = make_settings(self.root)
        self.state = Path(self.settings.storage.state_directory)
        self.path = a_projects_file(self.state)
        self.app = AppState(self.settings)
        self.app.load()

    def test_a_rewrite_with_a_new_time_moves_no_mark(self) -> None:
        mark = self.app.marks()["projects"]
        said = json.loads(self.path.read_text(encoding="utf-8"))
        said["written_at"] = (AT + _dt.timedelta(minutes=5)).isoformat()
        self.path.write_text(json.dumps(said, indent=2) + "\n", encoding="utf-8")
        self.assertEqual(mark, self.app.marks()["projects"], "only its time moved")
        self.assertFalse(self.app.refresh_if_changed(), "so nothing reloads and no plan is dropped")

    def test_a_changed_record_moves_the_mark(self) -> None:
        mark = self.app.marks()["projects"]
        a_projects_file(self.state, priority="Low")
        self.assertNotEqual(mark, self.app.marks()["projects"])
        self.assertTrue(self.app.refresh_if_changed())

    def test_the_recipe_files_are_judged_the_same_way(self) -> None:
        from compass.recipes import Disagreements, RecipeBook

        for path in (RecipeBook.file(self.state), Disagreements.file(self.state)):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"what": "yours", "written_at": AT.isoformat(),
                                        "lines": []}) + "\n", encoding="utf-8")
        marks = self.app.marks()
        for path in (RecipeBook.file(self.state), Disagreements.file(self.state)):
            said = json.loads(path.read_text(encoding="utf-8"))
            said["written_at"] = (AT + _dt.timedelta(minutes=5)).isoformat()
            path.write_text(json.dumps(said) + "\n", encoding="utf-8")
        fresh = self.app.marks()
        self.assertEqual(marks["recipes"], fresh["recipes"])
        self.assertEqual(marks["disagreements"], fresh["disagreements"])

    def test_a_mark_is_not_the_files_time(self) -> None:
        source = Path("compass/server.py").read_text(encoding="utf-8")
        at = source.index("def marks(self)")
        window = source[at:at + 3000]
        self.assertNotIn("projects_path.stat().st_mtime_ns", window,
                         "his projects are judged by what the file says")
        self.assertIn("self.owner_file_mark(self.projects_path)", window)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
