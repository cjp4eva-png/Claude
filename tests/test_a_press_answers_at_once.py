"""The park button answers at once - and every button like it (block 55, section 3; THE list item 201; his 409).

"park here" posted /api/command/park and then asked for the whole Command Center again; nothing on the button changed
until that answer came, and the post TOGGLES, so a second press inside the wait took the spot off again: on 11 October
his three presses on Large Chest of Vigilance within six seconds parked it (17:51:43), took it off (17:51:48) and parked
it again (17:51:49), and he saw "nothing happens".  Now the moment he presses, the button shows what it will be and
takes no second press until the post has answered; the post's own answer sets it; an answer with an "error" puts it
back with the error beside it in muted words; then the whole screen reloads as before.  Every button on the Command
Center that posts does the same, through one function of the page (command.js ``press``).
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

from compass import tasks
from compass.command import Mine
from compass.projects import ProjectStore
from compass.screens import command

from tests.compass_support import temp_root
from tests.test_parking_spots import NOW, SPOTS, a_store_and_plans

WEB = Path(__file__).resolve().parent.parent / "compass" / "web"


def page(name: str) -> str:
    return (WEB / name).read_text(encoding="utf-8")


class TheWordsAfterAPressTests(unittest.TestCase):
    """The page writes no words of its own: what a button says after a press comes down in the payload."""

    def setUp(self) -> None:
        self.mine = Mine(path=Mine.file(temp_root() / "state"))
        self.store, self.plans = a_store_and_plans()

    def test_the_parking_list_carries_both_of_the_buttons_words(self) -> None:
        said = command.parking(self.mine, self.store, self.plans, SPOTS)
        self.assertEqual({"park": "park here", "parked": "parked · take it off"}, said["actions"])

    def test_a_parked_row_he_ticks_says_his_tick_and_untick_says_what_the_bags_say(self) -> None:
        self.mine.add("Large Chest of Vigilance", kind=command.PARKING_KIND, cadence="daily")
        row = command.checklist(None, self.mine, self.store, self.plans, {}, NOW, None, SPOTS)["yours"][0]
        self.assertEqual({"state": "☑ done today, you said", "ticked": True}, row["pressed"])
        found = self.mine.activities[0]
        self.mine.tick(found.id, done=True, now=NOW)
        row = command.checklist(None, self.mine, self.store, self.plans, {}, NOW, None, SPOTS)["yours"][0]
        self.assertEqual("☑ done today, you said", row["state"])
        self.assertEqual({"state": "☐ I did this today", "ticked": False}, row["pressed"])

    def test_his_own_row_in_the_appointments_box_carries_the_other_tick(self) -> None:
        self.mine.add("Kill 25 for Karmic Retribution", cadence="daily")
        box = command.appointments(ProjectStore([]), {}, self.mine, {}, NOW)
        tick = box["yours"][0]["tick"]
        self.assertEqual("☐ tick it yourself", tick["text"])
        self.assertEqual({"text": tasks.TICKED_BY_YOU["daily"], "ticked": True}, tick["pressed"])


class ThePageTests(unittest.TestCase):
    """command.js: every post goes through ``press``, which answers at once and takes one press at a time."""

    def setUp(self) -> None:
        self.js = page("command.js")

    def test_no_post_waits_for_the_whole_reload_with_nothing_shown(self) -> None:
        self.assertEqual([], re.findall(r"post\([^;]*\)\.then\(reload\)", self.js))
        calls = re.findall(r"\bpost\(", self.js)
        self.assertEqual(2, len(calls), "the function itself and the one call inside press: " + str(calls))
        self.assertEqual(7, len(re.findall(r"\bpress\(", self.js)) - 1,
                         "park, three ticks, pin, add - and every unpin and remove through takeOff's one")
        self.assertEqual(4, len(re.findall(r"(?<!function )\btakeOff\(line, ", self.js)),
                         "the two unpins and the two removes")

    def test_press_shows_at_once_and_takes_one_press(self) -> None:
        body = self.js[self.js.index("function press("):self.js.index("function takeOff(")]
        self.assertIn("if (!button || button.disabled) return null;", body)
        self.assertLess(body.index("button.disabled = true;"), body.index("opts.now()"))
        self.assertLess(body.index("opts.now()"), body.index("post(path, body)"),
                        "the button changes before the post is sent, not when the reload answers")
        self.assertIn("answer.error", body)
        self.assertIn('"muted pressfault"', body)
        self.assertIn("return reload();", body)

    def test_two_presses_of_the_same_thing_within_a_second_are_one(self) -> None:
        # The post answers in about ten milliseconds on DEDICATED-PC: a second press 40 ms after the first came after
        # the answer and took the spot off again (the served window, block 55's truth); the reload draws new buttons.
        self.assertIn("var ONE_PRESS_MS = 1000;", self.js)
        body = self.js[self.js.index("function press("):self.js.index("function takeOff(")]
        self.assertIn("if (Date.now() - (lastPressed[thing] || 0) < ONE_PRESS_MS) return null;", body)
        self.assertLess(body.index("lastPressed[thing] = Date.now();"), body.index("post(path, body)"))
        self.assertIn('if (k !== "done" && k !== "on")', body, "a tick and its untick are the same thing")
        self.assertIn("delete lastPressed[thing];", body, "an error lets him press again at once")
        js = page("map.js")
        self.assertIn("var waypointsPressed = {};", js)
        self.assertIn("if (Date.now() - (waypointsPressed[d.unlocked.map_id] || 0) < 1000) { box.checked = !on; return; }",
                      js)

    def test_the_park_button_shows_what_it_will_be(self) -> None:
        body = self.js[self.js.index('var park = cell("park");'):self.js.index("table.appendChild(r);")]
        self.assertIn("press(parkButton, \"/api/command/park\"", body)
        self.assertIn("look(parkButton, !parked)", body, "at once: the other words and the other look")
        self.assertIn("parked = !!answer.parked; look(parkButton, parked)", body, "the post's own answer sets it")
        self.assertIn("(on ? actions.parked : actions.park)", body, "the words are the payload's")
        self.assertIn('button.classList.toggle("on", on)', body)

    def test_the_map_box_mark_takes_one_press_and_its_answer(self) -> None:
        js = page("map.js")
        body = js[js.index('box.addEventListener("change"'):js.index("mark.appendChild(box);")]
        self.assertLess(body.index("box.disabled = true;"), body.index("fetch(\"/api/command/waypoints\""))
        self.assertIn("box.checked = !!answer.on;", body)
        self.assertIn("box.checked = !on;", body)
        self.assertIn('"muted pressfault"', body)


if __name__ == "__main__":
    unittest.main()
