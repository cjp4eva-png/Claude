"""Start Compass when Windows starts (block 16, section 7; his words of 23 Sep:
"give me the option to have it run at windows start").

A switch in the window's settings, off by default and per PC.  On, Compass asks
Windows for a logon task for the current user on this PC - "GW2 Compass Window",
running the command the install's shortcut runs here (pythonw -m compass window,
in the folder the program lives in) with this PC's settings file named and the
flag that says the task opened it.  Off, the task is deleted.  What the settings
show is what Windows holds, read back from it - never what Compass meant to ask.

Two faults made block 10 drop a logon task from the installer, and this one is
built so that neither can happen:

* "schtasks /create /sc onlogon" is refused without an administrator ("Access is
  denied"): its trigger is ANY user's logon.  The task here is registered from
  a definition (schtasks /create /xml) whose logon trigger and whose principal
  are HIS user alone, with the least privilege - which a user may register for
  himself.
* A task has no start-in folder, and pythonw -m compass cannot import compass
  from anywhere but the folder the program lives in.  The definition carries
  that folder as the working directory.

And the definition sets no time limit (Task Scheduler's own default ends a task
after 72 hours, which would close the window three days in), no restart, and no
second copy while one runs: a window closed stays closed until the next logon.
No VBS, no wscript, no hidden launcher: Defender flags them.

A scratch run (compass.publish.ONLY_UNDER_ENV set: every test, every served
scratch window) never registers or deletes a task: it says so and stops.

The Compass Recorder has one task of its own (block 23, section 3e):
"GW2 Compass Recorder", at his logon, running "Compass Recorder.pyw" in the
program's folder with pythonw, built the same way.  Registering it removes the
three tasks it replaces - "GW2 Compass Market Recorder", "GW2 Compass gw2app
Puller" and "GW2 Compass Health Window" - which nothing in the repository ever
registered: they were made by hand.  "GW2 Compass Window" is never touched by it.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping
from xml.sax.saxutils import escape

#: The switch's words, exactly as the block gives them.
SWITCH = "Start Compass when Windows starts"
TASK_NAME = "GW2 Compass Window"
#: The flag the task adds, so the window knows the task opened it.
AT_LOGON = "--at-logon"
#: Where the definition handed to Windows is kept, under the window's own folder.
DEFINITION = "logon-task.xml"

#: Said when a scratch run is asked to change a task.
SCRATCH_REFUSES = "a scratch run never registers or deletes a task on this PC"
#: Windows's own answer, when it refuses.
WINDOWS_SAID = "Windows said: {said}"


@dataclass(frozen=True)
class Command:
    """What the task runs: the program, its arguments, and the folder it starts in."""

    program: str
    arguments: str
    start_in: str

    def words(self) -> str:
        """The command as it would be typed in a Command Prompt, folder and all."""
        return f'cd /d "{self.start_in}" && "{self.program}" {self.arguments}'.strip()


def _quoted(value: str) -> str:
    return f'"{value}"' if any(ch in value for ch in ' \t&()') else value


def command_for(settings: Any, *, executable: str | None = None,
                program_folder: str | os.PathLike[str] | None = None) -> Command:
    """The command the task runs on this PC: pythonw -m compass window, as the
    install's desktop and Startup shortcuts run it, with this PC's settings file
    named and the flag that says the task opened it."""
    runtime = Path(executable or sys.executable)
    windowless = runtime.with_name("pythonw.exe")
    program = windowless if windowless.is_file() else runtime
    folder = Path(program_folder) if program_folder is not None else Path(__file__).resolve().parent.parent
    parts = ["-m", "compass"]
    config = str(getattr(settings, "config_path", "") or "")
    if config:
        parts += ["--config", _quoted(str(Path(config).resolve()))]
    parts += ["window", AT_LOGON]
    return Command(program=str(program), arguments=" ".join(parts), start_in=str(folder))


def this_user() -> str:
    """DOMAIN\\user, as Task Scheduler names the one who logs on."""
    user = os.environ.get("USERNAME") or ""
    domain = os.environ.get("USERDOMAIN") or ""
    return f"{domain}\\{user}" if domain and user else user


#: How often the Compass Recorder's task starts it again while he is logged on
#: (block 24, section 3; his words of 25 September: "just leave it at 5
#: minutes").  With one copy at a time, Windows skips the repeat while the
#: program runs and starts it again within five minutes of its dying.
RECORDER_REPEAT = "PT5M"


def definition(command: Command, user: str, *,
               description: str = f"{SWITCH} - the switch in the Compass window's settings on this PC.",
               repeat: str = "") -> str:
    """The task, as Task Scheduler reads it: his logon only, his own rights, the
    folder the program lives in, no time limit, one copy at a time; started again
    every ``repeat`` (an ISO duration) while he is logged on, when one is given -
    the Compass Recorder's - and never otherwise (the window's task)."""
    who = escape(user)
    # The schema's order inside a trigger: Enabled, then Repetition, then the
    # logon trigger's own UserId (Windows' own export of the old recorder task
    # has StartBoundary before Repetition, as the schema orders them).
    again = (f"""
      <Repetition>
        <Interval>{escape(repeat)}</Interval>
        <StopAtDurationEnd>false</StopAtDurationEnd>
      </Repetition>""" if repeat else "")
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>{escape(description)}</Description>
  </RegistrationInfo>
  <Triggers>
    <LogonTrigger>
      <Enabled>true</Enabled>{again}
      <UserId>{who}</UserId>
    </LogonTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author">
      <UserId>{who}</UserId>
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>LeastPrivilege</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowHardTerminate>true</AllowHardTerminate>
    <StartWhenAvailable>false</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>
    <IdleSettings>
      <StopOnIdleEnd>false</StopOnIdleEnd>
      <RestartOnIdle>false</RestartOnIdle>
    </IdleSettings>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <Enabled>true</Enabled>
    <Hidden>false</Hidden>
    <RunOnlyIfIdle>false</RunOnlyIfIdle>
    <WakeToRun>false</WakeToRun>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <Priority>7</Priority>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{escape(command.program)}</Command>
      <Arguments>{escape(command.arguments)}</Arguments>
      <WorkingDirectory>{escape(command.start_in)}</WorkingDirectory>
    </Exec>
  </Actions>
</Task>
"""


_TAG = r"<{name}>(.*?)</{name}>"


def _unescape(text: str) -> str:
    return (text.replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"')
            .replace("&apos;", "'").replace("&amp;", "&"))


def command_in(xml: str) -> Command | None:
    """The command a registered task's definition holds, read back from Windows."""
    found = {}
    for name in ("Command", "Arguments", "WorkingDirectory"):
        hit = re.search(_TAG.format(name=name), xml, re.S)
        found[name] = _unescape(hit.group(1).strip()) if hit else ""
    if not found["Command"]:
        return None
    return Command(program=found["Command"], arguments=found["Arguments"], start_in=found["WorkingDirectory"])


def _only_under() -> str:
    from .publish import ONLY_UNDER_ENV

    return os.environ.get(ONLY_UNDER_ENV, "")


class LogonTask:
    """The one logon task of the switch: asked, registered, deleted.

    ``run`` is subprocess.run; a test hands in a fake that records the calls,
    so no test ever registers a real task on this PC.
    """

    def __init__(self, settings: Any, *, run: Callable[..., Any] | None = None, log: Any = None,
                 user: str | None = None, command: Command | None = None) -> None:
        self.settings = settings
        self.run = run or subprocess.run
        self.log = log
        self.user = user if user is not None else this_user()
        self.command = command or command_for(settings)

    def _schtasks(self, *arguments: str) -> tuple[int, str]:
        try:
            done = self.run(["schtasks", *arguments], capture_output=True, text=True, timeout=30,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.SubprocessError) as exc:
            return 1, f"Task Scheduler could not be asked ({exc.__class__.__name__})"
        said = (getattr(done, "stdout", "") or "") + (getattr(done, "stderr", "") or "")
        return int(getattr(done, "returncode", 1)), said.strip()

    def definition_path(self) -> Path:
        return Path(self.settings.storage.state_directory) / "window" / DEFINITION

    # -- asked -----------------------------------------------------------------------

    def registered(self) -> Command | None:
        """The command Windows holds for the task, or None when there is no task."""
        code, said = self._schtasks("/query", "/tn", TASK_NAME, "/xml")
        if code != 0:
            return None
        return command_in(said)

    def state(self) -> dict[str, Any]:
        """What the settings screen shows: the switch, and the command Windows holds."""
        held = self.registered()
        return {"switch": SWITCH, "on": held is not None, "command": held.words() if held else ""}

    # -- changed -----------------------------------------------------------------------

    def switch(self, on: bool) -> dict[str, Any]:
        """On: register the task (once).  Off: delete it (once)."""
        if _only_under():
            return {"ok": False, "problem": SCRATCH_REFUSES, **self.state()}
        if on:
            path = self.definition_path()
            path.parent.mkdir(parents=True, exist_ok=True)
            # Task Scheduler reads a definition written as UTF-16, as it writes its own.
            path.write_text(definition(self.command, self.user), encoding="utf-16")
            code, said = self._schtasks("/create", "/tn", TASK_NAME, "/xml", str(path), "/f")
        else:
            code, said = self._schtasks("/delete", "/tn", TASK_NAME, "/f")
        if self.log is not None:
            self.log.info("logon task %s: %s", "registered" if on else "deleted",
                          "done" if code == 0 else said)
        problem = "" if code == 0 else WINDOWS_SAID.format(said=said or f"exit code {code}")
        return {"ok": code == 0, "problem": problem, **self.state()}


# -- the Compass Recorder's task (block 23, section 3e) --------------------------------

RECORDER_TASK = "GW2 Compass Recorder"
#: The three it replaces, removed when it is registered - never before.
OLD_RECORDER_TASKS = ("GW2 Compass Market Recorder", "GW2 Compass gw2app Puller", "GW2 Compass Health Window")
RECORDER_DESCRIPTION = ("Compass Recorder - keeps the market recorder, the gw2.app puller and the refresh job "
                        "running on this PC.")
RECORDER_DEFINITION = "recorder-task.xml"
REGISTERED = "\"{name}\" registered: at your logon, {command}"
REMOVED = "\"{name}\" removed"
NOT_THERE = "\"{name}\" was not there"
KEPT_THE_OLD = "the three old tasks were kept, because \"{name}\" could not be registered"


def recorder_command(*, executable: str | None = None,
                     program_folder: str | os.PathLike[str] | None = None) -> Command:
    """pythonw "Compass Recorder.pyw", started in the program's folder: the program
    reads the settings file the launchers always read."""
    from .recorder_program import LAUNCHER

    runtime = Path(executable or sys.executable)
    windowless = runtime.with_name("pythonw.exe")
    program = windowless if windowless.is_file() else runtime
    folder = Path(program_folder) if program_folder is not None else Path(__file__).resolve().parent.parent
    return Command(program=str(program), arguments=f'"{folder / LAUNCHER}"', start_in=str(folder))


class RecorderTask(LogonTask):
    """"GW2 Compass Recorder": registered, the old three removed after it; or removed.

    ``run`` is subprocess.run; a test hands in a fake schtasks that records the calls."""

    def __init__(self, settings: Any, *, run: Callable[..., Any] | None = None, log: Any = None,
                 user: str | None = None, command: Command | None = None) -> None:
        super().__init__(settings, run=run, log=log, user=user, command=command or recorder_command())

    def definition_path(self) -> Path:
        return Path(self.settings.storage.state_directory) / "recorder-program" / RECORDER_DEFINITION

    def definition(self) -> str:
        return definition(self.command, self.user, description=RECORDER_DESCRIPTION, repeat=RECORDER_REPEAT)

    def _delete(self, name: str) -> dict[str, Any]:
        code, said = self._schtasks("/delete", "/tn", name, "/f")
        if code == 0:
            return {"ok": True, "words": REMOVED.format(name=name)}
        held, _ = self._schtasks("/query", "/tn", name)
        if held != 0:
            return {"ok": True, "words": NOT_THERE.format(name=name)}
        return {"ok": False, "words": f"{name}: " + WINDOWS_SAID.format(said=said or f"exit code {code}")}

    def install(self) -> dict[str, Any]:
        """Register the one task, then remove the three it replaces."""
        if _only_under():
            return {"ok": False, "lines": [{"ok": False, "words": SCRATCH_REFUSES}]}
        path = self.definition_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        # Task Scheduler reads a definition written as UTF-16, as it writes its own.
        path.write_text(self.definition(), encoding="utf-16")
        code, said = self._schtasks("/create", "/tn", RECORDER_TASK, "/xml", str(path), "/f")
        if code != 0:
            lines = [{"ok": False, "words": f"{RECORDER_TASK}: " + WINDOWS_SAID.format(said=said or f"exit code {code}")},
                     {"ok": True, "words": KEPT_THE_OLD.format(name=RECORDER_TASK)}]
            return {"ok": False, "lines": lines}
        lines = [{"ok": True, "words": REGISTERED.format(name=RECORDER_TASK, command=self.command.words())}]
        lines += [self._delete(name) for name in OLD_RECORDER_TASKS]
        if self.log is not None:
            for line in lines:
                self.log.info("recorder task: %s", line["words"])
        return {"ok": all(line["ok"] for line in lines), "lines": lines}

    def remove(self) -> dict[str, Any]:
        """Remove the one task; the old three are not put back."""
        if _only_under():
            return {"ok": False, "lines": [{"ok": False, "words": SCRATCH_REFUSES}]}
        line = self._delete(RECORDER_TASK)
        return {"ok": line["ok"], "lines": [line]}


__all__ = ["SWITCH", "TASK_NAME", "AT_LOGON", "Command", "command_for", "definition", "command_in",
           "LogonTask", "this_user", "SCRATCH_REFUSES", "RECORDER_TASK", "OLD_RECORDER_TASKS", "RecorderTask",
           "RECORDER_REPEAT",
           "recorder_command"]
