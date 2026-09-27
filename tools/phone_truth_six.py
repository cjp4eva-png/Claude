"""His six questions, word for word, on his real data (``tools/phone_truths.py six``).

Each question is put to the look-up Claude would call for it, in recorded mode
(the key null, so every answer is Compass's record of his account), and the
answer quoted.  Then the checks each truth asks for:

* (2) every place holding item 19721 with its count, the sum - checked against
  Compass's own "do I hold" answer, which uses the Item screen's rule - the
  average prices with the period each covers, his own average cost;
* (4) the wallet, gold as gold, silver and copper, and one other currency by name;
* (1), (3) every remaining step, the time-gated ones with when they open, every
  blocker with what opens it;
* (5), (6) the account's furthest Visions of Eternity chapter, the character said
  as not known and why, each remaining chapter with its time and its kind, the total;
* one story with the game's steps - Path of Fire - per character on all 28,
  checked against the character_story rows of the newest account record.
"""

from __future__ import annotations

import gzip
import json
from pathlib import Path
from typing import Any

SIX = (
    ("1", "what other steps do i need to do to unlock warbringer?", "unlock", {"thing": "Warbringer"}),
    ("2", "how many globs of ectoplasm do i have and what is their average price?", "item",
     {"item": "Glob of Ectoplasm"}),
    ("3", "what do i need to do to unlock the griffon mount? is there anything time gated or blocking me from "
          "progress like quests or masteries?", "unlock", {"thing": "griffon mount"}),
    ("4", "how much gold or a specific currency do i have?", "account", {"area": "wallet"}),
    ("5", "what character is further along in visions of eternity story mode?", "story",
     {"season": "Visions of Eternity"}),
    ("6", "how long would it take me to finish vision of eternity with the character that is the furthest along?",
     "story", {"season": "Visions of Eternity"}),
)


def call(questions: Any, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
    return next(t for t in questions.tools() if t.name == tool).handler(dict(arguments))


def run(questions: Any) -> int:
    problems = 0
    answers = {}
    for number, words_of_his, tool, arguments in SIX:
        arguments = {**arguments, "question": words_of_his}
        found = call(questions, tool, arguments)
        answers[number] = found
        print(f"({number}) \"{words_of_his}\"")
        print(f"    look-up: {tool}({', '.join(f'{k}={v!r}' for k, v in arguments.items() if k != 'question')})")
        print(f"    SPOKEN: {found.get('spoken')}")
    # -- (2) -----------------------------------------------------------------------------
    two = answers["2"]
    places = [r for r in two["rows"] if r.get("section") == "where you hold it"]
    print("(2) every place holding item 19721:")
    for p in places:
        print(f"    {p['place']:40s} {p['count']}")
    total = sum(p["count"] for p in places if p.get("count") and p.get("kind") != "equipped")
    print(f"    sum {total:,}; the answer says held={two.get('held')}")
    own = call(questions, "do_i_hold", {"item": "Glob of Ectoplasm"})
    mine = {r["place"]: r["count"] for r in own["rows"] if r.get("section") == "place" and r.get("count")}
    theirs = {p["place"]: p["count"] for p in places if p.get("count")}
    same = mine == theirs and own.get("held") == two.get("held")
    print(f"    Compass's own do_i_hold: held={own.get('held')} places={mine} -> {'SAME' if same else 'DIFFERENT'}")
    problems += 0 if same else 1
    for a in (r for r in two["rows"] if r.get("section") == "average"):
        print(f"    average over {a['over']:8s} sell {a.get('sell')} buy {a.get('buy')} copper; covers {a['covers']} "
              f"({a['source']}, {a['points']} points)")
    paid = next(r for r in two["rows"] if r.get("section") == "what you paid")
    print(f"    his own average cost: {paid.get('average_cost')} copper over {paid.get('priced_units'):,} units "
          f"({paid.get('trades_on_record'):,} trades on record, {paid.get('recorded')})")
    # -- (4) -----------------------------------------------------------------------------
    karma = call(questions, "account", {"area": "wallet", "filter": "Karma", "question": SIX[3][1]})
    print(f"(4) one other currency by name: {karma.get('spoken')}")
    # -- (1) and (3) ---------------------------------------------------------------------
    for number in ("1", "3"):
        found = answers[number]
        steps = [r for r in found["rows"] if r.get("section") == "step"]
        print(f"({number}) {len(steps)} remaining steps:")
        for r in steps:
            what = r.get("step") or r.get("achievement")
            gate = r.get("time_gated") or ""
            block = r.get("blocked_by") or ""
            state = r.get("state") or ("done" if r.get("done") or r.get("enough") else "left")
            extra = f" | TIME-GATED: {gate}" if gate else ""
            extra += f" | BLOCKED, opened by: {block}" if block else ""
            if r.get("kind") == "the way there":
                extra += f" | mounts he lacks: {r.get('mounts_you_lack')}"
            if r.get("kind") == "mastery":
                extra += f" | {r.get('levels')}"
            print(f"    {r.get('number', '-')!s:>3} {state:8s} {r.get('kind')!s:10s} {what}{extra}")
    # -- (5) and (6) ---------------------------------------------------------------------
    five = answers["5"]
    furthest = five.get("furthest")
    print(f"(5) the account's furthest chapter: {furthest}")
    for r in (r for r in five["rows"] if r.get("section") == "chapter, the account"):
        print(f"    {r['order']:>2} {r['chapter']:32s} achievement {r['achievement_id']!s:>5}  {r['state']}")
    seen = [r for r in five["rows"] if r.get("section") == "character seen in a chapter's own maps"]
    print(f"    characters seen in a chapter's own maps: {len(seen)}")
    print("(6) each remaining chapter:")
    minutes = 0.0
    for r in (r for r in five["rows"] if r.get("section") == "chapter left"):
        minutes += r["minutes"] or 0
        print(f"    {r['order']:>2} {r['chapter']:32s} {r['minutes']!s:>6} min  {r['time']}  ({r['basis']})")
    print(f"    total {minutes:.1f} min; the answer says {five.get('minutes_left')} min over "
          f"{five.get('chapters_left')} chapters, {five.get('estimated_chapters')} of them estimated")
    # -- one story with the game's steps, per character on all 28 --------------------------
    problems += path_of_fire(questions)
    return problems


def path_of_fire(questions: Any) -> int:
    """Path of Fire per character, checked against the newest account record's character_story rows."""
    found = call(questions, "story", {"season": "Path of Fire"})
    rows = {r["character"]: r for r in found["rows"] if r.get("section") == "character"}
    settings = questions.world.his
    archive = Path(settings.storage.directory) / "market" / "account"
    newest = None
    for path in sorted(archive.rglob("*.jsonl.gz"), reverse=True):
        with gzip.open(path, "rt", encoding="utf-8") as handle:
            head = json.loads(handle.readline())
        if head.get("_compass", {}).get("job") == "account":
            newest = path
            break
    story_rows = {}
    with gzip.open(newest, "rt", encoding="utf-8") as handle:
        for line in handle:
            row = json.loads(line)
            if row.get("kind") == "character_story":
                story_rows[row["name"]] = set(row.get("value") or [])
    stories = questions.story_look.stories
    season = stories.season_named("Path of Fire")
    chapters = [c for c in season.chapters if c.has_steps]
    print(f"PATH OF FIRE per character ({len(chapters)} chapters with the game's steps), against "
          f"{newest.parent.name}/{newest.name}:")
    bad = 0
    for name in sorted(story_rows, key=str.lower):
        done = story_rows[name]
        # The check, apart from the look-up's own rule: the first chapter any of whose
        # steps is not in the character's rows.
        first_open = next((c.name for c in chapters if not all(s["id"] in done for s in c.steps if s["id"] < 10000)),
                          "")
        pof_done = sorted(i for c in chapters for s in c.steps if (i := s["id"]) in done)
        mine = rows.get(name, {})
        said = "finished" if mine.get("done") else (mine.get("in") or "not started")
        expected = first_open or "finished"
        if not any(pof_done):
            expected = "not started"
        agree = said == expected
        bad += 0 if agree else 1
        print(f"    {'SAME' if agree else 'DIFF'}  {name:24s} {len(pof_done):>2} of the season's steps done; "
              f"the look-up says {said!r}; the rows say {expected!r}")
    print(f"    {len(story_rows) - bad} of {len(story_rows)} characters agree")
    return bad
