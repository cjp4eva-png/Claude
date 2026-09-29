"""Block 29, section 1: hearing never waits for judging (the flood test's Findings 7 and 8).

Under his busiest festival hour the playing PC's window judged each drop on its DRF
listener's own thread, so it read the next frame only once the drop before had been
judged: DRF's frames to it were 89 s late at minute 10 and 66 minutes at the end, and
it heard 16,027 of the hour's 39,758 messages.  Its journal writer read and parsed the
whole journal again on every append to find the last sequence number: 81 % of the
writer's time, holding the interpreter the listener needed.

Now the listener's thread only reads the frame, writes its raw line and puts it on an
in-order queue; a thread of its own hands the frames on; the window judges on a thread
of its own, in the order heard; the journal's last number is kept in memory; and drops
heard and not judged yet are said, never silent.
"""

from __future__ import annotations

import datetime as _dt
import json
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from compass import drf, droprecord, records
from compass.health import heard_not_judged
from tests.compass_support import make_settings, temp_root
from tests.test_alerts_sound_at_once import DAGGER, DUST, a_line, a_window, now_stamp
from tests.test_compass_listens_to_drf import TOKEN, ScratchDrf, StopAfter
from tests.test_the_drop_record import message

from tests.compass_support import midday_clock_off, midday_clock_on

#: Its lines land "minutes ago" on the clock of today's noon, whatever the hour it runs at (block 34,
#: section 11e; the check of 3ac3cd2, Finding 6: at 00:10, 15 tests of these files failed).
setUpModule, tearDownModule = midday_clock_on, midday_clock_off

UTC = _dt.timezone.utc


def frames(many: int) -> list[bytes]:
    """``many`` data messages, each its own drop, their stamps in the order sent."""
    base = _dt.datetime(2026, 9, 27, 12, 0, tzinfo=UTC)
    out = []
    for n in range(many):
        at = base + _dt.timedelta(milliseconds=10 * n)
        stamp = at.strftime("%Y-%m-%dT%H:%M:%S.") + f"{at.microsecond:06d}000Z"
        out.append(json.dumps({"kind": "data", "payload": {"character": "Supply Side Jesuz", "drop": {
            "items": {"19721": 1 + n}, "curr": {}, "mf": 405, "timestamp": stamp}}}).encode())
    return out


class TheListenerReadsAtTheFeedsPaceTests(unittest.TestCase):
    def test_a_slow_reader_never_holds_the_next_frame_up(self) -> None:
        many, gap, slow = 100, 0.003, 0.05
        sent = frames(many)
        steps: list[tuple] = []
        for body in sent:
            steps += [("text", body), ("wait", gap)]
        server = ScratchDrf([steps + [("close",)]])
        server.start()
        state = temp_root() / "state"
        settings = make_settings(state.parent)
        handed: list[bytes] = []
        builder = droprecord.Builder(machine="CHINO-DESKTOP")
        writer = droprecord.Writer(settings, machine="CHINO-DESKTOP")

        def reader(payload: bytes, hearing: drf.Hearing) -> None:
            # The record's line from the hearing, then a judging made slow: 30 ms a drop.
            line = builder.build(drf.parse(payload), hearing)
            builder.when_whole(line, writer.put)
            time.sleep(slow)
            handed.append(payload)

        sleep = StopAfter(1)
        listener = drf.Listener(state_dir=settings.storage.state_directory, machine="CHINO-DESKTOP",
                                token=lambda: TOKEN, url=server.url, sleep=sleep, on_frame=reader)
        sleep.listener = listener
        started = time.monotonic()
        listener.start()
        self.assertTrue(server.done.wait(20))
        feed_done = time.monotonic() - started
        heard_by = None
        while time.monotonic() - started < 20:
            if listener.frames >= many:
                heard_by = time.monotonic() - started
                break
            time.sleep(0.01)
        self.assertIsNotNone(heard_by, "every frame read")
        still_to_hand = many - len(handed)
        listener._thread.join(30)
        writer.stop()
        print(f"[hearing] {many} frames sent in {feed_done:.2f} s; all read {heard_by:.2f} s after the start, "
              f"when {still_to_hand} were still waiting for their slow reader ({slow * 1000:.0f} ms each)")
        self.assertLess(heard_by, feed_done + 1.0, "read at the feed's pace, not the reader's")
        self.assertGreater(still_to_hand, many // 3, "the reader was behind, and the listening did not wait")
        self.assertEqual(sent, handed, "every frame handed on, in the order heard")
        lines = droprecord.read_lines(settings.storage.state_directory)
        self.assertEqual([json.loads(b)["payload"]["drop"]["items"] for b in sent],
                         [{str(i): d for i, d in line["items"]} for line in lines],
                         "the record's order is the frames' order")
        raw = [x for x in Path(listener.raw.path(_dt.datetime.now(tz=UTC))).read_bytes().split(b"\n")
               if x and not x.split(b"\t", 1)[1].startswith(b"# ")]
        self.assertEqual(sent, [x.split(b"\t", 1)[1] for x in raw])

    def test_a_stop_hands_on_every_frame_already_heard(self) -> None:
        sent = frames(20)
        server = ScratchDrf([[("text", body) for body in sent] + [("close",)]])
        server.start()
        handed: list[bytes] = []
        sleep = StopAfter(1)
        listener = drf.Listener(state_dir=temp_root() / "state", machine="DEDICATED-PC", token=lambda: TOKEN,
                                url=server.url, sleep=sleep,
                                on_frame=lambda payload, hearing: (time.sleep(0.01), handed.append(payload)))
        sleep.listener = listener
        listener.run()
        self.assertEqual(sent, handed)
        self.assertEqual(20, listener.handed)
        self.assertEqual(0, listener.waiting)


class TheJournalIsNotReadAgainTests(unittest.TestCase):
    def test_a_hundred_appends_read_the_journal_once(self) -> None:
        settings = make_settings(temp_root())
        opened = []
        real = records.last_seq

        def counted(path):  # noqa: ANN001, ANN202
            opened.append(path)
            return real(path)

        with mock.patch.object(records, "last_seq", counted):
            for n in range(100):
                records.append_journal(settings, [{"kind": "drops", "id": f"x{n}", "record": {"n": n}}])
        self.assertEqual(1, len(opened), "the first append reads it; the next 99 take the kept number")
        said = records.read_journal(records.journal_path(settings))
        self.assertEqual(list(range(1, 101)), [line["seq"] for line in said])

    def test_another_writer_touching_the_journal_is_read_again(self) -> None:
        settings = make_settings(temp_root())
        path = records.journal_path(settings)
        records.append_journal(settings, [{"kind": "drops", "id": "a"}])
        with path.open("a", encoding="utf-8") as out:            # a second writer, seq 7
            out.write(json.dumps({"seq": 7, "kind": "drops", "id": "b"}) + "\n")
        self.assertEqual(8, records.append_journal(settings, [{"kind": "drops", "id": "c"}]),
                         "a file that moved is read again: the numbers never repeat")


class TheWindowJudgesInOrderOnItsOwnThreadTests(unittest.TestCase):
    def setUp(self) -> None:
        self.app = a_window()
        self.addCleanup(self.app._stop.set)

    def test_the_hearing_never_waits_and_the_judging_keeps_the_order(self) -> None:
        judged: list[str] = []
        real = self.app.heard_at_once

        def slow(line):  # noqa: ANN001, ANN202
            time.sleep(0.02)
            judged.append(line["key"])
            return real(line)

        lines = [a_line(message(now_stamp(-n * 0.01), {DUST: 1 + n}), ordinal=n + 1) for n in range(30)]
        with mock.patch.object(self.app, "heard_at_once", slow):
            started = time.monotonic()
            for line in lines:
                self.app.judge_later(line)
            put_in = time.monotonic() - started
            messages, drops = self.app.judging_backlog()
            ends = time.monotonic() + 10
            while self.app.judging_backlog()[0] and time.monotonic() < ends:
                time.sleep(0.02)
        self.assertLess(put_in, 0.2, "thirty drops heard in no time, however slow the judging")
        self.assertGreater(messages, 10, "and they waited for the judging, not the hearing")
        self.assertEqual(drops, messages, "one drop a message here")
        self.assertEqual([line["key"] for line in lines], judged, "judged in the order heard")
        self.assertEqual((0, 0), self.app.judging_backlog())

    def test_drops_waiting_to_be_judged_are_said_in_the_log_and_on_the_card(self) -> None:
        from compass import health

        gate = threading.Event()
        real = self.app.heard_at_once

        def held(line):  # noqa: ANN001, ANN202
            gate.wait(10)
            return real(line)

        said: list[str] = []
        self.app.JUDGING_SAID_AFTER = 0.0
        with mock.patch.object(self.app, "heard_at_once", held), \
                mock.patch.object(self.app.log, "info", lambda words, *a: said.append(words % a)):
            for n in range(4):
                self.app.judge_later(a_line(message(now_stamp(-n), {DUST: 1, DAGGER: 1}), ordinal=n + 1))
            time.sleep(0.2)
            self.app.beat()
            beat = json.loads((Path(self.app.settings.storage.state_directory) / "window" /
                               health.WINDOW_BEAT).read_text(encoding="utf-8"))
            now = _dt.datetime.now(tz=UTC)
            note = health._judging_note(self.app.settings, now)
            gate.set()
            ends = time.monotonic() + 10
            while self.app.judging_backlog()[0] and time.monotonic() < ends:
                time.sleep(0.02)
        self.assertEqual({"waiting_messages": 4, "waiting_drops": 8}, beat["judging"],
                         "one being judged and three waiting - none judged yet - two drops each")
        self.assertEqual("8 drops heard, not judged yet", note)
        self.assertTrue(any(line.startswith("6 drops heard, not judged yet") for line in said),
                        f"said once the first was judged, three still waiting: {said}")
        row = health._listening_row(self.app.settings, now, {"state": drf.LISTENING, "since": now.isoformat()})
        self.assertIn("8 drops heard, not judged yet", row.notes)

    def test_a_batch_judged_in_the_moment_is_no_backlog_on_the_card(self) -> None:
        # A viewer reads the other PC's lines every 30 s and puts them on the queue at once,
        # just before its heartbeat: judged within the moment, they are no backlog - the card
        # says "not judged yet" only once the oldest has waited JUDGING_SAID_AFTER (5 s).
        from compass import health

        gate = threading.Event()
        real = self.app.heard_at_once

        def held(line):  # noqa: ANN001, ANN202
            gate.wait(10)
            return real(line)

        path = Path(self.app.settings.storage.state_directory) / "window" / health.WINDOW_BEAT
        with mock.patch.object(self.app, "heard_at_once", held):
            for n in range(40):
                self.app.judge_later(a_line(message(now_stamp(-n), {DUST: 1}), ordinal=n + 1))
            self.app.beat()
            young = json.loads(path.read_text(encoding="utf-8"))["judging"]
            self.app.JUDGING_SAID_AFTER = 0.2
            time.sleep(0.3)
            self.app.beat()
            waited = json.loads(path.read_text(encoding="utf-8"))["judging"]
            gate.set()
            ends = time.monotonic() + 10
            while self.app.judging_backlog()[0] and time.monotonic() < ends:
                time.sleep(0.02)
        self.assertEqual({"waiting_messages": 0, "waiting_drops": 0}, young, "put on the queue a moment ago")
        self.assertEqual({"waiting_messages": 40, "waiting_drops": 40}, waited, "waiting longer than the rule")
        self.app.beat()
        self.assertEqual({"waiting_messages": 0, "waiting_drops": 0},
                         json.loads(path.read_text(encoding="utf-8"))["judging"])

    def test_one_drop_is_one_drop(self) -> None:
        self.assertEqual("1 drop heard, not judged yet", heard_not_judged(1))
        self.assertEqual("2,480 drops heard, not judged yet", heard_not_judged(2480))

    def test_the_follower_puts_the_records_lines_on_the_queue(self) -> None:
        source = (Path(__file__).resolve().parent.parent / "compass" / "server.py").read_text(encoding="utf-8")
        follow = source.split("    def follow_the_record", 1)[1].split("\n    def ", 1)[0]
        self.assertIn("self.judge_later(line)", follow)
        self.assertNotIn("heard_at_once", follow, "the follower never judges on its own thread")
        heard = source.split("    def _heard_from_drf", 1)[1].split("\n    # -- the judging", 1)[0]
        self.assertIn("self.judge_later(line)", heard)
        self.assertNotIn("heard_at_once", heard, "the hearing never judges")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
