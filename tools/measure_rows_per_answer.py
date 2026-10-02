"""How many trade rows fit one answer of the phone's door (block 42, section 3; THE list item 190).

    python tools/measure_rows_per_answer.py --config <settings> [--days 730] [--side bought] [--room 0.10]

The phone's assistant takes a tool's result of about 150,000 characters, and every answer travels twice - as JSON text
and as structured content - so each copy is kept under compass.mcp.protocol.MOST_ANSWER_CHARACTERS (60,000).  This
asks the door's own trades look-up for EVERY trade of the range (his own data, through the product's own functions:
the look-up, then compass.mcp.paging.paged - the page every tool's answer goes through), cuts it into pages of each
candidate size, and serialises every page as the protocol does (json.dumps, ensure_ascii False): the page size is the
largest whose LARGEST page - over the whole walk, not the first page - stays under the limit less the room, rounded
down to a fifty.  The settings must point at a copy of his store, never at his store itself.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", required=True)
    parser.add_argument("--days", type=int, default=730)
    parser.add_argument("--side", default="bought")
    parser.add_argument("--room", type=float, default=0.10, help="the share of the limit kept free")
    parser.add_argument("--json", default="", help="also write the measure to this file")
    args = parser.parse_args(argv)

    from gw2api.settings import load_settings

    from compass.mcp.paging import paged
    from compass.mcp.protocol import MOST_ANSWER_CHARACTERS
    from compass.mcp.tools import Questions
    from compass.mcp.world import World

    settings = load_settings(args.config)
    world = World(settings)
    started = time.monotonic()
    world.start()
    world.wait_ready(1800)
    loaded = time.monotonic() - started
    questions = Questions(world, health_settings=settings)
    whole = questions.look.trades("", args.side, args.days)
    rows = len(whole.get("rows") or [])
    limit = int(MOST_ANSWER_CHARACTERS * (1 - args.room))

    def largest_page(size: int) -> tuple[int, int]:
        """(the largest copy of any page of this size, its start) over the whole walk."""
        most, at = 0, 1
        for start in range(1, max(rows, 1) + 1, size):
            text = json.dumps(paged(whole, start, size), ensure_ascii=False, default=str)
            if len(text) > most:
                most, at = len(text), start
        return most, at

    measured = {}
    for size in (100, 200, 300, 400, 500, 600, 700, 800, 1000):
        measured[size] = largest_page(size)
    fits = [size for size, (most, _) in measured.items() if most <= limit]
    low = max(fits) if fits else 50
    high = min([size for size in measured if size > low] or [low])
    best = low
    for size in range(low, high + 1, 50):
        measured.setdefault(size, largest_page(size))
        if measured[size][0] <= limit:
            best = size
    one = json.dumps(paged(whole, 1, best), ensure_ascii=False, default=str)
    first_rows = paged(whole, 1, best)["rows"]
    per_row = (len(json.dumps(first_rows, ensure_ascii=False)) / max(1, len(first_rows)))
    said = {
        "measured_on": time.strftime("%Y-%m-%d"), "config": str(args.config),
        "question": f"trades, side {args.side}, {args.days} days", "rows": rows, "world_loaded_s": round(loaded, 1),
        "limit_per_copy": MOST_ANSWER_CHARACTERS, "room": args.room, "kept_under": limit,
        "largest_page_by_size": {str(k): {"characters": v[0], "page_starting_at": v[1]}
                                 for k, v in sorted(measured.items())},
        "page_size": best, "its_largest_page": largest_page(best)[0], "first_page_characters": len(one),
        "characters_per_row_on_the_first_page": round(per_row, 1),
        "both_copies_of_the_largest_page": 2 * largest_page(best)[0],
    }
    print(json.dumps(said, indent=1))
    print(f"{best} rows: the largest page over the whole walk of {rows:,} rows is {said['its_largest_page']:,} "
          f"characters a copy, under {limit:,} ({MOST_ANSWER_CHARACTERS:,} less {args.room:.0%} room); "
          f"twice over, {said['both_copies_of_the_largest_page']:,}.")
    if args.json:
        Path(args.json).write_text(json.dumps(said, indent=1), encoding="utf-8")
    world.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
