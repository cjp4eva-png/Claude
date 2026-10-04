"""The four build sites read once at a game update (block 49, sections 1 and 2; THE list items 197 and 198).

On MADE pages in each site's shape (his 170: nothing of a site's own text or pages in this repository) - a made
aw2.help tags list, categories list and feed, a made MetaBattle list and build page, a made GuildJen list and build
page, a made Snow Crows AccessiBuilds list and page - carrying the game's own skill and specialisation numbers of the
thief slice of tests/fixtures/rotations/reference.  Never the network: every request answered by a made transport.
"""

from __future__ import annotations

import gzip
import html
import json
import unittest
from pathlib import Path

from gw2api.transport import Headers, HTTPResponse

from compass.http import HttpClient
from compass.pipeline import ReferenceStore
from compass.rotations import accessibuilds, aw2, chips, guildjen, metabattle, shapes, sites
from compass.rotations.site_source import (Aw2RotationsSource, GuildJenRotationsSource, MetaBattleRotationsSource,
                                           site_index)
from compass.rotations.skills import Reference
from compass.rotations.source import Puller

from tests.compass_support import make_settings, temp_root
from tests.test_rotations import PAGE as SC_PAGE, REFERENCE

#: A made daredevil's bar (heal, three utilities, elite), its trait lines (Deadly Arts, Critical Strikes, Daredevil)
#: and its staff's five skills - the game's own numbers.
BAR = [13021, 13037, 13093, 13028, 13082]
SPECS = [28, 35, 7]
STAFF = [30614, 29911, 30520, 30775, 30597]
F_BAR = [13014]


def chip(skill: int, name: str = "") -> str:
    """A skill chip as aw2.help and MetaBattle write one (the number, the name as text beside it)."""
    return f'<span class="armory-inline" data-armory-embed="skills" data-armory-ids="{skill}"></span> {name}'


# ---------------------------------------------------------------- aw2.help --

def aw2_row(slug: str, icon: str, date: str, apm: str, balance: str) -> str:
    figure = f" - {apm}&nbsp;APM" if apm else ""
    return (f'<p>&nbsp;<img style="height: 1em;" src="/images/icons/{icon}.png"/>&nbsp;<a href="https://aw2.help/builds/'
            f'{slug}/">Made {slug} [pDPS]</a>\n  - \n  <time datetime="{date}">{date}</time> - 30k DPS{figure}\n'
            f'  <span style="color: LightGreen;">&nbsp;Balance:&nbsp;{balance}&nbsp;</span>\n</p>')


AW2_SLUGS = [f"made-{n}" for n in range(1, 22)]


def aw2_tags() -> str:
    apm = {"made-1": "20", "made-2": "51-71, 30 (Made)"}
    rows = "".join(aw2_row(s, "daredevil", "2026-01-02", apm.get(s, ""), "2026-01") for s in AW2_SLUGS)
    low = aw2_row("made-1", "daredevil", "2026-01-02", "20", "2026-01")
    return (f'<h2 id="lowcog">#<a href="https://aw2.help/tags/lowcog/">lowcog</a></h2>{low}'
            f'<h2 id="daredevil">#<a href="https://aw2.help/tags/daredevil/">daredevil</a></h2>{rows}')


def aw2_categories() -> str:
    group = "".join(f'<p><a href="https://aw2.help/builds/{s}/">x</a></p>' for s in AW2_SLUGS[1:])
    return (f'<h2 id="group">#<a href="https://aw2.help/categories/group/">group</a></h2>{group}'
            f'<h2 id="solo">#<a href="https://aw2.help/categories/solo/">solo</a></h2>'
            f'<p><a href="https://aw2.help/builds/made-1/">x</a></p>')


def aw2_body(steps: bool = True) -> str:
    rotation = (f'<h2 id="rotation">Rotation</h2><p>Precasts - {chip(13082, "made")}</p>'
                f'<p>Your CC skills are:</p><ol><li>{chip(13028)}</li></ol>'
                f'<p>Priority:</p><ol><li>{chip(30775)} (Staff 4)</li><li>{chip(29911)} -&gt; {chip(30520)}</li>'
                f'<li>Use {chip(13037)} on cooldown. You may wait for a made reason.</li></ol>'
                f'<h2 id="crowd-control">Crowd Control</h2><ol><li>{chip(13028)}</li></ol>') if steps else \
        '<h2 id="notes">Notes</h2><p>No list here.</p>'
    return ('<h2 id="build">Build</h2><pre><code>[&amp;DQUcMhMuBzcAAAAA]</code></pre>'
            f"<div data-armory-embed='skills' data-armory-ids='{','.join(map(str, BAR))}'></div>"
            f"<div data-armory-embed='specializations' data-armory-ids='{','.join(map(str, SPECS))}'></div>"
            '<table class="weapontable"><tr><td>x</td><td>Staff</td></tr></table>' + rotation)


def aw2_feed(missing: str = "") -> str:
    entries = "".join(f'<entry><title>t</title><link rel="alternate" href="https://aw2.help/builds/{s}/"/>'
                      f'<content type="html">{html.escape(aw2_body(s != "made-3"))}</content></entry>'
                      for s in AW2_SLUGS if s != missing)
    return f'<feed><entry><link href="https://aw2.help/guides/made/"/><content>x</content></entry>{entries}</feed>'


# ---------------------------------------------------------------- MetaBattle --

MB_TITLES = [f"Daredevil_-_Made_{n}" for n in range(1, 12)]


def mb_list(titles: list[str]) -> str:
    return "".join(f'<div class="build-row"><div class="build-row-title"><a href="/wiki/Build:{t}" title="t">x</a></div>'
                   f'</div>' for t in titles)


def mb_page(usage: str = "") -> str:
    usage = usage or (
        '<h2><span id="Usage">Usage</span></h2><h3><span id="Tips">Tips</span></h3><ol><li>'
        + chip(13028, "Caltrops") + '</li><li>' + chip(13037, "Spider Venom") + '</li></ol>'
        '<h3><span id="Made_Rotation">Made Rotation</span></h3><p><big>Opener</big></p><ol>'
        f'<li>{chip(13082, "Thieves Guild")}</li><li>{chip(30775, "Dust Strike")} ⇒ {chip(29911, "Weakening Whirl")}</li></ol>'
        '<p><big>Staff Loop</big></p><ol>'
        f'<li>{chip(30520, "Debilitating Arc")} x2</li>'
        f'<li>{chip(30597, "Vault")} and {chip(13037, "Spider Venom")} during the cast</li>'
        f'<li>{chip(29911, "Weakening Whirl")} - only if a made reason</li>'
        '<li> Weapon Swap</li><li>Follow priority list until Weapon Swap is available</li>'
        '<li>Return to start of Staff loop</li><li>' + chip(13093, "Devourer Venom") + '</li></ol>'
        '<h2>Next</h2>')
    return ('<title>Daredevil - Made 1 - MetaBattle Guild Wars 2 Builds</title>'
            '<div class="alert alert-success" style="x">This build was last updated on <b>January 02, 2026</b> and is '
            'up to date for the <b>January 01, 2026</b> patch.</div>'
            '<h2><span id="Skill_Bar">Skill Bar</span></h2>'
            '<div class="d-flex flex-row" style="x">Staff</div><div class="d-flex flex-column"><div style="x" '
            f'data-armory-embed="skills" data-armory-ids="{",".join(map(str, STAFF))}"></div></div>'
            '<div class="d-flex flex-row" style="x">Utility</div><div class="d-flex flex-row"><div style="x" '
            f'data-armory-embed="skills" data-armory-ids="{",".join(map(str, BAR))}"></div></div>'
            '<h2>Template</h2><div class="build-template-code mb-3 me-2">[&amp;DQUcMhMuBzcAAAAA]</div>'
            + "".join(f'<div class="specialization-embed-row" data-armory-embed="specializations" data-armory-ids="{s}">'
                      f'</div>' for s in SPECS) + usage)


# ---------------------------------------------------------------- GuildJen --

GJ_URLS = [f"https://guildjen.com/made-{n}-build/" for n in range(1, 12)]


def gj_list(urls: list[str]) -> str:
    return "".join(f'<tr class="gjpt-data-row" data-f-post_role="dps"><td data-label="">'
                   f'<img alt="daredevil gw2 build"/></td><td data-label="Name"><a href="{u}">Made {i}</a></td>'
                   f'<td data-label="Role">DPS</td></tr>' for i, u in enumerate(urls))


def gj_page(prose: str = "") -> str:
    prose = prose or ('<p><strong>Role:</strong> DPS </p>'
                      '<p><strong>CC – Crowd Control Skills:</strong></p><ul><li>Caltrops, Staff 5</li></ul>'
                      '<p><strong>Made Staff Combo:</strong></p><ul><li>Staff 4 &gt; F1 &gt; “Spider Venom” &gt; 2 '
                      '(made note) &gt; 35 &gt; Dodge &gt; Swap</li><li>Caltrops + Staff 1</li></ul>')
    bars = "".join(f'<span data-gw2-embed="skills" data-gw2-id="{",".join(map(str, ids))}"></span>'
                   for ids in (F_BAR, STAFF, BAR))
    traits = "".join(f'<span data-gw2-embed="traitline" data-gw2-id="{s}" data-gw2-traits="1,2,3"></span>' for s in SPECS)
    return ('<h1 class="is-title post-title">Made Staff Daredevil Build</h1><span class="meta-item date"><time '
            'datetime="x">Jan 01, 2025</time></span><span class="meta-item has-next-icon date-modified">'
            '<span class="updated-on">Updated:</span><time class="post-date" datetime="x">Jan 2, 2026</time></span>'
            '<article id="post-1" class="post post_class-thief post_role-dps">' + prose + bars + traits +
            '<p><strong>Chat Code:</strong></p><pre><code>&#91;&amp;DQUcMhMuBzcAAAAA]</code></pre>'
            '<figure><table><tr><td>gear</td></tr></table></figure></article>')


# ---------------------------------------------------------------- Snow Crows' AccessiBuilds --

ACCESSI_SLUGS = ["made-one", "made-two", "made-three", "made-four", "made-five"]


def accessi_list(more: bool = False) -> str:
    rows = "".join(f'<a href="/builds/accessibuilds/thief/{s}" class="p-4"><div><h2 class="block font-medium w-80">'
                   f'Made {s}</h2><div class="text-sm text-neutral-400 pt-1 capitalize">Staff <i></i></div></div>'
                   f'<span class="text-sm text-neutral-400 hidden md:inline">Jan 02, 2026</span></a>'
                   for s in ACCESSI_SLUGS)
    snapshot = html.escape(json.dumps({"data": {"perPage": 20, "hasMorePages": 1 if more else 0},
                                       "memo": {"name": "builds.build-list"}}), quote=True)
    return (f'<script src="/livewire/livewire.min.js" data-csrf="made-token"></script>'
            f'<div wire:snapshot="{snapshot}"><h2 class="text-lg font-medium pl-6">Daredevil</h2>{rows}</div>')


def accessi_page() -> str:
    head = SC_PAGE.decode("utf-8").split("<h3>Skills</h3>")[0].replace(
        '<a href="https://dps.report/made-20260101-000000_golem">the made log</a>', "")
    rest = SC_PAGE.decode("utf-8").split("<h3>Skills</h3>", 1)[1]
    words = ('<div class="md:inline block mb-2"><i class="fa-solid fa-calendar mr-1"></i> Updated <span class="x">'
             'Jan 02, 2026</span></div><div class="md:inline"><i class="fa-solid fa-info-circle mr-1 "></i> <span '
             'class="x">AccessiBuilds - January 2026 Balance</span></div>'
             '<button x-on:click="copy(&#39;[&amp;DQUcMhMuBzcAAAAA]&#39;)">Build Template</button>')
    rotation = ('<div id="rotation"><h3 id="key">Key Concepts</h3><p>' + chip(13026) + '</p>'
                '<h3 id="opener">Opener</h3><ol><li>' + chip(13028) + '</li><li>' + chip(13050) + '</li></ol>'
                '<h3 id="step-one">Step One</h3><p>Use these off cooldown:</p><ul><li>' + chip(13037) + '</li>'
                '<li>' + chip(13028) + '</li></ul><p>Put these on auto cast:</p><ul><li>' + chip(13014) + '</li></ul>'
                '<h3 id="step-two">Step Two</h3><p>Add ' + chip(77255) + '.</p></div><div id="crowd-control"></div>')
    page = head + words + "<h3>Skills</h3>" + rest
    return page.replace("</body>", rotation + "</body>") if "</body>" in page else page + rotation


class Answers:
    """Made sites: a dict of address -> body; anything else 404, every address asked written down."""

    def __init__(self, answers: dict[str, str | bytes]) -> None:
        self.answers = {k: (v.encode("utf-8") if isinstance(v, str) else v) for k, v in answers.items()}
        self.asked: list[str] = []
        self.failing: set[str] = set()

    def request(self, method, url, *, headers=None, timeout=None, body=None):  # noqa: ANN001, ANN201
        from gw2api.errors import TransportError

        self.asked.append(url)
        if url in self.failing:
            raise TransportError("made: the site does not answer", url=url)
        if url in self.answers:
            return HTTPResponse(200, url, Headers({"Content-Length": str(len(self.answers[url]))}), self.answers[url])
        return HTTPResponse(404, url, Headers(), b"")


def ref() -> Reference:
    return Reference(REFERENCE)


class TheChipRules(unittest.TestCase):
    """chips.item_steps: chains, repeats, woven casts, notes, the first of "or", weapon swaps, the loop's end."""

    def steps(self, fragment: str) -> list:
        return chips.item_steps(chips.blocks(f"<ol><li>{fragment}</li></ol>")[1]["tokens"])

    def test_a_chain_in_order(self) -> None:
        self.assertEqual([1, 2, 3], self.steps(f'{chip(1, "A")} ⇒ {chip(2, "B")} -&gt; {chip(3, "C")}'))

    def test_x2_after_a_skill_and_its_name(self) -> None:
        self.assertEqual([1, 1], self.steps(f'{chip(1, "A made name")} x2'))

    def test_a_cast_woven_in(self) -> None:
        self.assertEqual([1, 2], self.steps(f'{chip(1, "A")} and {chip(2, "B")} during the cast to start it'))

    def test_a_note_after_the_steps_ends_them(self) -> None:
        self.assertEqual([1], self.steps(f'{chip(1, "A")} - only if {chip(2, "B")} is down'))
        self.assertEqual([1], self.steps(f'Active {chip(1, "A")}, but do not throw {chip(2, "B")} yet'))

    def test_a_condition_before_any_step_is_advice(self) -> None:
        self.assertEqual([], self.steps(f'Follow the list until {chip(2, "B")} is available'))

    def test_a_dash_label_before_the_steps(self) -> None:
        self.assertEqual([1], self.steps(f'Opening - {chip(1, "A")} (made 4)'))

    def test_the_first_of_or(self) -> None:
        self.assertEqual([1], self.steps(f'{chip(1, "A")} or {chip(2, "B")}'))

    def test_a_bracket_is_a_note_unless_it_weaves(self) -> None:
        self.assertEqual([1, 3], self.steps(f'{chip(1, "A")} (with {chip(2, "B")}) (+ {chip(3, "C")} during this cast)'))

    def test_a_weapon_swap_and_the_loops_end(self) -> None:
        self.assertEqual([chips.SWAP], self.steps(" Weapon Swap"))
        self.assertEqual([], self.steps("Follow priority list until Weapon Swap is available"))
        self.assertEqual([chips.LOOP_END], self.steps("Return to start of Staff loop"))


class Aw2Read(unittest.TestCase):
    def test_the_tags_list_with_its_date_balance_apm_and_low_marks(self) -> None:
        found = aw2.tags(aw2_tags())
        self.assertEqual(21, len(found))
        one = found["made-1"]
        self.assertEqual(("2026-01-02", "Balance: 2026-01", 20, "20", True, ["lowcog"], "pDPS", "daredevil"),
                         (one["date"], one["balance"], one["apm"], one["apm_words"], one["low_intensity"],
                          one["low_tags"], one["role"], one["icon"]))
        self.assertEqual((None, "51-71, 30 (Made)"), (found["made-2"]["apm"], found["made-2"]["apm_words"]),
                         "a figure that is not one number stays the site's own")
        self.assertEqual((None, "", False), (found["made-3"]["apm"], found["made-3"]["apm_words"],
                                             found["made-3"]["low_intensity"]))

    def test_a_tags_list_that_lost_its_rows_is_refused(self) -> None:
        with self.assertRaises(shapes.ShapeChanged):
            aw2.tags(aw2_row("made-1", "daredevil", "2026-01-02", "", "2026-01"))

    def test_the_categories_and_the_feeds_bodies(self) -> None:
        self.assertEqual(["solo"], aw2.categories(aw2_categories())["made-1"])
        self.assertEqual(["group"], aw2.categories(aw2_categories())["made-2"])
        bodies = aw2.feed(aw2_feed())
        self.assertEqual(21, len(bodies), "the guide pages are left out")
        part = aw2.build_part(bodies["made-1"])
        self.assertEqual(("[&DQUcMhMuBzcAAAAA]", {"heal": 13021, "utilities": [13037, 13093, 13028], "elite": 13082},
                          SPECS, ["Staff"]), (part["chat_code"], part["bar"], part["specializations"], part["weapons"]))

    def test_a_numbered_list_inside_a_bullet(self) -> None:
        body = ('<h2 id="rotation">Rotation</h2><h4>Made combo</h4><ul><li>Made words ' + chip(13037) + '</li>'
                '<li>Your combo will therefore be:<ol><li>' + chip(30775) + '</li><li>' + chip(29911) + '</li></ol>'
                '</li></ul><ol><li>' + chip(30520) + '</li></ol>')
        self.assertEqual([30775, 29911, 30520], aw2.rotation(body)["priority"], "a bullet's prose is no step")

    def test_the_rotation_an_opener_and_a_priority(self) -> None:
        said = aw2.rotation(aw2_body())
        self.assertEqual([13082], said["opener"])
        self.assertEqual([30775, 29911, 30520, 13037], said["priority"], "crowd control left out, the note ends a step")
        self.assertEqual("chips", said["form"])
        said = aw2.rotation(aw2_body(steps=False))
        self.assertEqual(([], [], "the page's rotation has no numbered list of skills Compass can read"),
                         (said["opener"], said["priority"], said["why"]))


class MetaBattleRead(unittest.TestCase):
    def test_the_list_and_its_low_intensity_mark(self) -> None:
        rows = metabattle.build_list(mb_list(MB_TITLES + ["Daredevil_-_Low_Intensity_Made", MB_TITLES[0]]), "raid")
        self.assertEqual(12, len(rows), "a build listed twice is one")
        self.assertEqual(("Daredevil - Made 1", "daredevil-made-1", "raid", False),
                         (rows[0]["name"], rows[0]["slug"], rows[0]["mode"], rows[0]["low_intensity"]))
        self.assertTrue(rows[-1]["low_intensity"])

    def test_the_pages_words_kept_as_it_writes_them(self) -> None:
        said = metabattle.page(mb_page())
        self.assertEqual("last updated on January 02, 2026 and is up to date for the January 01, 2026 patch",
                         said["updated"])
        self.assertEqual(("[&DQUcMhMuBzcAAAAA]", {"heal": 13021, "utilities": [13037, 13093, 13028], "elite": 13082},
                          [["Staff"]], SPECS), (said["chat_code"], said["bar"], said["weapons"], said["specializations"]))

    def test_the_opener_and_the_named_loop_to_its_return(self) -> None:
        said = metabattle.rotation(mb_page())
        self.assertEqual(("loop", "Made Rotation"), (said["kind"], said["variant"]), "the tips are left out")
        self.assertEqual([13082, 30775, 29911], said["opener"])
        self.assertEqual([30520, 30520, 30597, 13037, 29911, chips.SWAP], said["steps"],
                         "x2, a woven cast, a note, a swap, the advice passed over, nothing after the return")

    def test_a_priority_list_when_no_loop(self) -> None:
        usage = ('<h2><span id="Usage">Usage</span></h2><h3>Made</h3><p><big>Opener</big></p><ol><li>'
                 + chip(13082) + '</li></ol><p><big>Rotation concept</big></p><ol><li>' + chip(30775) + '</li><li>'
                 + chip(29911) + '</li></ol><h2>Next</h2>')
        said = metabattle.rotation(mb_page(usage))
        self.assertEqual(("priority", [13082], [30775, 29911]), (said["kind"], said["opener"], said["steps"]))

    def test_nothing_to_read_says_why(self) -> None:
        said = metabattle.rotation(mb_page('<h2><span id="Usage">Usage</span></h2><ul><li>prose</li></ul><h2>x</h2>'))
        self.assertEqual("", said["kind"])
        self.assertIn("no opener with a loop", said["why"])


class GuildJenRead(unittest.TestCase):
    def test_the_list_by_its_addresses(self) -> None:
        rows = guildjen.build_list(gj_list(GJ_URLS + [GJ_URLS[0]]), "wvw")
        self.assertEqual(11, len(rows))
        self.assertEqual(("made-1-build", "wvw", "DPS", "daredevil", False),
                         (rows[0]["slug"], rows[0]["mode"], rows[0]["role"], rows[0]["specialisation_words"],
                          rows[0]["low_intensity"]))

    def test_the_pages_words_and_its_own_bars(self) -> None:
        said = guildjen.page(gj_page())
        self.assertEqual(("Updated: Jan 2, 2026", "thief", "DPS", "[&DQUcMhMuBzcAAAAA]", SPECS),
                         (said["updated"], said["profession"], said["role"], said["chat_code"], said["specializations"]))
        bars = guildjen.Bars(said["bars"], ref(), "thief")
        self.assertEqual({"heal": 13021, "utilities": [13037, 13093, 13028], "elite": 13082}, bars.bar)
        self.assertEqual(([("Staff",)], F_BAR), (bars.sets(), bars.professional))

    def test_the_prose_by_name_and_by_slot(self) -> None:
        said = guildjen.rotation(guildjen.page(gj_page()), ref())
        self.assertEqual(("loop", "Made Staff Combo"), (said["kind"], said["title"]), "crowd control left out")
        self.assertEqual([30775, 13014, 13037, 29911, 30520, 30597, guildjen.SWAP, 13028, 30614], said["steps"],
                         "Staff 4, F1, a name in quotes, a bare 2, 35, Dodge passed over, Swap, a + join")

    def test_a_list_whose_pieces_name_no_skill_is_no_rotation(self) -> None:
        prose = '<p><strong>Made Combo:</strong></p><ul><li>Made Blade &gt; Staff 2</li></ul>'
        said = guildjen.rotation(guildjen.page(gj_page(prose)), ref())
        self.assertEqual("", said["kind"])
        self.assertIn('"Made Blade" in "Made Combo" names no skill', said["why"])

    def test_a_priority_title(self) -> None:
        prose = '<p><strong>Basic Made Priority:</strong></p><ul><li>F1</li><li>Staff 2</li><li>Spider Venom</li></ul>'
        said = guildjen.rotation(guildjen.page(gj_page(prose)), ref())
        self.assertEqual(("priority", [13014, 29911, 13037]), (said["kind"], said["steps"]))


class AccessiBuildsRead(unittest.TestCase):
    def test_a_snow_crows_pages_words(self) -> None:
        self.assertEqual("[&DQUcMhMuBzcAAAAA]", accessibuilds.chat_code(accessi_page()), "its template button's code")
        said = accessibuilds.page_words(accessi_page())
        self.assertEqual(("Updated Jan 02, 2026", "AccessiBuilds - January 2026 Balance",
                          "Updated Jan 02, 2026, AccessiBuilds - January 2026 Balance"),
                         (said["updated"], said["balance"], said["words"]))

    def test_the_list_and_whether_it_has_more(self) -> None:
        rows = accessibuilds.build_list(accessi_list())
        self.assertEqual(5, len(rows))
        self.assertEqual(("thief", "made-one", "Daredevil", "Made made-one", "Staff", "Jan 02, 2026"),
                         (rows[0]["profession"], rows[0]["slug"], rows[0]["specialisation"], rows[0]["name"],
                          rows[0]["weapons"], rows[0]["date"]))
        self.assertEqual(("made-token", False), accessibuilds.list_component(accessi_list())[::2])
        self.assertTrue(accessibuilds.list_component(accessi_list(more=True))[2])

    def test_the_load_more_call_and_its_answer(self) -> None:
        body = json.loads(accessibuilds.load_more_call("t", '{"s": 1}'))
        self.assertEqual({"_token": "t", "components": [{"snapshot": '{"s": 1}', "updates": {},
                                                         "calls": [{"path": "", "method": "loadMore", "params": []}]}]},
                         body)
        answer = json.dumps({"components": [{"snapshot": json.dumps({"data": {"hasMorePages": 0}}),
                                             "effects": {"html": accessi_list()}}]}).encode()
        html_, _, more = accessibuilds.load_more_answer(answer)
        self.assertEqual((5, False), (len(accessibuilds.build_list(html_)), more))

    def test_its_rotation_a_priority_with_its_opener(self) -> None:
        said = accessibuilds.rotation(accessi_page())
        self.assertEqual(("priority", [13028, 13050], [13037, 13028, 77255]),
                         (said["kind"], said["opener"], said["steps"]),
                         "key concepts and the auto cast list left out, each skill once in the order named")
        page = shapes.build_page(accessi_page(), benchmark=False)
        self.assertIsNone(page["log"])
        self.assertEqual("Updated Jan 02, 2026, AccessiBuilds - January 2026 Balance", page["words"]["words"])


class TheSitesAsSources(unittest.TestCase):
    """Each site through the refresh job's own pipeline, read once at a game update, kept, refused as a collapse."""

    def setUp(self) -> None:
        self.root = temp_root()
        self.settings = make_settings(self.root)
        reference = Path(self.settings.reference.directory)
        for part in ("api-skills", "api-professions", "api-specializations", "api-items", "api-itemstats"):
            (reference / part).mkdir(parents=True, exist_ok=True)
            for f in (REFERENCE / part).iterdir():
                (reference / part / f.name).write_bytes(f.read_bytes())
        self.reference = reference
        self.sites = Answers({
            aw2.TAGS_URL: aw2_tags(), aw2.CATEGORIES_URL: aw2_categories(), aw2.FEED_URL: aw2_feed(missing="made-4"),
            "https://aw2.help/builds/made-4/": f"<article><h1>x</h1>{aw2_body()}</article>",
            **{url: mb_list(MB_TITLES) if mode == "raid" else mb_list([f"Daredevil_-_Other_{n}_{url.rsplit('/', 1)[1]}"
                                                                     for n in range(10)])
               for mode, url in metabattle.LISTS},
            **{f"https://metabattle.com/wiki/Build:{t}": mb_page() for t in MB_TITLES},
            **{url: gj_list(GJ_URLS if mode == "raid" else [u.replace("made", f"made-{mode[0]}") for u in GJ_URLS])
               for mode, url in guildjen.LISTS},
            **{u: gj_page() for u in GJ_URLS}})

    def store(self, build: int, cls: type, only=None) -> tuple[ReferenceStore, object]:  # noqa: ANN001
        http = HttpClient(transport=self.sites, throttle_seconds=0.0, max_attempts=1)
        source = cls(puller=Puller(self.reference / "rotations" / "requests.log", http=http, sleep=lambda s: None,
                                   hosts=cls.hosts), only=only)
        store = ReferenceStore(self.settings, [source])
        store.note_game_build(build)
        return store, source

    def logged(self) -> list[str]:
        path = self.reference / "rotations" / "requests.log"
        return path.read_text(encoding="utf-8").splitlines()[1:] if path.is_file() else []

    def test_aw2_three_requests_every_build_and_a_page_the_feed_lacks(self) -> None:
        store, _ = self.store(207970, Aw2RotationsSource)
        outcome = store.refresh("aw2-rotations")
        self.assertEqual("adopted", outcome.action, outcome.message)
        self.assertEqual([aw2.TAGS_URL, aw2.CATEGORIES_URL, aw2.FEED_URL, "https://aw2.help/builds/made-4/"],
                         self.sites.asked)
        copy = site_index(self.reference, Aw2RotationsSource)
        one = copy["builds"]["aw2-made-1"]
        self.assertEqual(("aw2.help", "open world", "thief", "Daredevil", "2026-01-02, Balance: 2026-01", True, 20,
                          "priority", "thief/aw2-made-1.json"),
                         (one["site"], one["mode"], one["profession"], one["specialisation"], one["updated"],
                          one["low_intensity"], one["apm"], one["kind"], one["file"]))
        three = copy["builds"]["aw2-made-3"]
        self.assertEqual((None, "raid"), (three["file"], three["mode"]))
        self.assertTrue(three["says"].startswith("no rotation Compass can read: "), three["says"])
        made = json.loads((self.reference / "rotations" / one["file"]).read_text(encoding="utf-8"))
        self.assertEqual(("priority", [13082], [30775, 29911, 30520, 13037]),
                         (made["kind"], [s["skill_id"] for s in made["precast"]], [s["skill_id"] for s in made["loop"]]))
        self.assertEqual(("weapon4", "elite"), (made["loop"][0]["slot"], made["precast"][0]["slot"]),
                         "each step tied to the page's bar and weapons")
        self.assertEqual({"builds": 21, "read": 20, "cannot be read": 1}, copy["counts"])
        self.assertEqual(4, len(self.logged()))
        # The hourly pass at the same game build: nothing due, no request.
        store, _ = self.store(207970, Aw2RotationsSource)
        self.assertEqual((False, "nothing new: 21 builds read at game build 207970"), store.is_due("aw2-rotations"))
        self.assertEqual("not_due", store.refresh("aw2-rotations").action)
        self.assertEqual(4, len(self.sites.asked))

    def test_metabattle_every_list_every_page_once_and_again_at_a_new_build(self) -> None:
        store, _ = self.store(207970, MetaBattleRotationsSource)
        self.assertEqual("adopted", store.refresh("metabattle-rotations").action)
        self.assertEqual(4 + 11 + 30, len(self.sites.asked), "four lists, every page listed (30 answer not found)")
        copy = site_index(self.reference, MetaBattleRotationsSource)
        one = copy["builds"]["metabattle-daredevil-made-1"]
        self.assertEqual(("MetaBattle", "raid", "loop", "last updated on January 02, 2026 and is up to date for the "
                          "January 01, 2026 patch", "Made 1"),
                         (one["site"], one["mode"], one["kind"], one["updated"], one["role"]))
        gone = copy["builds"]["metabattle-daredevil-other-0-wvw"]
        self.assertEqual(("wvw", "thief", "Daredevil", None), (gone["mode"], gone["profession"], gone["specialisation"],
                                                               gone["file"]))
        self.assertIn("its page is not on the site any more (404)", gone["says"])
        store, _ = self.store(207971, MetaBattleRotationsSource)
        self.assertEqual("game build changed 207970 -> 207971", store.is_due("metabattle-rotations")[1])
        self.assertEqual("adopted", store.refresh("metabattle-rotations").action, "the copy of the new game build")
        self.assertEqual(2 * (4 + 11 + 30), len(self.sites.asked), "every list and page asked once again")

    def test_newer_code_makes_the_files_again_from_the_pages_kept_with_no_request(self) -> None:
        store, _ = self.store(207970, GuildJenRotationsSource, only={"made-1-build"})
        store.refresh("guildjen-rotations")
        asked = len(self.sites.asked)
        self.assertEqual(3 + 1, asked, "three lists and the one page asked for")
        self.assertTrue((self.reference / "rotations" / "rotation-sources" / "guildjen" / "pages" /
                         "made-1-build.html.gz").is_file())
        from unittest import mock

        with mock.patch.object(sites, "SITE_MADE_BY", sites.SITE_MADE_BY + 1), \
                mock.patch.object(GuildJenRotationsSource, "builder_version", sites.SITE_MADE_BY + 1):
            store, _ = self.store(207970, GuildJenRotationsSource, only={"made-1-build"})
            self.assertTrue(store.is_due("guildjen-rotations")[1].startswith("made by older code"))
            self.assertEqual("adopted", store.refresh("guildjen-rotations").action)
        self.assertEqual(asked, len(self.sites.asked), "no request")
        copy = site_index(self.reference, GuildJenRotationsSource)
        one = copy["builds"]["guildjen-made-1-build"]
        self.assertEqual(("GuildJen", "Updated: Jan 2, 2026", False, "loop", "prose"),
                         (one["site"], one["updated"], one["low_intensity"], one["kind"], one["rotation_form"]))
        self.assertTrue(copy["builds"]["guildjen-made-2-build"]["not_read_in_this_pass"])

    def test_a_read_under_half_the_builds_of_the_copy_in_use_is_refused(self) -> None:
        store, _ = self.store(207970, Aw2RotationsSource)
        store.refresh("aw2-rotations")
        before = (self.reference / "rotations" / "aw2.json").read_bytes()
        rows = "".join(aw2_row(s, "daredevil", "2026-01-02", "", "2026-01") for s in AW2_SLUGS[:20])
        self.sites.answers[aw2.TAGS_URL] = f'<h2 id="daredevil">#d</h2>{rows}'.encode()
        self.sites.answers[aw2.FEED_URL] = aw2_feed().replace(
            html.escape('<h2 id="rotation">Rotation</h2>'), html.escape('<h2 id="other">Other</h2>')).encode()
        store, _ = self.store(207971, Aw2RotationsSource)
        outcome = store.refresh("aw2-rotations")
        self.assertEqual("rejected", outcome.action)
        self.assertIn("record count collapsed: read 20 -> 0 (under half of the copy in use)", outcome.message)
        self.assertEqual(before, (self.reference / "rotations" / "aw2.json").read_bytes(), "the copy in use kept")
        store, _ = self.store(207971, Aw2RotationsSource)
        self.assertFalse(store.is_due("aw2-rotations")[0], "tried again at the next game update")

    def test_three_pages_in_a_row_not_answering_and_the_pass_gives_up(self) -> None:
        self.sites.failing = {f"https://metabattle.com/wiki/Build:{t}" for t in MB_TITLES[:3]}
        store, _ = self.store(207970, MetaBattleRotationsSource)
        outcome = store.refresh("metabattle-rotations")
        self.assertEqual("failed", outcome.action)
        self.assertIn("3 pages in a row could not be downloaded", outcome.message)
        self.assertFalse((self.reference / "rotations" / "metabattle.json").is_file())

    def test_only_its_own_hosts(self) -> None:
        puller = Puller(self.root / "r.log", http=HttpClient(transport=self.sites, throttle_seconds=0.0),
                        sleep=lambda s: None, hosts=aw2.HOSTS)
        with self.assertRaisesRegex(Exception, "not one of the rotation puller's hosts"):
            puller.get("https://metabattle.com/wiki/Raid_Builds")


class TheContractsAndTheSourceSet(unittest.TestCase):
    def test_each_site_has_its_contract_and_its_name(self) -> None:
        from gw2api.settings import KNOWN_REFERENCE_SOURCES, WEB_REFERENCE_SOURCES

        from compass.contracts import load_contracts

        contracts = load_contracts()
        for name, builds in (("aw2-rotations", 36), ("metabattle-rotations", 166), ("guildjen-rotations", 138)):
            self.assertEqual(builds, contracts[name].requirement("builds").minimum)
            self.assertIn(name, KNOWN_REFERENCE_SOURCES)
            self.assertIn(name, WEB_REFERENCE_SOURCES)
        self.assertEqual(10, contracts["snowcrows-rotations"].requirement("accessibuilds").minimum)


if __name__ == "__main__":
    unittest.main()
