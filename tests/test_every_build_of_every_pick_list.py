"""Block 43, section 3 (his 241 and 256): every build of every pick list is read at a game update, and a page Compass
cannot read says so - on the pick list's row, in the status command and the health page's counts.

The facts of 2 October: the pick lists offered 154 builds and the pass read 30, so a pick of any other said "not read
yet" for ever - and a pick on CHINO-DESKTOP never reaches the pass on DEDICATED-PC.  Now the pass reads every build of
every list (one request a second, the three hosts, each written in requests.log); a page none of the readers reads is
refused with its reason ("Compass cannot read this build's page: ..."), never silently; a revenant's page held up only
by the game's legends list is read again as soon as the list is on disk.  On the made samples (never the network).
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from types import SimpleNamespace

from gw2api.transport import Headers, HTTPResponse

from compass.everywhere import CANNOT_READ_THE_LOG, CANNOT_READ_THE_PAGE
from compass.http import HttpClient
from compass.pipeline import ReferenceStore
from compass.rotations import builds_path, status
from compass.rotations.feed import RotationPart
from compass.rotations.source import LOG_JSON_PREFIX, Puller, SnowCrowsRotationsSource

from tests.compass_support import make_settings, temp_root
from tests.test_rotations import PAGE, PAGE_URL, REFERENCE, FakeSites, antiquary_record, deadeye_record
from tests.test_the_page_layouts import LEGENDS, REVENANT, a_page

#: The made deadeye build whose made page no reader reads, and the one whose made page is a revenant's two legends.
REFUSED = "made-p-deadeye-axe"
LEGENDARY = "made-c-deadeye-spear"
NONE_READS = a_page('<h3 id="opener">Opener</h3><ul><li><span data-armory-embed="skills" data-armory-ids="13028"></span>'
                    '</li></ul><h3>Made heading</h3><p>Made words, nothing a reader reads.</p>').encode("utf-8")
TWO_LEGENDS = a_page(REVENANT, legends=LEGENDS).encode("utf-8")
WHY = ("the build page's rotation has no loop Compass can read: no skills joined by arrows, no named loops, no loop "
       "part or loop table, no priority table or list")


class EveryPage(FakeSites):
    """The three hosts: every build page of the made list answered - the made page, a page no reader reads, a
    revenant's page - and the made log for every build."""

    def request(self, method: str, url: str, *, headers=None, timeout=None, body=None) -> HTTPResponse:  # noqa: ANN001
        if url.startswith("https://snowcrows.com/builds/") and url != PAGE_URL:
            self.asked.append(url)
            slug = url.rstrip("/").rsplit("/", 1)[1]
            said = NONE_READS if slug == REFUSED else TWO_LEGENDS if slug == LEGENDARY else PAGE
            return HTTPResponse(200, url, Headers({"Content-Length": str(len(said))}), said)
        return super().request(method, url, headers=headers, timeout=timeout, body=body)


class EveryBuildOfEveryPickList(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.settings = make_settings(self.root)
        self.reference = Path(self.settings.reference.directory)
        for part in ("api-skills", "api-professions", "api-specializations", "api-items", "api-itemstats"):
            target = self.reference / part
            target.mkdir(parents=True, exist_ok=True)
            for f in (REFERENCE / part).iterdir():
                (target / f.name).write_bytes(f.read_bytes())
        self.sites = EveryPage()

    def store(self, build: int) -> ReferenceStore:
        http = HttpClient(transport=self.sites, throttle_seconds=0.0, max_attempts=1)
        puller = Puller(self.reference / "rotations" / "requests.log", http=http, sleep=lambda s: None)
        source = SnowCrowsRotationsSource(puller=puller, addon_dir=self.root / "no-add-on",
                                          characters_of=lambda: ([antiquary_record(), deadeye_record()],
                                                                 "2026-10-02T18:00:00+00:00", "x.jsonl.gz"))
        store = ReferenceStore(self.settings, [source])
        store.note_game_build(build)
        return store

    def builds(self) -> dict:
        return json.loads(builds_path(self.reference).read_text(encoding="utf-8"))

    def requests(self) -> list[list[str]]:
        lines = (self.reference / "rotations" / "requests.log").read_text(encoding="utf-8").splitlines()[1:]
        return [line.split("\t") for line in lines]

    def a_legends_list(self) -> None:
        folder = self.reference / "api-legends"
        folder.mkdir(parents=True, exist_ok=True)
        rows = [{"_compass": {"endpoint": "legends"}},
                {"id": "Legend8", "swap": 76610, "heal": 77043, "elite": 76968, "utilities": [77243, 77291, 76805]},
                {"id": "Legend2", "swap": 28134, "heal": 26937, "elite": 28406, "utilities": [29209, 28231, 27107]}]
        (folder / "legends.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")

    def test_one_pass_reads_every_build_of_every_list_and_counts_them(self) -> None:
        self.a_legends_list()
        self.assertEqual("adopted", self.store(208039).refresh("snowcrows-rotations").action)
        said = self.builds()
        # Every thief build since block 49 (section 3): the made core thief's build too.
        self.assertEqual({"builds": 8, "read": 7, "cannot be read": 1, "not read yet": 0}, said["counts"])
        self.assertIsNone(said["limited_to"])
        every = {c["slug"] for entry in said["characters"] for c in entry["choices"]}
        self.assertEqual(every, set(said["builds"]), "every build of every list asked for")
        # The requests of a full pass: the list; a page a build; a log each build read (the refused page asks none);
        # the profession's manifest once; the two preset files of the one build the made manifest ties.
        asked = self.requests()
        # ...and Snow Crows' AccessiBuilds list once (block 49, section 1(a)): one request more.
        self.assertEqual(1 + 8 + 7 + 1 + 2 + 1, len(asked))
        self.assertEqual(1 + 8 + 7 + 1 + 2 + 1, said["this_pass"]["requests"])
        self.assertEqual({"snowcrows.com", "dps.report", "raw.githubusercontent.com"}, {line[1] for line in asked})

    def test_a_page_none_reads_says_so_on_its_row_in_its_own_words(self) -> None:
        self.a_legends_list()
        self.store(208039).refresh("snowcrows-rotations")
        said = self.builds()
        self.assertEqual(WHY, said["builds"][REFUSED]["cannot_read"])
        row = next(c for entry in said["characters"] for c in entry["choices"] if c["slug"] == REFUSED)
        self.assertEqual((False, WHY), (row["ready"], row["cannot_read"]))
        feed = SimpleNamespace(state=SimpleNamespace(settings=self.settings, graph=None), icons=SimpleNamespace(fetch=None),
                               log=None)
        part = RotationPart(feed)
        answer = part.answer("El Chavo")
        choice = next(c for c in answer["choices"] if c["slug"] == REFUSED)
        self.assertEqual(CANNOT_READ_THE_PAGE.format(reason=WHY), choice["says"])
        self.assertEqual("Compass cannot read this build's page: " + WHY, choice["says"])
        # The others read - the revenant's loop, timed by a thief's made log, says so on its row (block 44, 1(h)).
        # (Every entry carries "says" since block 49's feed shape - "" when there is nothing to say.)
        self.assertFalse([c for c in answer["choices"] if c["slug"] not in (REFUSED, LEGENDARY) and c.get("says")],
                         "the others read")
        self.assertEqual("its loop is not timed by its log",
                         next(c for c in answer["choices"] if c["slug"] == LEGENDARY)["says"])
        # Picked, the strip says it in place of "not read yet".
        builds = self.builds()
        for entry in builds["characters"]:
            if entry["character"] == "El Chavo":
                entry["pick"] = REFUSED
        builds_path(self.reference).write_text(json.dumps(builds), encoding="utf-8")
        part.files = type(part.files)()
        self.assertEqual("Compass cannot read this build's page: " + WHY, part.answer("El Chavo")["reason"])
        lines = list(status.lines(self.reference))
        # By site since block 49 (section 5): the other three not read in this made pass.
        self.assertEqual("rotations: Snow Crows 8 builds (7 read), aw2.help not read yet, GuildJen not read yet, "
                         "MetaBattle not read yet", lines[0])
        self.assertTrue(any(line.endswith(": Compass cannot read this build's page: " + WHY) for line in lines), lines)

    def test_a_revenants_page_waits_for_the_legends_list_and_is_read_when_it_comes(self) -> None:
        store = self.store(208039)
        store.refresh("snowcrows-rotations")
        said = self.builds()
        held = said["builds"][LEGENDARY]
        self.assertEqual(("api-legends", "the game's legends list is not read on this PC yet (the refresh job reads "
                                         "api-legends)"), (held["waits_for"], held["cannot_read"]))
        self.assertFalse(store.is_due("snowcrows-rotations")[0], "nothing new while the list is not there")
        pages_asked = [u for u in self.sites.asked if u.endswith("/" + LEGENDARY)]
        self.assertEqual(1, len(pages_asked))
        self.a_legends_list()
        store = self.store(208039)
        due, why = store.is_due("snowcrows-rotations")
        self.assertTrue(due, why)
        self.assertEqual("adopted", store.refresh("snowcrows-rotations").action)
        said = self.builds()
        self.assertTrue(said["builds"][LEGENDARY]["file"])
        self.assertEqual(1, len([u for u in self.sites.asked if u.endswith("/" + LEGENDARY)]),
                         "the kept page read again, never asked for again")
        made = json.loads((self.reference / "rotations" / said["builds"][LEGENDARY]["file"]).read_text(encoding="utf-8"))
        self.assertEqual(["Legend8", "Legend2"], [one["legend"] for one in made["gear"]["bar"]["legends"]])


class Silent(EveryPage):
    """The site gone quiet for some pages (no answer at all), or answering that one is gone (404)."""

    def __init__(self, quiet: set[str], gone: set[str] = frozenset()) -> None:  # noqa: B006
        super().__init__()
        self.quiet, self.gone = set(quiet), set(gone)

    def request(self, method: str, url: str, *, headers=None, timeout=None, body=None) -> HTTPResponse:  # noqa: ANN001
        slug = url.rstrip("/").rsplit("/", 1)[1]
        if slug in self.quiet:
            from gw2api.errors import TransportError

            self.asked.append(url)
            raise TransportError("no answer from the made site", url=url)
        if slug in self.gone:
            self.asked.append(url)
            return HTTPResponse(404, url, Headers(), b"")
        return super().request(method, url, headers=headers, timeout=timeout, body=body)


class OneBuildNotDownloadedTests(EveryBuildOfEveryPickList):
    """With every build read in one pass (about 308 requests), one build that does not download is that build's
    "not read yet", asked again at the next pass - and three in a row is a site not answering: the pass gives up."""

    def test_a_build_not_downloaded_waits_for_the_next_pass_and_a_gone_page_says_so(self) -> None:
        self.a_legends_list()
        self.sites = Silent({"made-pq-deadeye-dd"}, gone={"made-p-deadeye-rifle"})
        self.assertEqual("adopted", self.store(208039).refresh("snowcrows-rotations").action)
        said = self.builds()
        self.assertTrue(said["builds"]["made-pq-deadeye-dd"]["said"].startswith("not read yet: could not download"))
        self.assertEqual(1, len(said["this_pass"]["not_downloaded"]))
        self.assertEqual("its page is not on the site any more (404)", said["builds"]["made-p-deadeye-rifle"]["cannot_read"])
        self.assertEqual({"builds": 8, "read": 5, "cannot be read": 2, "not read yet": 1}, said["counts"])
        self.sites = EveryPage()
        store = self.store(208039)
        due, why = store.is_due("snowcrows-rotations")
        self.assertTrue(due, why)
        self.assertIn("made-pq-deadeye-dd", why)
        self.assertNotIn("made-p-deadeye-rifle", why, "a gone page waits for the next game build")
        store.refresh("snowcrows-rotations")
        self.assertEqual({"builds": 8, "read": 6, "cannot be read": 2, "not read yet": 0}, self.builds()["counts"])

    def test_three_builds_in_a_row_not_answering_and_the_pass_gives_up(self) -> None:
        self.a_legends_list()
        self.sites = Silent({"made-p-deadeye-rifle", "made-p-antiquary-sp", "made-spear", "made-p-deadeye-axe",
                             "made-c-deadeye-spear", "made-pq-deadeye-dd", "made-pq-antiquary-dd"})
        outcome = self.store(208039).refresh("snowcrows-rotations")
        self.assertEqual("failed", outcome.action)
        self.assertIn("3 builds in a row could not be downloaded: gave up after three in a row; tried again at the "
                      "next game update", outcome.message)
        pages = [u for u in self.sites.asked if "/builds/" in u and not u.endswith("/builds/accessibuilds")]
        self.assertEqual(3, len(pages), "the fourth build is never asked")
        self.assertFalse(builds_path(self.reference).is_file(), "nothing adopted out of a pass that gave up")


class LogGone(EveryPage):
    """dps.report answering "not found" for one build's benchmark log - its page is there - and the site answering that
    another build's page is gone (block 46, (e))."""

    def __init__(self, log_of: str, page_gone: str) -> None:
        super().__init__()
        self.log_of, self.page_gone, self.last_page = log_of, page_gone, ""

    def request(self, method: str, url: str, *, headers=None, timeout=None, body=None) -> HTTPResponse:  # noqa: ANN001
        if url.startswith("https://snowcrows.com/builds/") and url != PAGE_URL:
            self.last_page = url.rstrip("/").rsplit("/", 1)[1]
            if self.last_page == self.page_gone:
                self.asked.append(url)
                return HTTPResponse(404, url, Headers(), b"")
        elif url.startswith(LOG_JSON_PREFIX) and self.last_page == self.log_of:
            self.asked.append(url)
            return HTTPResponse(404, url, Headers(), b"")
        return super().request(method, url, headers=headers, timeout=timeout, body=body)


class ALogTheSiteDoesNotHoldTests(EveryBuildOfEveryPickList):
    """Block 46, (e) (the block-45 check's Finding 17): a 404 from dps.report for a build's benchmark log wrote "its page
    is not on the site any more (404)" - the words made for a build's page.  For a log the row reads "its log is not on
    dps.report (404)"; the page's words stay for a page.  Block 47, (b) (the block-46 report's Finding 7): and the row
    opens "Compass cannot read this build's log" for a log - block 43's opening said "page" before the log's reason."""

    def test_the_logs_words_and_the_pages_words(self) -> None:
        self.a_legends_list()
        self.sites = LogGone("made-p-deadeye-rifle", "made-pq-deadeye-dd")
        self.assertEqual("adopted", self.store(208039).refresh("snowcrows-rotations").action)
        said = self.builds()
        self.assertEqual("its log is not on dps.report (404)", said["builds"]["made-p-deadeye-rifle"]["cannot_read"])
        self.assertEqual("its page is not on the site any more (404)",
                         said["builds"]["made-pq-deadeye-dd"]["cannot_read"])
        self.assertTrue(any(u.startswith(LOG_JSON_PREFIX) for u in self.sites.asked), "the log was asked, and gone")
        self.assertEqual({"builds": 8, "read": 5, "cannot be read": 3, "not read yet": 0}, said["counts"])
        self.assertEqual("log", said["builds"]["made-p-deadeye-rifle"]["cannot_read_the"])
        self.assertNotIn("cannot_read_the", said["builds"]["made-pq-deadeye-dd"])
        lines = list(status.lines(self.reference))
        self.assertTrue(any(line.endswith(": Compass cannot read this build's log: its log is not on dps.report (404)")
                            for line in lines), lines)
        self.assertTrue(any(line.endswith(": " + CANNOT_READ_THE_PAGE.format(
            reason="its page is not on the site any more (404)")) for line in lines), lines)
        self.assertFalse(any("this build's page: its log" in line for line in lines), lines)
        feed = SimpleNamespace(state=SimpleNamespace(settings=self.settings, graph=None), icons=SimpleNamespace(fetch=None),
                               log=None)
        part = RotationPart(feed)
        says = {c["slug"]: c.get("says") for entry in said["characters"]
                for c in part.answer(entry["character"])["choices"]}
        self.assertEqual(CANNOT_READ_THE_LOG.format(reason="its log is not on dps.report (404)"),
                         says["made-p-deadeye-rifle"])
        self.assertEqual("Compass cannot read this build's page: its page is not on the site any more (404)",
                         says["made-pq-deadeye-dd"])


class TheHealthPagesCountsTests(unittest.TestCase):
    def test_the_refresh_rows_rotations_line_counts_every_build(self) -> None:
        from compass import health

        settings = make_settings(temp_root())
        reference = Path(settings.reference.directory)
        (reference / "rotations").mkdir(parents=True)
        (reference / "manifest.json").write_text(json.dumps({"sources": {"snowcrows-rotations": {
            "game_build": 208039, "last_verified": "2026-10-02T20:37:49+00:00"}}}), encoding="utf-8")
        builds_path(reference).write_text(json.dumps({"counts": {"builds": 154, "read": 131, "cannot be read": 23,
                                                                 "not read yet": 0}}), encoding="utf-8")
        self.assertEqual("rotations: 154 builds, 131 read, 23 cannot be read; read with the reference data at a game "
                         "update; last read 2 October, build 208039", health._rotations_words(settings))


if __name__ == "__main__":
    unittest.main()
