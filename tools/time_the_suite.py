"""Run the whole suite, and say where its time goes, module by module.

    python tools/time_the_suite.py [--durations 60] [--table FILE]

The same run as ``python -m unittest discover -s tests -t .`` - the same tests,
the same dots, the same "Ran N tests in X s" and the same verdict - and then the
wall time of every test module, set-up and tear-down included.  ``--durations``
lists the slowest single tests, and it cannot show the rest: a class's
``setUpClass`` or a module's ``setUpModule`` belongs to no test, so a module
whose tests are quick but whose set-up loads a world never appears on it
(block 12, section 1).

Each module is run as a whole of its own, so its fixtures are set up and torn
down inside its own figure and never charged to the module after it.
"""

from __future__ import annotations

import argparse
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def module_of(suite: unittest.TestSuite) -> str:
    """The module a discovered suite holds, by the first test inside it."""
    stack = [suite]
    while stack:
        found = stack.pop(0)
        if isinstance(found, unittest.TestSuite):
            stack[:0] = list(found)
            continue
        name = found.id()
        parts = name.split(".")
        # "tests.test_x.Class.test_y", or an import failure's own made-up id.
        return ".".join(parts[:2]) if len(parts) >= 2 else name
    return "(empty)"


class ModuleByModule(unittest.TestSuite):
    """The discovered suite, run one module at a time with a clock on each."""

    def __init__(self, modules: list[unittest.TestSuite]) -> None:
        super().__init__(modules)
        self.times: list[tuple[float, str, int]] = []

    def run(self, result, debug=False):                  # noqa: D401 - unittest's name
        for suite in list(self):
            name = module_of(suite)
            before = result.testsRun
            started = time.perf_counter()
            # Its own top-level run: the module's classes and the module itself
            # are torn down before the clock stops, not inside the next module.
            suite.run(result)
            self.times.append((time.perf_counter() - started, name, result.testsRun - before))
            if result.shouldStop:
                break
        return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n", 1)[0])
    parser.add_argument("--durations", type=int, default=0,
                        help="also list this many of the slowest single tests")
    parser.add_argument("--table", default="", help="write every module's time to this file too")
    parser.add_argument("--top", type=int, default=10, help="how many of the slowest modules to print")
    args = parser.parse_args(argv)

    sys.path.insert(0, str(ROOT))
    loader = unittest.TestLoader()
    discovered = loader.discover(str(ROOT / "tests"), top_level_dir=str(ROOT))
    timed = ModuleByModule(list(discovered))
    runner = unittest.TextTestRunner(verbosity=1, durations=args.durations or None)
    started = time.perf_counter()
    result = runner.run(timed)
    wall = time.perf_counter() - started

    ranked = sorted(timed.times, reverse=True)
    print()
    print(f"Wall time by module (set-up and tear-down included): {len(ranked)} modules, "
          f"{sum(t for t, _, _ in ranked):.1f} s of {wall:.1f} s")
    for seconds, name, count in ranked[:args.top]:
        print(f"  {seconds:8.1f} s  {count:5d} tests  {name}")
    if args.table:
        lines = [f"{seconds:.2f}\t{count}\t{name}" for seconds, name, count in ranked]
        Path(args.table).write_text("seconds\ttests\tmodule\n" + "\n".join(lines) + "\n",
                                    encoding="utf-8")
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
