"""The scratch Compass Recorder keeps the scratch door (phone 1, section 5), and closes
it with the recording (phone 2, section 2).

    python tools/phone_truth_recorder.py --config <scratch settings> [--port 8871]

The Compass Recorder's own keeper (RecorderProgram.keep, every 30 seconds) on the
scratch store, the recording running there.  The three jobs are refused (this truth
starts none of them; each refusal is one of the keeper's events, counted at the end)
and the keeper keeps every event, so none of the door's is trimmed.  Then, measured
with the real ``pythonw -m compass door run`` (this checkout's own code, the scratch
settings through GW2_CONFIG):

1. the door switched on: the keeper starts it and it answers;
2. the door killed: the keeper starts it again within 30 seconds;
3. "Stop recording" with the switch on: the door ended at once - its port closed, its
   heartbeat stopped - and the switch unchanged;
4. a minute of the keeper's looks while stopped: no door started, the port closed;
5. "Start recording": the door started at once, and it answers;
6. the door switched off: it ends by itself, and the keeper does not start it;
7. switched off, "Stop recording" then "Start recording": no door started, the switch
   unchanged.

Nothing here touches his store, his PC's settings, port 8800 or the internet.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import http.client
import json
import logging
import os
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def say(line: str) -> None:
    print(f"  {_dt.datetime.now().strftime('%H:%M:%S')}  {line}", flush=True)


def heartbeat(folder: Path) -> dict:
    try:
        return json.loads((folder / "health.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def wait_for(what, seconds: float) -> float | None:
    started = time.perf_counter()
    while time.perf_counter() - started < seconds:
        if what():
            return time.perf_counter() - started
        time.sleep(0.5)
    return None


def port_answers(port: int) -> int | None:
    """The HTTP status the door gives on 127.0.0.1:port, or None when nothing listens."""
    try:
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        connection.request("GET", "/.well-known/oauth-authorization-server")
        status = connection.getresponse().status
        connection.close()
        return status
    except OSError:
        return None


def run(config: str, port: int) -> int:
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
        os.environ[name] = "http://127.0.0.1:9"
    os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1,localhost"
    from compass import recorder_program as program
    from compass.cli import door_running, end_process
    from compass.mcp.door import door_folder, read_door, setup, switch
    from compass.processes import look_at
    from gw2api.settings import load_settings
    from gw2api.storage import write_json_atomically

    settings = load_settings(config)
    if settings.api_key or port == 8800:
        raise SystemExit("the recorder truth runs with no key, never on port 8800")
    state = Path(settings.storage.state_directory)
    folder = door_folder(state)
    if not read_door(state):
        setup(state)
    data = read_door(state)
    data["port"] = port
    data["on"] = False
    write_json_atomically(folder / "door.json", data)
    (folder / "health.json").unlink(missing_ok=True)
    stop_folder = program.program_dir(settings)
    stop_folder.mkdir(parents=True, exist_ok=True)
    (stop_folder / program.STOPPED_FILENAME).unlink(missing_ok=True)     # the recording runs
    program.EVENTS_KEPT = 100_000                                        # none of the door's trimmed

    def refuse(job):  # noqa: ANN001, ANN202 - the three are never started here
        raise RuntimeError("the truth starts none of the three jobs")

    quiet = logging.getLogger("phone-truth-recorder")
    quiet.addHandler(logging.NullHandler())
    quiet.propagate = False
    keeper = program.RecorderProgram(settings, config=config, start=refuse, log=quiet)
    thread = threading.Thread(target=keeper.keep, name="truth-keeper", daemon=True)
    results: list[tuple[str, bool, str]] = []

    def step(name: str, ok: bool, said: str) -> None:
        results.append((name, ok, said))
        say(f"{'PASS' if ok else 'FAIL'}  {name}: {said}")

    def door_events(did: str) -> list[dict]:
        return [e for e in keeper.events if e["job"] == program.DOOR_KEY and e["did"] == did]

    def answering() -> bool:
        return (heartbeat(folder).get("doing") == "answering questions" and door_running(settings) is not None
                and port_answers(port) is not None)

    def rounded(seconds: float | None) -> str:
        return "never" if seconds is None else f"{seconds:.1f} s"

    def switch_file() -> str:
        return (folder / "door.json").read_text(encoding="utf-8")

    try:
        # 1. Switched on, the recording running: the keeper starts it.
        switch(state, True)
        say(f"door switched on (port {port}), the recording running; the keeper starts, looking every "
            f"{program.KEEPER_SECONDS:.0f} s")
        thread.start()
        first_answer = wait_for(answering, 240)
        first = heartbeat(folder)
        started = door_events("started")
        step("1. switched on: the keeper starts the door and it answers",
             first_answer is not None and bool(started),
             f"pid {first.get('pid')}, answering after {rounded(first_answer)}; port {port} answers "
             f"{port_answers(port)}; the keeper's words: {started[0]['words'] if started else 'none'}")
        # 2. Killed: back within the keeper's 30 seconds.
        pid = int(first.get("pid") or 0)
        ended = end_process(pid) if pid else False
        killed_at = time.perf_counter()
        say(f"door pid {pid} killed ({'ended' if ended else 'could not end it'})")
        back = wait_for(lambda: len(door_events("started")) >= 2, 90)
        answering_again = wait_for(lambda: heartbeat(folder).get("pid") not in (None, pid) and answering(), 240)
        restarted = door_events("started")
        step("2. killed: the keeper starts it again within 30 seconds",
             back is not None and back <= program.KEEPER_SECONDS + 1,
             f"started again {rounded(back)} after the kill (pid {heartbeat(folder).get('pid')}), answering again "
             f"{rounded(None if answering_again is None else time.perf_counter() - killed_at)} after the kill; "
             f"the keeper's words: {restarted[-1]['words'] if restarted else 'none'}")
        # 3. Stop recording, the switch on: ended at once, its port closed, its heartbeat stopped.
        second = int(heartbeat(folder).get("pid") or 0)
        switch_before = switch_file()
        stop_at = time.perf_counter()
        keeper.stop_recording()
        returned = time.perf_counter() - stop_at
        gone = wait_for(lambda: look_at(second) is None, 30)
        closed = wait_for(lambda: port_answers(port) is None, 30)
        closed_after = None if closed is None else time.perf_counter() - stop_at
        beat_then = heartbeat(folder).get("written_at")
        time.sleep(25)                                    # more than two of its ten-second beats
        beat_later = heartbeat(folder).get("written_at")
        stops = door_events("ended")
        step("3. Stop recording, switch on: the door ended at once, its port closed, its heartbeat stopped",
             gone is not None and closed is not None and beat_then == beat_later and bool(stops)
             and switch_file() == switch_before,
             f"stop_recording returned in {returned:.2f} s; pid {second} gone {rounded(gone)} after it returned; "
             f"port {port} closed {rounded(closed_after)} after the stop; the heartbeat's last beat {beat_then}, "
             f"25 s later {beat_later}; the switch unchanged: {switch_file() == switch_before} "
             f"(on={read_door(state).get('on')}); the words: {stops[-1]['words'] if stops else 'none'}")
        # 4. A minute of looks while stopped: nothing started, the port closed throughout.
        three_before = len([e for e in keeper.events if e["job"] != program.DOOR_KEY])
        watched_from = time.perf_counter()
        opened = []
        while time.perf_counter() - watched_from < 65:
            if port_answers(port) is not None:
                opened.append(round(time.perf_counter() - watched_from, 1))
            time.sleep(2)
        starts_while_stopped = len(door_events("started")) - len(restarted)
        say(f"the keeper while stopped: {len(door_events('ended')) - len(stops)} more door ends, "
            f"{len([e for e in keeper.events if e['job'] != program.DOOR_KEY]) - three_before} events of the three")
        step("4. a minute of the keeper's looks while stopped: no door started",
             starts_while_stopped == 0 and not opened and door_running(settings) is None,
             f"65 s watched (the keeper looks every 30 s); door starts: {starts_while_stopped}; the port answered "
             f"at: {opened or 'never'}; running: {door_running(settings) is not None}")
        # 5. Start recording: started at once, and it answers.
        start_at = time.perf_counter()
        keeper.start_recording()
        returned = time.perf_counter() - start_at
        opened_by = door_events("started")
        answer_again = wait_for(answering, 240)
        answered_after = None if answer_again is None else time.perf_counter() - start_at
        words = program.STARTED_BY_YOU.format(name=program.DOOR_NAME)
        step("5. Start recording: the door started at once, and it answers",
             len(opened_by) == len(restarted) + 1 and opened_by[-1]["words"] == words and answer_again is not None
             and switch_file() == switch_before,
             f"start_recording returned in {returned:.2f} s with the door started (pid {opened_by[-1].get('pid')}); "
             f"answering {rounded(answered_after)} after the start; port {port} answers {port_answers(port)}; "
             f"the switch unchanged: {switch_file() == switch_before}; the words: {opened_by[-1]['words']}")
        # 6. Off: it ends by itself, and is not started again.
        third = int(heartbeat(folder).get("pid") or 0)
        switch(state, False)
        off_at = time.perf_counter()
        gone = wait_for(lambda: third and look_at(third) is None, 60)
        say(f"door switched off; pid {third} {'ended by itself' if gone is not None else 'still running'} "
            f"after {rounded(gone)}; watching the keeper for 65 s more")
        count_at_off = len(door_events("started"))
        time.sleep(65)
        starts_after = len(door_events("started")) - count_at_off
        step("6. switched off: it ends by itself and the keeper does not start it",
             gone is not None and not starts_after and door_running(settings) is None,
             f"ended {rounded(gone)} after off (off {time.perf_counter() - off_at:.0f} s ago); keeper starts "
             f"since: {starts_after}")
        # 7. Off, then Stop and Start: no door.
        switch_before = switch_file()
        count_before = len(door_events("started"))
        keeper.stop_recording()
        keeper.start_recording()
        time.sleep(35)                                    # at least one more look
        starts = len(door_events("started")) - count_before
        step("7. switched off, Stop recording then Start recording: no door started, the switch unchanged",
             starts == 0 and port_answers(port) is None and switch_file() == switch_before,
             f"door starts: {starts}; port {port} answers: {port_answers(port)}; the switch unchanged: "
             f"{switch_file() == switch_before} (on={read_door(state).get('on')})")
    finally:
        keeper.close()
        switch(state, False)
        leftover = heartbeat(folder)
        if leftover.get("alive") and leftover.get("pid") and look_at(int(leftover["pid"])) is not None:
            end_process(int(leftover["pid"]))
    say("the keeper's door events: " + json.dumps([{k: e[k] for k in ("at", "did", "words")} for e in keeper.events
                                                   if e["job"] == program.DOOR_KEY]))
    three = [e for e in keeper.events if e["job"] != program.DOOR_KEY]
    say(f"the three jobs: {len(three)} events, each one refused by this truth "
        f"({sorted({e['did'] for e in three})}); none was started")
    failed = [r for r in results if not r[1]]
    print(f"{len(results) - len(failed)} of {len(results)} steps pass")
    return 0 if not failed else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True)
    parser.add_argument("--port", type=int, default=8871)
    args = parser.parse_args()
    return run(args.config, args.port)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
