"""Block 43, section 3 (his 241 and 256; the facts' PART 4): the ways a build page writes its loop that rotation 1's
reader refused, each read - and a page none of them reads is refused in plain words, never silently.

On 2 October nineteen of the thirty pages the refresh job read were refused: the ten revenant pages for their bar
(two legends, not five skills) and nine for their loop, written in five layouts rotation 1 did not read.  The pages
here are MADE: block 42's made build page (tests/fixtures/rotations) with a made rotation part in each layout - the
markers the readers look for, the tests' own words, the game's own skill numbers - never a page of the site's.
"""

from __future__ import annotations

import gzip
import json
import unittest
from pathlib import Path

from compass.rotations import layouts, shapes
from compass.rotations.skills import Reference

from tests.compass_support import temp_root

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "rotations"
FRAME = gzip.decompress((FIXTURES / "made-build.html.gz").read_bytes()).decode("utf-8")
SWAP = shapes.SWAP


def s(*ids: int) -> str:
    """A GW2 Armory skills embed, as the pages write one."""
    return f'<span data-armory-embed="skills" data-armory-ids="{",".join(str(i) for i in ids)}"></span>'


ARROW = '<i class="fas fa-arrow-right mx-1"></i>'


def expander(title: str) -> str:
    return f'<div class="flex font-medium cursor-pointer"><i class="fas fa-chevron-down"></i> {title} </div>'


def a_page(rotation: str, *, legends: tuple[int, int] | None = None) -> str:
    """The made frame, its rotation part replaced; with ``legends``, its bar the two legends of a revenant's page."""
    page = FRAME[:FRAME.index('<div id="skills"></div>')]
    if legends is not None:
        page = page.replace(s(13050, 13037, 13026, 13028, 77255), "")
        page += f'<div id="skills">{s(*legends)}</div>'
    else:
        page += '<div id="skills"></div>'
    return page + '<div id="rotation"></div>' + rotation + '<div id="crowd-control"></div></body></html>'


#: Layout 1, the deadeye pages': the loop in an expander after the opener, titled "Loop" or "... Loop:", its steps
#: in nested lists - a part's title above them, "x3" repeats, a step woven in, a note's skills, "A OR B".
LOOP_PARTS = (
    '<h3 id="opener">Opener</h3><p>Made precast: ' + s(13026) + ' before the made fight.</p>'
    '<ol><li>' + s(13028) + '</li><li>' + s(72927) + '</li></ol>'
    + expander("Made Loop:") +
    '<ol><li><p>The first made part, ' + s(72927) + '.</p><ol>'
    '<li>' + s(73041) + ' x3 ' + ARROW + ' ' + s(72896) + '</li>'
    '<li>' + s(72927) + ' (+ ' + s(56898) + ' during this made cast)</li>'
    '<li>' + s(73076) + ' (if made, use ' + s(72904) + ' instead)</li></ol></li>'
    '<li><p>The second made part.</p><ol>'
    '<li>' + s(77255) + ' OR ' + s(13028) + '</li><li>Made words with no skill</li>'
    '<li>4x ' + s(73005) + '</li></ol></li></ol>'
    + expander("Made words for later:") + '<ul><li>' + s(13026) + ' ' + ARROW + ' ' + s(13028) + '</li></ul>'
    + expander("Rotation Notes") + '<ul><li>' + s(13037) + ' made notes</li></ul>')

#: Layout 1 again, the evoker page's: a second "Rotation" heading, expanders "Opener", "Loop 1", "Loop 2", each
#: attunement a paragraph of its own skill and key, one skill an item.
ATTUNEMENTS = (
    '<p>Made words.</p><h3 id="rotation">Rotation</h3>'
    + expander("Opener") + '<p>' + s(5492) + ' (F1)</p><ol><li>' + s(77345) + ' (F5)</li></ol>'
    + expander("Loop 1") + '<p>' + s(5495) + ' (F4)</p><ol><li>' + s(71842) + ' (3)</li><li>' + s(72032) + ' (2)</li></ol>'
    '<p>' + s(5492) + ' (F1)</p><ol><li><p>' + s(79323) + ' (6)</p></li><li><p>Made: on to the next one</p></li></ol>'
    + expander("Loop 2") + '<p>' + s(5495) + ' (F4)</p><ol><li>' + s(71842) + ' (3)</li></ol>')

#: Layout 2, the berserker page's: two loops a table, a column each, ordered by the loop heading's own list.
LOOP_TABLES = (
    '<h3 id="opener">Opener</h3><ol><li>' + s(30343) + '</li></ol><h3 id="loop">Loop</h3>'
    '<ul><li>Made words about the two loops.<ul><li>Made Loop 1 ' + ARROW + ' Other Loop 1 ' + ARROW
    + ' Made Loop 2 ' + ARROW + ' Other Loop 2, repeat</li></ul></li></ul>'
    + expander("Made Loop") +
    '<table><thead><tr><th>Loop 1</th><th>Loop 2</th></tr></thead><tbody>'
    '<tr><td>1. ' + s(14510) + '</td><td>1. ' + s(14446) + '</td></tr>'
    '<tr><td>2. <a>Weapon Swap</a></td><td>2. ' + s(14554) + ' x 3</td></tr>'
    '<tr><td></td><td>3. <a>Weapon Swap</a></td></tr></tbody></table>'
    + expander("Other Loop") +
    '<table><thead><tr><th>Loop 1</th><th>Loop 2</th></tr></thead><tbody>'
    '<tr><td>1. ' + s(72897) + '</td><td>1. ' + s(73103) + '</td></tr>'
    '<tr><td>2. Weapon Swap</td><td>2. Weapon Swap</td></tr></tbody></table>')

#: Layout 3, the dragonhunter pages': a priority table, a weapon a column, "1. <skill> <key>".
PRIORITY_TABLE = (
    '<h3 id="opener">Opener</h3><ul><li>' + s(55027) + ' <code>Utility</code></li></ul>'
    '<h3 id="rotation-concept">Rotation Concept</h3><p>Made words: in this order.</p>'
    '<table><thead><tr><th>Longbow</th><th>Greatsword</th></tr></thead><tbody>'
    '<tr><td>1. ' + s(30364) + ' <code>Utility</code></td><td>1. ' + s(30364) + ' <code>Utility</code></td></tr>'
    '<tr><td>2. ' + s(29789) + ' <code>4</code></td><td>2. ' + s(9146) + ' <code>4</code></td></tr></tbody></table>'
    '<ul><li>' + s(30273) + ' <code>Elite</code> and ' + s(30025) + ' <code>Heal</code> made words</li></ul>')

#: Layout 4, the mechanist page's: one skill an item, off cooldown, under the loop heading and in a priority part.
PRIORITY_LISTS = (
    '<h3 id="opener">Opener</h3><ul><li>' + s(6004) + '</li></ul><h3 id="loop">Loop</h3>'
    '<p>Made words: off cooldown.</p><ul><li>' + s(6153) + '</li><li>' + s(6004) + '</li><li>' + s(6154) + '</li></ul>'
    + expander("Made Priority List") + '<ul><li>' + s(63345) + '</li><li>' + s(63121) + '</li></ul>')

#: ...and the tempest page's: a "Skill Priority" heading and its list.
SKILL_PRIORITY = (
    '<h3 id="opener">Opener</h3><ul><li>' + s(5696) + '</li></ul><h3 id="skill-priority">Skill Priority</h3>'
    '<p>Made words &gt; more made words &gt; ' + s(29706) + '</p>'
    '<ul><li>' + s(5678) + '</li><li>' + s(30662) + '</li><li>' + s(25499) + '</li></ul>')

#: The revenant pages': the bar two legends; the loop in parts named after a legend, under the loop heading - one in
#: a list, one in a table whose heads swap.
LEGENDS = (76610, 28134)
REVENANT = (
    '<h3 id="opener">Opener</h3><ul><li>' + s(27107) + '</li></ul><h3 id="loop">Loop</h3>'
    + expander("Made Legend Stance") +
    '<ul><li>' + s(76805) + '</li><li>' + s(76968) + '</li><li>Made auto attack words x2</li>'
    '<li>' + ARROW + ' Swap to ' + s(28134) + '</li></ul>'
    + expander("Other Made Stance") +
    '<table><thead><tr><th>' + ARROW + ' Starts in ' + s(28134) + '</th></tr></thead><tbody><tr><td><ul>'
    '<li><p>' + s(27107) + '</p></li><li>' + s(29233) + ' (if made, use ' + s(28472) + ' instead)</li></ul></td></tr>'
    '</tbody><thead><tr><th>' + ARROW + ' Swap to ' + s(76610) + '</th></tr></thead><tbody><tr><td><ul>'
    '<li>' + s(77291) + '</li><li>' + ARROW + ' Weapon Swap to a made weapon</li></ul></td></tr></tbody></table>')


class EachLayoutIsReadTests(unittest.TestCase):
    def read(self, rotation: str, **kw) -> dict:  # noqa: ANN003
        return shapes.build_page(a_page(rotation, **kw))

    def test_loop_parts_after_the_opener(self) -> None:
        said = self.read(LOOP_PARTS)
        self.assertEqual([[73041, 73041, 73041, 72896, 72927, 56898, 73076, 77255, 73005, 73005, 73005, 73005]],
                         said["sequences"], "the repeats, the woven step, no note's skill, the first of an OR, the "
                                            "part's title never a step, a part not titled Loop left out")
        self.assertEqual(("loop", [13026], [[13028], [72927]]), (said["loop_kind"], said["precast"], said["opener"]))

    def test_an_opener_and_loops_written_as_parts_with_their_attunements(self) -> None:
        said = self.read(ATTUNEMENTS)
        self.assertEqual([[5495, 71842, 72032, 5492, 79323], [5495, 71842]], said["sequences"])
        self.assertEqual([[5492], [77345]], said["opener"], "the opener written as a part of its own")

    def test_loop_tables_in_the_order_the_loop_heading_names_them(self) -> None:
        said = self.read(LOOP_TABLES)
        self.assertEqual([[14510, SWAP], [72897, SWAP], [14446, 14554, 14554, 14554, SWAP], [73103, SWAP]],
                         said["sequences"])
        self.assertEqual("loop", said["loop_kind"])

    def test_a_priority_table_a_weapon_a_column(self) -> None:
        said = self.read(PRIORITY_TABLE)
        self.assertEqual(([[30364, 29789], [30364, 9146]], "priority"), (said["sequences"], said["loop_kind"]))

    def test_priority_lists_one_skill_an_item(self) -> None:
        said = self.read(PRIORITY_LISTS)
        self.assertEqual(([[6153, 6004, 6154], [63345, 63121]], "priority"), (said["sequences"], said["loop_kind"]))
        said = self.read(SKILL_PRIORITY)
        self.assertEqual(([[5678, 30662, 25499]], "priority"), (said["sequences"], said["loop_kind"]))

    def test_a_revenants_two_legends_and_its_parts_named_after_them(self) -> None:
        said = self.read(REVENANT, legends=LEGENDS)
        self.assertEqual({"legends": [76610, 28134]}, said["bar"])
        self.assertEqual([[76805, 76968, 28134], [27107, 29233, 76610, 77291, SWAP]], said["sequences"],
                         "a head that swaps is a step, one that only says where it starts is not; a note's skill is not")

    def test_a_page_none_reads_is_refused_in_plain_words(self) -> None:
        with self.assertRaises(shapes.ShapeChanged) as said:
            self.read('<h3 id="opener">Opener</h3><ul><li>' + s(6004) + '</li></ul><h3>Made heading</h3>'
                      '<p>Made words and ' + s(6153) + ' and nothing a reader reads.</p>')
        self.assertEqual("the build page's rotation has no loop Compass can read: no skills joined by arrows, no "
                         "named loops, no loop part or loop table, no priority table or list", str(said.exception))
        with self.assertRaisesRegex(shapes.ShapeChanged, "no two legends either"):
            shapes.build_page(a_page(REVENANT, legends=LEGENDS).replace(s(*LEGENDS), s(76610)))


class OneItemsStepsTests(unittest.TestCase):
    def test_the_rules_of_an_item(self) -> None:
        def steps(html: str) -> list[int]:
            return layouts.steps(f"<ul><li>{html}</li></ul>")

        self.assertEqual([1, 1, 1, 1], steps("4x " + s(1)))
        self.assertEqual([1, 1, 2], steps(s(1) + " x 2 " + ARROW + " " + s(2)))
        self.assertEqual([1] * layouts.MOST_REPEATS, steps(s(1) + " x99"))
        self.assertEqual([1, 2], steps(s(1) + " (+ " + s(2) + " during the cast)"))
        self.assertEqual([1], steps(s(1) + " (when made, " + s(2) + " instead)"))
        self.assertEqual([1], steps(s(1) + " OR " + s(2)))
        self.assertEqual([SWAP], steps("Weapon Swap to a made weapon"))
        self.assertEqual([], steps("Made words, no skill"))


class TheLegendsListTests(unittest.TestCase):
    def a_reference(self, legends: bool = True) -> Reference:
        root = temp_root()
        folder = root / "api-legends"
        folder.mkdir(parents=True)
        rows = [{"_compass": {"endpoint": "legends"}}]
        if legends:
            # The game's own two legends of the Conduit pages (the one live read of 2 October: Legend8, Legend2).
            rows += [{"id": "Legend8", "code": 8, "swap": 76610, "heal": 77043, "elite": 76968,
                      "utilities": [77243, 77291, 76805]},
                     {"id": "Legend2", "code": 2, "swap": 28134, "heal": 26937, "elite": 28406,
                      "utilities": [29209, 28231, 27107]}]
        (folder / "legends.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
        return Reference(root)

    def test_two_stances_read_into_their_legends(self) -> None:
        bar = self.a_reference().legend_bar([76610, 28134])
        self.assertEqual((77043, [77243, 77291, 76805], 76968), (bar["heal"], bar["utilities"], bar["elite"]))
        self.assertEqual(["Legend8", "Legend2"], [one["legend"] for one in bar["legends"]])

    def test_each_legends_skills_sit_in_their_keys(self) -> None:
        ref = self.a_reference()
        bar = ref.legend_bar([76610, 28134])
        slots = {skill: ref.slot_of(skill, profession="Revenant", bar=bar, sets={})[0]
                 for skill in (77043, 76805, 76968, 26937, 27107, 28406)}
        self.assertEqual({77043: "heal", 76805: "utility3", 76968: "elite", 26937: "heal", 27107: "utility3",
                          28406: "elite"}, slots)

    def test_a_legends_list_not_read_or_lacking_one_says_so(self) -> None:
        with self.assertRaisesRegex(LookupError, "the game's legends list is not read on this PC yet"):
            self.a_reference(legends=False).legend_bar([76610, 28134])
        with self.assertRaisesRegex(LookupError, "no legend whose stance is skill 28494"):
            self.a_reference().legend_bar([76610, 28494])

    def a_renegades_reference(self, skills: list[dict]) -> Reference:
        """The game's own Legend5 (the renegade's: its stance 41858) and Legend2, and the skills list's rows given."""
        ref = self.a_reference()
        rows = [{"id": "Legend5", "code": 5, "swap": 41858, "heal": 45686, "elite": 45773,
                 "utilities": [42949, 40485, 41220]},
                {"id": "Legend2", "code": 2, "swap": 28134, "heal": 26937, "elite": 28406,
                 "utilities": [29209, 28231, 27107]}]
        (ref.root / "api-legends" / "legends.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n",
                                                                encoding="utf-8")
        (ref.root / "api-skills").mkdir()
        (ref.root / "api-skills" / "skills.jsonl").write_text("\n".join(json.dumps(r) for r in skills) + "\n",
                                                              encoding="utf-8")
        return ref

    def test_a_renegades_legend_named_by_another_stance_skill_is_found_through_the_skills_list(self) -> None:
        # Block 45, 1(a) (his 282): the four renegade pages name their legend by 46409, "Legendary Renegade Stance",
        # which the game's skills list ties by its flip skill to 41858 - the legends list's Legend5.
        ref = self.a_renegades_reference([
            {"id": 41858, "name": "Legendary Renegade Stance", "type": "Profession", "flip_skill": None},
            {"id": 46409, "name": "Legendary Renegade Stance", "type": "Profession", "flip_skill": 41858}])
        bar = ref.legend_bar([46409, 28134])
        self.assertEqual(["Legend5", "Legend2"], [one["legend"] for one in bar["legends"]])
        self.assertEqual((45686, [42949, 40485, 41220], 45773), (bar["heal"], bar["utilities"], bar["elite"]))
        self.assertEqual(46409, bar["legends"][0]["stance"], "the page's own stance skill, as it named it")
        self.assertEqual(["Legend5", "Legend2"], [one["legend"] for one in ref.legend_bar([41858, 28134])["legends"]])

    def test_the_flip_the_other_way_and_the_same_name_and_nothing_that_ties_them(self) -> None:
        ref = self.a_renegades_reference([
            {"id": 41858, "name": "Legendary Renegade Stance", "type": "Profession", "flip_skill": 46409},
            {"id": 46409, "name": "Legendary Renegade Stance", "type": "Profession", "flip_skill": None}])
        self.assertEqual("Legend5", ref.legend_of(46409)["id"], "the legend's stance flips to the page's skill")
        ref = self.a_renegades_reference([
            {"id": 41858, "name": "Legendary Renegade Stance", "type": "Profession"},
            {"id": 46409, "name": "Legendary Renegade Stance", "type": "Profession"},
            {"id": 99999, "name": "A Made Stance", "type": "Profession"}])
        self.assertEqual("Legend5", ref.legend_of(46409)["id"], "the one legend whose stance has the same name")
        self.assertIsNone(ref.legend_of(99999))
        with self.assertRaisesRegex(LookupError, "no legend whose stance is skill 99999"):
            ref.legend_bar([99999, 28134])


if __name__ == "__main__":
    unittest.main()
