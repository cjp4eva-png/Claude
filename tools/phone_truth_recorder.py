"""Phone 1, section 5's truth: the scratch Compass Recorder keeps the scratch door.

    python tools/phone_truth_recorder.py --config <scratch settings> [--port 8871]

The Compass Recorder's own keeper (RecorderProgram.keep, every 30 seconds) on the
scratch store, with "Stop recording" set there so it starts none of the three
jobs - the door follows its own switch, not that one - and with the three jobs'
start refused besides.  Then, measured:

1. the door switched on: the keeper starts it (``pythonw -m compass door run``,
   the clone's own code, the scratch settings through GW2_CONFIG) and it answers;
2. the door killed: the keeper starts it again within 30 seconds;
3. the door switched off: it ends by itself, and the keeper does not start it.

Nothing here touches his store, his PC's settings, port 8800 or the internet.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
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
    (stop_folder / program.STOPPED_FILENAME).write_text(json.dumps({"at": _dt.datetime.now(tz=_dt.timezone.utc)
                                                                    .isoformat(), "by": "the truth"}),
                                                        encoding="utf-8")

    def refuse(job):  # noqa: ANN001, ANN202 - the three are never started here
        raise RuntimeError("the truth starts none of the three jobs")

    keeper = program.RecorderProgram(settings, config=config, start=refuse)
    thread = threading.Thread(target=keeper.keep, name="truth-keeper", daemon=True)
    results: list[tuple[str, bool, str]] = []

    def step(name: str, ok: bool, said: str) -> None:
        results.append((name, ok, said))
        say(f"{'PASS' if ok else 'FAIL'}  {name}: {said}")

    try:
        switch(state, True)
        say(f"door switched on (port {port}); the keeper starts, looking every {program.KEEPER_SECONDS:.0f} s")
        began = time.perf_counter()
        thread.start()
        answering = wait_for(lambda: heartbeat(folder).get("doing") == "answering questions"
                             and door_running(settings) is not None, 240)
        first = heartbeat(folder)
        started = [e for e in keeper.events if e["job"] == program.DOOR_KEY and e["did"] == "started"]
        step("1. switched on: the keeper starts the door and it answers",
             answering is not None and bool(started),
             f"started by the keeper at +{0 if not started else 0:.0f} s (pid {first.get('pid')}), answering after "
             f"{answering if answering is None else round(answering, 1)} s; the keeper's words: "
             f"{started[0]['words'] if started else 'none'}")
        # 2. Killed: back within the keeper's 30 seconds.
        pid = int(first.get("pid") or 0)
        ended = end_process(pid) if pid else False
        killed_at = time.perf_counter()
        say(f"door pid {pid} killed ({'ended' if ended else 'could not end it'})")
        back = wait_for(lambda: len([e for e in keeper.events if e["job"] == program.DOOR_KEY
                                     and e["did"] == "started"]) >= 2, 90)
        again = heartbeat(folder)
        answering_again = wait_for(lambda: heartbeat(folder).get("pid") not in (None, pid)
                                   and heartbeat(folder).get("doing") == "answering questions", 240)
        restarted = [e for e in keeper.events if e["job"] == program.DOOR_KEY and e["did"] == "started"]
        step("2. killed: the keeper starts it again within 30 seconds",
             back is not None and back <= program.KEEPER_SECONDS + 1,
             f"started again {back if back is None else round(back, 1)} s after the kill "
             f"(pid {heartbeat(folder).get('pid')}), answering again {answering_again if answering_again is None else round(time.perf_counter() - killed_at, 1)} s "
             f"after the kill; the keeper's words: {restarted[-1]['words'] if restarted else 'none'}")
        # 3. Off: it ends by itself, and is not started again.
        second = int(heartbeat(folder).get("pid") or 0)
        switch(state, False)
        off_at = time.perf_counter()
        gone = wait_for(lambda: second and look_at(second) is None, 60)
        say(f"door switched off; pid {second} {'ended by itself' if gone is not None else 'still running'} "
            f"after {gone if gone is None else round(gone, 1)} s; watching the keeper for 65 s more")
        time.sleep(65)
        starts_after = [e for e in keeper.events if e["job"] == program.DOOR_KEY and e["did"] == "started"
                        and _dt.datetime.fromisoformat(e["at"]) > _dt.datetime.now(tz=_dt.timezone.utc)
                        - _dt.timedelta(seconds=time.perf_counter() - off_at)]
        step("3. switched off: it ends by itself and the keeper does not start it",
             gone is not None and not starts_after and door_running(settings) is None,
             f"ended {gone if gone is None else round(gone, 1)} s after off; keeper starts since: {len(starts_after)}")
    finally:
        keeper.close()
        switch(state, False)
        leftover = heartbeat(folder)
        if leftover.get("alive") and leftover.get("pid") and look_at(int(leftover["pid"])) is not None:
            end_process(int(leftover["pid"]))
    say("the keeper's events: " + json.dumps([{k: e[k] for k in ("job", "did", "words")} for e in keeper.events
                                              if e["job"] == program.DOOR_KEY]))
    say(f"the three jobs: {sum(1 for e in keeper.events if e['job'] != program.DOOR_KEY)} events "
        f"(none started: 'Stop recording' is set on the scratch store)")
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
