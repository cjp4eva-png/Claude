"""(Step 6, block 3, sections 3 to 6) What he changes on either PC travels both ways.

A viewer never writes his master files: it writes what it changed to its own journal and
publishes that to the mirror.  DEDICATED-PC folds the journals in once a minute and
publishes his files again; the viewer merges the published master back, record by record.
Nothing is said about a change under two minutes old.
"""

from __future__ import annotations

import contextlib
import datetime as _dt
import json
import os
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from compass import local_copy, nas, peers, records
from compass.local_copy import LocalCopy
from compass.projects.model import Project, ProjectStore
from compass.publish import PEERS_DIRNAME

from tests.test_the_viewer import AMirror, Heard, listing, viewer_settings

NOW = _dt.datetime(2026, 9, 17, 14, 30, tzinfo=_dt.timezone.utc)


def at(minutes: float) -> _dt.datetime:
    return NOW + _dt.timedelta(minutes=minutes)


def clock(minutes: float):  # noqa: ANN201
    return lambda: at(minutes)


class TwoPCs(AMirror):
    """A = this test's DEDICATED-PC shape (its store and its mirror); B = a viewer with a copy."""

    def setUp(self) -> None:
        super().setUp()
        local_copy._READ.clear()
        records._LOADED.clear()
        self.a_state = Path(self.producer.storage.state_directory)
        self.copy = self.viewer_root / "copy"
        self.settings = viewer_settings(self.mirror, self.viewer_root, local_copy=str(self.copy))
        self.b_state = Path(self.settings.storage.state_directory)
        self.b_machine = "CHINO-DESKTOP"
        # His projects on DEDICATED-PC, with ids, published.
        with self.as_a(), mock.patch.object(records, "_now", clock(0)):
            store = ProjectStore()
            store.add(Project(name="Aurora", item_id=1, priority="High"))
            store.add(Project(name="Conflux", item_id=2, priority="Normal"))
            store.save(self.a_state)
        self.publish_owner()
        with self.as_b():
            LocalCopy(self.settings, log=Heard(), now=clock(0)).refresh()

    @contextlib.contextmanager
    def as_a(self):  # noqa: ANN201
        """Everything inside runs as the recording PC's own program does."""
        with mock.patch.dict(os.environ, {"COMPASS_MACHINE_NAME": "DEDICATED-PC"}), \
                mock.patch.object(records, "_SETTINGS", self.producer):
            yield

    @contextlib.contextmanager
    def as_b(self):  # noqa: ANN201
        """...and inside here, as the window on the other PC does."""
        with mock.patch.dict(os.environ, {"COMPASS_MACHINE_NAME": self.b_machine}), \
                mock.patch.object(records, "_SETTINGS", self.settings):
            yield

    def publish_owner(self) -> None:
        from compass.publish import Publisher
        from compass.published_parts import recorder_parts

        publisher = Publisher(self.mirror, self.a_state / "market", program="recorder", log=Heard(),
                              machine="DEDICATED-PC")
        for part in recorder_parts(self.producer):
            if part.name == "owner":
                publisher.publish(part)

    def a_projects(self) -> dict:
        return {row["name"]: row for row in records.records_in(
            records.read_payload(records.KINDS["projects"].path(self.a_state), "projects"), "projects").values()}

    def b_projects(self) -> dict:
        return {row["name"]: row for row in records.records_in(
            records.read_payload(records.KINDS["projects"].path(self.b_state), "projects"), "projects").values()}

    def change_on_b(self, name: str, priority: str, *, minutes: float = 1) -> None:
        with self.as_b(), mock.patch.object(records, "_now", clock(minutes)):
            store = ProjectStore.load(self.b_state)
            store.get(name).priority = priority
            store.save(self.b_state)

    def change_on_a(self, name: str, priority: str, *, minutes: float = 1) -> None:
        with self.as_a(), mock.patch.object(records, "_now", clock(minutes)):
            store = ProjectStore.load(self.a_state)
            store.get(name).priority = priority
            store.save(self.a_state)

    def merge_on_a(self, *, minutes: float = 2, log: Any = None) -> dict:
        with self.as_a(), mock.patch.object(records, "_now", clock(minutes)):
            return peers.PeerMerge(self.producer, log=log or Heard(), now=clock(minutes)).look()

    def refresh_b(self, *, minutes: float = 2) -> dict:
        with self.as_b(), mock.patch.object(records, "_now", clock(minutes)):
            return LocalCopy(self.settings, log=Heard(), now=clock(minutes)).refresh()


class TheJournal(TwoPCs):
    def test_the_line_shape_and_the_order(self) -> None:
        self.change_on_b("Aurora", "Low", minutes=1)
        self.change_on_b("Conflux", "Low", minutes=2)
        lines = records.read_journal(records.journal_path(self.settings))
        self.assertEqual([1, 2], [line["seq"] for line in lines])
        first = lines[0]
        self.assertEqual({"seq", "kind", "file", "id", "record", "changed_at", "changed_on"}, set(first))
        self.assertEqual("projects", first["kind"])
        self.assertEqual("projects/projects.json", first["file"])
        self.assertEqual(self.b_machine, first["changed_on"])
        self.assertEqual(at(1).isoformat(), first["changed_at"])
        self.assertEqual("Low", first["record"]["priority"])
        self.assertEqual(first["record"]["id"], first["id"])

    def test_the_line_is_written_before_the_file_and_the_file_catches_up(self) -> None:
        path = records.KINDS["projects"].path(self.b_state)
        before = path.read_bytes()
        self.change_on_b("Aurora", "Low", minutes=1)
        lines = records.read_journal(records.journal_path(self.settings))
        path.write_bytes(before)                          # as if the PC had stopped between the two
        records.note_loaded(path, records.read_payload(path, "projects"), "projects")
        self.assertEqual("High", self.b_projects()["Aurora"]["priority"])
        with self.as_b():
            self.assertEqual(1, records.catch_up_from_the_journal(self.settings, log=Heard()))
        self.assertEqual("Low", self.b_projects()["Aurora"]["priority"], "caught up from the journal")
        self.assertEqual(lines, records.read_journal(records.journal_path(self.settings)), "and nothing added")

    def test_a_viewer_s_publish_touches_only_its_own_peer_folder(self) -> None:
        before = listing(self.mirror)
        self.change_on_b("Aurora", "Low", minutes=1)
        self.refresh_b(minutes=1)
        after = listing(self.mirror)
        added = sorted(set(after) - set(before))
        changed = sorted(key for key in set(after) & set(before) if after[key] != before[key])
        self.assertEqual([f"peers/{self.b_machine}/changes.jsonl"], added)
        self.assertEqual([], changed)

    def test_a_change_made_while_the_nas_is_off_is_published_when_it_answers(self) -> None:
        real = nas.look

        def hangs(path, what=None, *, seconds=None, again=False):  # noqa: ANN001
            raise nas.NasNotAnswering("the NAS is not answering since 14:31")

        self.change_on_b("Aurora", "Low", minutes=1)
        with mock.patch.object(nas, "is_remote", return_value=True), mock.patch.object(nas, "look", side_effect=hangs):
            said = self.refresh_b(minutes=2)
        self.assertFalse(said["landed"])
        self.assertFalse((self.mirror / PEERS_DIRNAME / self.b_machine / "changes.jsonl").exists())
        nas.forget()
        self.refresh_b(minutes=10)
        published = records.read_journal(self.mirror / PEERS_DIRNAME / self.b_machine / "changes.jsonl")
        self.assertEqual(["Low"], [line["record"]["priority"] for line in published])


class DedicatedPcFoldsThemIn(TwoPCs):
    def test_a_change_on_b_reaches_a_s_file(self) -> None:
        self.change_on_b("Aurora", "Low", minutes=1)
        self.refresh_b(minutes=1)
        said = self.merge_on_a(minutes=2)
        self.assertEqual(1, said["applied"])
        aurora = self.a_projects()["Aurora"]
        self.assertEqual("Low", aurora["priority"])
        self.assertEqual(at(1).isoformat(), aurora["changed_at"])
        self.assertEqual(self.b_machine, aurora["changed_on"])
        merged = peers.read_merged(self.producer)["machines"][self.b_machine]
        self.assertEqual(1, merged["seq"])

    def test_a_removal_on_b_removes_on_a(self) -> None:
        with self.as_b(), mock.patch.object(records, "_now", clock(1)):
            store = ProjectStore.load(self.b_state)
            store.remove("Conflux")
            store.save(self.b_state)
        self.refresh_b(minutes=1)
        self.merge_on_a(minutes=2)
        self.assertEqual(["Aurora"], sorted(self.a_projects()))

    def test_the_same_record_changed_on_both_ends_the_same_on_both(self) -> None:
        self.change_on_b("Aurora", "Low", minutes=1)
        self.change_on_a("Aurora", "Normal", minutes=1)          # the same second, on this PC
        self.refresh_b(minutes=1)
        self.merge_on_a(minutes=2)
        self.publish_owner()
        self.refresh_b(minutes=3)
        self.assertEqual("Normal", self.a_projects()["Aurora"]["priority"], "the same second: DEDICATED-PC's")
        self.assertEqual("Normal", self.b_projects()["Aurora"]["priority"], "and both PCs agree")

    def test_the_newer_change_wins_whichever_pc_made_it(self) -> None:
        self.change_on_a("Aurora", "Normal", minutes=1)
        self.change_on_b("Aurora", "Low", minutes=2)      # a minute later, on the other PC
        self.refresh_b(minutes=2)
        self.merge_on_a(minutes=3)
        self.assertEqual("Low", self.a_projects()["Aurora"]["priority"])

    def test_ten_minutes_with_the_nas_off_loses_nothing(self) -> None:
        self.change_on_b("Aurora", "Low", minutes=1)
        self.change_on_a("Conflux", "High", minutes=2)

        def hangs(path, what=None, *, seconds=None, again=False):  # noqa: ANN001
            raise nas.NasNotAnswering("the NAS is not answering since 14:31")

        with mock.patch.object(nas, "is_remote", return_value=True), mock.patch.object(nas, "look", side_effect=hangs):
            self.refresh_b(minutes=3)
            self.merge_on_a(minutes=4)
        nas.forget()
        self.refresh_b(minutes=12)
        self.merge_on_a(minutes=13)
        self.publish_owner()
        self.refresh_b(minutes=14)
        for state in (self.a_projects, self.b_projects):
            found = state()
            self.assertEqual("Low", found["Aurora"]["priority"], state.__name__)
            self.assertEqual("High", found["Conflux"]["priority"], state.__name__)

    def test_a_line_that_cannot_be_read_at_all_is_skipped_and_the_job_carries_on(self) -> None:
        """Broken beyond reading is broken for ever: skipped, and the cursor moves
        on.  A change of a KIND this version does not know is a different thing
        and waits instead - block 9, section 1, with tests of its own."""
        self.change_on_b("Aurora", "Low", minutes=1)
        self.refresh_b(minutes=1)
        path = self.mirror / PEERS_DIRNAME / self.b_machine / "changes.jsonl"
        lines = path.read_text(encoding="utf-8").splitlines()
        path.write_text("\n".join(["{not json at all",
                                   json.dumps({"seq": 9, "kind": "projects", "record": None}),
                                   *lines]) + "\n", encoding="utf-8")
        heard = Heard()
        said = self.merge_on_a(minutes=2, log=heard)
        self.assertEqual(1, said["applied"])
        self.assertEqual(0, said["waiting"], "a broken line does not hold the queue up")
        self.assertEqual("Low", self.a_projects()["Aurora"]["priority"])
        self.assertTrue(any("carried no record" in line for line in heard.lines), heard.lines)


class TheViewerTakesTheMasterBack(TwoPCs):
    def test_b_s_own_change_survives_a_s_publish_until_it_comes_back_merged(self) -> None:
        self.change_on_b("Aurora", "Low", minutes=1)
        self.publish_owner()                              # DEDICATED-PC publishes, still saying High
        self.refresh_b(minutes=1)
        self.assertEqual("Low", self.b_projects()["Aurora"]["priority"], "his own change is not overwritten")
        self.merge_on_a(minutes=2)
        self.publish_owner()
        self.refresh_b(minutes=3)
        self.assertEqual("Low", self.b_projects()["Aurora"]["priority"])
        self.assertEqual("Low", self.a_projects()["Aurora"]["priority"])

    def test_a_s_change_to_another_record_lands_beside_it(self) -> None:
        self.change_on_b("Aurora", "Low", minutes=1)
        with self.as_a(), mock.patch.object(records, "_now", clock(2)):
            store = ProjectStore.load(self.a_state)
            store.add(Project(name="Vision", item_id=3))
            store.save(self.a_state)
        self.publish_owner()
        self.refresh_b(minutes=2)
        found = self.b_projects()
        self.assertEqual(["Aurora", "Conflux", "Vision"], sorted(found))
        self.assertEqual("Low", found["Aurora"]["priority"])


class TheIdsAndTheCount(TwoPCs):
    """Three faults the first run on the scratch mirror found."""

    def test_the_ids_are_given_on_the_recording_pc_before_a_viewer_takes_them(self) -> None:
        # His files carry no ids today: the recorder gives them, once, at its start.
        path = records.KINDS["projects"].path(self.a_state)
        path.write_text(json.dumps({"projects": [{"name": "Aurora", "priority": "High"},
                                                 {"name": "Conflux", "priority": "Normal"}]}), encoding="utf-8")
        with self.as_a(), mock.patch.object(records, "_now", clock(0)):
            given = records.give_ids(self.producer, log=Heard())
        self.assertEqual({"projects": 2}, given)
        rows = self.a_projects()
        self.assertTrue(all(row["id"] for row in rows.values()))
        self.assertTrue(Path(str(path) + records.BEFORE_IDS).is_file())
        with self.as_a():
            self.assertEqual({}, records.give_ids(self.producer, log=Heard()), "only the ones without")

    def test_a_record_that_has_an_id_but_no_stamp_is_given_one(self) -> None:
        # His forge answers carry an id of their own already, and no time: without one
        # they would lose every merge, because "no time" reads as older than any time.
        path = records.KINDS["questions"].path(self.a_state)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"written_at": at(0).isoformat(),
                                    "questions": [{"id": "2026-09-15T04:07:40", "item": "Gift of Janthir"}]}),
                        encoding="utf-8")
        with self.as_a(), mock.patch.object(records, "_now", clock(1)):
            self.assertEqual({"questions": 1}, records.give_ids(self.producer, log=Heard()))
        row = list(records.records_in(records.read_payload(path, "questions"), "questions").values())[0]
        self.assertEqual("2026-09-15T04:07:40", row["id"], "its own id is kept")
        self.assertEqual(at(0).isoformat(), row["changed_at"], "stamped with the file's own time")
        self.assertEqual("DEDICATED-PC", row["changed_on"])

    def test_a_record_that_comes_back_with_an_id_of_its_own_is_not_doubled(self) -> None:
        # What happened on the scratch mirror: the master had no ids, each PC gave its
        # own, and every record was added twice and then tombstoned.
        line = {"kind": "projects", "file": "projects/projects.json", "id": "from-the-other-pc",
                "record": {"id": "from-the-other-pc", "name": "Aurora", "priority": "Low",
                           "changed_at": at(5).isoformat(), "changed_on": "DEDICATED-PC"},
                "changed_at": at(5).isoformat(), "changed_on": "DEDICATED-PC"}
        with self.as_b():
            records.apply_line(self.b_state, line, settings=self.settings, log=Heard())
        rows = self.b_projects()
        self.assertEqual(["Aurora", "Conflux"], sorted(rows), "no second Aurora")
        self.assertEqual("Low", rows["Aurora"]["priority"])
        payload = records.read_payload(records.KINDS["projects"].path(self.b_state), "projects")
        self.assertEqual([], payload.get(records.REMOVED, []), "and nothing tombstoned")

    def test_the_count_keeps_counting_after_the_journal_is_trimmed(self) -> None:
        self.change_on_b("Aurora", "Low", minutes=1)
        self.change_on_b("Conflux", "Low", minutes=2)
        path = records.journal_path(self.settings)
        self.assertEqual([1, 2], [line["seq"] for line in records.read_journal(path)])
        with self.as_b():
            records.trim_journal(self.settings, merged_seq=2, days=0, now=clock(3))
        self.assertEqual([], records.read_journal(path), "both lines were merged and are dropped")
        self.change_on_b("Aurora", "Normal", minutes=4)
        self.assertEqual([3], [line["seq"] for line in records.read_journal(path)],
                         "the next line is 3, not 1 again")


class TheWaitingWords(TwoPCs):
    def test_nothing_under_two_minutes_then_the_band_then_gone(self) -> None:
        self.change_on_b("Aurora", "Low", minutes=1)
        self.refresh_b(minutes=1)
        self.assertEqual("", local_copy.waiting_words(self.settings, now=at(2)),
                         "a change a minute old is not worth a word")
        self.assertEqual(f"1 change waiting for DEDICATED-PC since {at(1).astimezone():%H:%M}",
                         local_copy.waiting_words(self.settings, now=at(3.5)))
        self.change_on_b("Conflux", "Low", minutes=2)
        self.refresh_b(minutes=2)
        self.assertEqual(f"2 changes waiting for DEDICATED-PC since {at(1).astimezone():%H:%M}",
                         local_copy.waiting_words(self.settings, now=at(5)))
        self.merge_on_a(minutes=5)
        self.publish_owner()                              # the recorder publishes what it merged within the minute
        self.refresh_b(minutes=6)
        self.assertEqual("", local_copy.waiting_words(self.settings, now=at(7)), "merged, so nothing waits")

    def test_the_peer_row_on_dedicated_pc_counts_them(self) -> None:
        from compass import health

        self.change_on_b("Aurora", "Low", minutes=1)
        self.refresh_b(minutes=1)
        (self.mirror / PEERS_DIRNAME / self.b_machine).mkdir(parents=True, exist_ok=True)
        (self.mirror / PEERS_DIRNAME / self.b_machine / "health.json").write_text(json.dumps({
            "machine": self.b_machine, "written_at": at(1).isoformat(), "read_mirror_at": at(1).isoformat(),
            "window_open": True}), encoding="utf-8")
        with self.as_a(), mock.patch.object(health, "machine_name", return_value="DEDICATED-PC"):
            rows = {row.key: row for row in health._peer_rows(self.producer, at(4))}
        row = rows[f"peer-{self.b_machine}"]
        self.assertIn("1 change waiting", row.saying)
        self.merge_on_a(minutes=5)
        with self.as_a(), mock.patch.object(health, "machine_name", return_value="DEDICATED-PC"):
            rows = {row.key: row for row in health._peer_rows(self.producer, at(6))}
        self.assertNotIn("waiting", rows[f"peer-{self.b_machine}"].saying)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
