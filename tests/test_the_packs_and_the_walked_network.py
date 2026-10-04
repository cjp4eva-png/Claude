"""Block 44, section 2 (his 262, 263, 266, 268; the route facts' parts 1, 3 and 4): THE PACKS AND THE WALKED NETWORK.

His Blish HUD marker packs read - every trail with its map, its category path and its kind (foot by default; zipline,
launch pad, portal, jumping puzzle, mount race as the category says; air when it names the griffon or the skyscale),
every mount marker with its place - and one walked network a map: 2 m nodes from every ground trail, joined with his
own on-foot rows and the map's waypoints; his saved trails pieces of their own, never joined; the packs carried whole
from the PC he plays on to the NAS, kept by the keeper, read by the source on DEDICATED-PC; the network in the mirror.
On made packs and made rows (never his).
"""

from __future__ import annotations

import dataclasses
import io
import json
import math
import os
import shutil
import struct
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from compass.routes import packs as packs_module
from compass.routes.network import (HIS_WAYPOINT_M, PACK, SAVED, TRACK, WAYPOINT, Builder, build_map, decode, encode,
                                    walking_lines)
from compass.routes.packs import (AIR, FOOT, JUMPING, LAUNCH, MOUNT_RACE, NOT_A_ROUTE, PORTAL, ZIPLINE, classify,
                                  icon_mount, read_pack, trl_sections)

from tests.compass_support import make_settings, temp_root


def trl(map_id: int, *sections: list[tuple[float, float, float]]) -> bytes:
    """A .trl file: version 0, the map, the points (x, height, z), a section ended by three zeros."""
    out = struct.pack("<ii", 0, map_id)
    for k, section in enumerate(sections):
        if k:
            out += struct.pack("<3f", 0.0, 0.0, 0.0)
        for point in section:
            out += struct.pack("<3f", *point)
    return out


def a_pack(path: Path, *, map_id: int = 1550, mtime: float | None = None) -> Path:
    """A made pack: Lady Elyssa's layout - a categories file and a map file - with one trail of each kind and three
    mount markers (a dismount among them)."""
    categories = (
        '<OverlayData><MarkerCategory name="legs" DisplayName="Made Guides">'
        '<MarkerCategory name="walk" DisplayName="Barefoot" texture="Data/Footprints.png"/>'
        '<MarkerCategory name="said" DisplayName="Made Map Completion"/>'
        '<MarkerCategory name="trav" DisplayName="Map Traversal">'
        '<MarkerCategory name="zip" DisplayName="Ziplines"><MarkerCategory name="bi" DisplayName="Bidirectional"/>'
        '</MarkerCategory>'
        '<MarkerCategory name="pad" DisplayName="Launch Pads"/>'
        '<MarkerCategory name="sand" DisplayName="Sand Portals"/></MarkerCategory>'
        '<MarkerCategory name="grif" DisplayName="Routes - Griffon Edition"/>'
        '<MarkerCategory name="race" DisplayName="Beetle Races"/>'
        '<MarkerCategory name="jp" DisplayName="Jumping Puzzles"/>'
        '<MarkerCategory name="hz" DisplayName="Heart Zones"/>'
        '<MarkerCategory name="mounts" DisplayName="Mounts">'
        '<MarkerCategory name="raptor" DisplayName="Raptor" iconFile="Data/Images/Mounts/Mount_Raptor.png"/>'
        '<MarkerCategory name="sky" DisplayName="Skyscale" iconFile="Data/Images/Mounts/Mount_Skyscale.png"/>'
        '<MarkerCategory name="off" DisplayName="Dismount" iconFile="Data/Images/Mounts/Dismount.png"/>'
        '</MarkerCategory></MarkerCategory></OverlayData>')
    trails = [("legs.walk", "t/walk.trl"), ("legs.said", "t/said.trl"), ("legs.trav.zip.bi", "t/zip.trl"),
              ("legs.trav.pad", "t/pad.trl"), ("legs.trav.sand", "t/sand.trl"), ("legs.grif", "t/grif.trl"),
              ("legs.race", "t/race.trl"), ("legs.jp", "t/jp.trl"), ("legs.hz", "t/hz.trl")]
    body = "<OverlayData><POIs>"
    body += (f'<POI type="legs.mounts.raptor" MapID="{map_id}" xpos="10" ypos="5" zpos="0"/>'
             f'<POI type="legs.mounts.sky" MapID="{map_id}" xpos="20" ypos="5" zpos="0"/>'
             f'<POI type="legs.mounts.off" MapID="{map_id}" xpos="30" ypos="5" zpos="0"/>')
    body += "".join(f'<Trail type="{t}" trailData="{f}"/>' for t, f in trails) + "</POIs></OverlayData>"
    line = [(float(x), 5.0, 0.0) for x in range(0, 41)]
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("_markerCategories.xml", categories)
        archive.writestr(f"map{map_id}.xml", body)
        for _, file in trails:
            archive.writestr(file, trl(map_id, line, [(0.0, 5.0, 50.0), (0.0, 5.0, 60.0)]))
    if mtime is not None:
        os.utime(path, (mtime, mtime))
    return path


class TheKindsTests(unittest.TestCase):
    def kind(self, *chain: str, pack: str = "Made.taco", names: str = "a.b", texture: str = "", wall: str = "") -> str:
        return classify(pack, [c.lower() for c in chain], names, texture, wall)[0]

    def test_the_rules_in_order(self) -> None:
        self.assertEqual(NOT_A_ROUTE, self.kind("Guides", "Heart Zones"))
        self.assertEqual(NOT_A_ROUTE, self.kind("Anything", pack="HeartZones.taco"))
        self.assertEqual(NOT_A_ROUTE, self.kind("Anything", wall="1"))
        self.assertEqual(ZIPLINE, self.kind("Map Traversal", "Ziplines"))
        self.assertEqual(LAUNCH, self.kind("Map Traversal", "Launch Pads"))
        self.assertEqual(PORTAL, self.kind("Map Traversal", "Sand Portals"))
        self.assertEqual(AIR, self.kind("Core", "Routes - Griffon Edition"))
        self.assertEqual(AIR, self.kind("Core", "Routes - Skyscale Edition"))
        self.assertEqual(AIR, self.kind("Adventures", "Griffon Expert"))
        self.assertEqual(MOUNT_RACE, self.kind("Races", "Beetle Races"))
        self.assertEqual(MOUNT_RACE, self.kind("Adventures", "Raptor Ride: Made"))
        self.assertEqual(JUMPING, self.kind("Guides", "Jumping Puzzles"))
        self.assertEqual(FOOT, self.kind("Guides", "Barefoot"))

    def test_foot_by_default_and_every_ground_edition_is_ground(self) -> None:
        self.assertEqual(FOOT, self.kind("Guides", "Made Map Completion"))
        # Tekkit's "Barefoot Edition" means "without the griffon" - ground for every ground mount (his 266).
        self.assertEqual(FOOT, self.kind("Core", "Routes - Barefoot Edition"))
        self.assertEqual(FOOT, self.kind("Core", "Routes - Skimmer Edition"))
        self.assertEqual(FOOT, self.kind("Guides", "With Mounts"))

    def test_a_mount_inside_a_collections_name_is_not_a_mount(self) -> None:
        self.assertEqual(FOOT, self.kind("Collections", "Saving Skyscales"))
        self.assertEqual(FOOT, self.kind("Adventure", "Trail To Adventure", "Raptor Ride"))

    def test_a_marker_picture_names_its_mount_and_a_dismount_is_none(self) -> None:
        self.assertEqual("springer", icon_mount("Data/Images/Mounts/Mount_Springer.png"))
        self.assertEqual("roller beetle", icon_mount("Data/Images/Mounts/Mount_Beetle.png"))
        self.assertEqual("raptor", icon_mount("Data/tw_trail_swap_raptor.png"))
        self.assertIsNone(icon_mount("Data/Images/Mounts/Dismount.png"))
        self.assertIsNone(icon_mount("Data/Images/Mounts/Bond of Faith.png"))
        self.assertIsNone(icon_mount("Data/Images/Ranger Pets/Siege Turtle.png"))


class TheTrailFileTests(unittest.TestCase):
    def test_a_point_of_three_zeros_ends_a_section(self) -> None:
        version, map_id, sections = trl_sections(trl(1550, [(1.0, 2.0, 3.0), (4.0, 5.0, 6.0)], [(7.0, 8.0, 9.0)]))
        self.assertEqual((0, 1550), (version, map_id))
        self.assertEqual([[(1.0, 2.0, 3.0), (4.0, 5.0, 6.0)], [(7.0, 8.0, 9.0)]], sections)

    def test_float_two_is_the_height(self) -> None:
        """x, HEIGHT, z - the frame the paths facts settled against his own positions (median 0.11 m)."""
        _, _, sections = trl_sections(trl(1, [(539.7, 218.8, 41.6)]))
        x, y, z = sections[0][0]
        self.assertAlmostEqual(218.8, y, places=3)


class AMadePackTests(unittest.TestCase):
    def test_every_trail_with_its_kind_and_the_mount_markers(self) -> None:
        root = temp_root()
        self.addCleanup(shutil.rmtree, root, True)
        pack, files = read_pack(a_pack(root / "Made.taco"))
        kinds = {t.file: t.kind for t in pack.trails}
        self.assertEqual({"t/walk.trl": FOOT, "t/said.trl": FOOT, "t/zip.trl": ZIPLINE, "t/pad.trl": LAUNCH,
                          "t/sand.trl": PORTAL, "t/grif.trl": AIR, "t/race.trl": MOUNT_RACE, "t/jp.trl": JUMPING,
                          "t/hz.trl": NOT_A_ROUTE}, kinds)
        zipline = next(t for t in pack.trails if t.kind == ZIPLINE)
        self.assertTrue(zipline.bidirectional, "its category says Bidirectional")
        self.assertEqual((1550, "legs.trav.zip.bi", 2, 43), (zipline.map_id, zipline.category, zipline.sections,
                                                              zipline.points))
        self.assertEqual([("raptor", 10.0), ("skyscale", 20.0)], [(m.mount, m.x) for m in pack.markers],
                         "the dismount is not a mount")
        self.assertEqual(9, len(files))
        counts = pack.counts()
        self.assertEqual({"foot": 2, "zipline": 1, "launch pad": 1, "portal": 1, "air": 1, "mount race": 1,
                          "jumping puzzle": 1, "not a route": 1}, counts["kinds"])
        self.assertEqual(2, counts["mount markers"])


class TheNetworkTests(unittest.TestCase):
    def test_two_m_nodes_along_a_line_joined_in_order(self) -> None:
        built = build_map(1, ground=[[(float(x), 0.0, 0.0) for x in range(0, 21)]])
        self.assertEqual(11, len(built.xs), "a node every 2 m along 20 m")
        self.assertEqual(10, len(built.edges))
        self.assertEqual(1, built.counts["pieces"])

    def test_a_bridge_over_a_road_is_two_grounds(self) -> None:
        road = [(float(x), 0.0, 0.0) for x in range(0, 21)]
        bridge = [(10.0, 8.0, float(z)) for z in range(-10, 11)]
        built = build_map(1, ground=[road, bridge])
        self.assertEqual(2, built.counts["pieces"], "8 m apart in height: never joined")

    def test_neighbouring_lines_within_two_metres_of_height_are_one_ground(self) -> None:
        a = [(float(x), 0.0, 0.0) for x in range(0, 21)]
        b = [(float(x), 1.0, 2.5) for x in range(0, 21)]
        built = build_map(1, ground=[a, b])
        self.assertEqual(1, built.counts["pieces"])

    def test_a_step_longer_than_five_metres_is_not_walked(self) -> None:
        built = build_map(1, ground=[[(0.0, 0.0, 0.0), (4.0, 0.0, 0.0), (30.0, 0.0, 0.0), (34.0, 0.0, 0.0)]])
        self.assertEqual(2, built.counts["pieces"])

    def test_a_zipline_is_a_link_one_way_a_portal_both_ways(self) -> None:
        built = build_map(1, ground=[[(float(x), 0.0, 0.0) for x in range(0, 11)],
                                     [(float(x), 0.0, 100.0) for x in range(0, 11)]],
                          links=[("zipline", False, [(10.0, 0.0, 0.0), (10.0, 20.0, 50.0), (10.0, 0.0, 100.0)]),
                                 ("portal", False, [(0.0, 0.0, 0.0), (0.0, 0.0, 100.0)])])
        self.assertEqual(2, len(built.links))
        zipline, portal = built.links
        self.assertEqual((1, False), (zipline[2], zipline[4]))
        self.assertAlmostEqual(math.dist((10, 0, 0), (10, 20, 50)) + math.dist((10, 20, 50), (10, 0, 100)), zipline[3])
        self.assertTrue(portal[4], "a portal is ridden both ways")
        self.assertEqual(1, built.counts["pieces"], "the two lines are one piece through the links")

    def test_his_on_foot_rows_join_the_ground_and_his_flights_do_not(self) -> None:
        rows = [("Babyrasta", float(t), float(t) * 2.0, 0.0, 10.0, 0) for t in range(10)]
        rows += [("Babyrasta", 100.0 + t, 50.0 + t * 15.0, 30.0, 10.0, 8) for t in range(5)]
        built = build_map(1, rows=rows)
        self.assertEqual(1, built.counts["his on-foot lines"])
        self.assertTrue(all(k & TRACK for k in built.kinds))
        self.assertLess(max(built.xs), 20.0, "the skyscale's rows are not ground")

    def test_before_the_mount_was_recorded_a_step_counts_as_walking_only_when_it_says_so(self) -> None:
        walk = [("A", float(t), float(t) * 6.0, 0.0, 0.0, None) for t in range(5)]
        fly = [("B", float(t), float(t) * 20.0, 0.0, 50.0, None) for t in range(5)]
        climb = [("C", float(t), float(t) * 3.0, float(t) * 5.0, 100.0, None) for t in range(5)]
        self.assertEqual(1, len(walking_lines(walk)))
        self.assertEqual(0, len(walking_lines(fly)), "20 m a second is not walking")
        self.assertEqual(0, len(walking_lines(climb)), "5 m a second up is not walking")

    def test_two_pieces_within_50_m_get_a_dashed_hop_and_his_saved_trails_never(self) -> None:
        # Block 45, 1(g) (his 292's 4): Hot Springs and Journeykin Outpost lie on a piece his ground never reaches.
        near = build_map(1, ground=[[(float(x), 0.0, 0.0) for x in range(0, 101)],
                                    [(float(x), 0.0, 30.0) for x in range(0, 101)]])
        self.assertEqual(2, near.counts["pieces"])
        self.assertGreaterEqual(near.counts["hops"], 1)
        self.assertEqual(near.counts["hops"], len(near.hops))
        for a, b, metres in near.hops:
            self.assertNotEqual(near.pieces[a], near.pieces[b], "a hop joins two pieces, never one to itself")
            self.assertAlmostEqual(30.0, metres, delta=0.5, msg="the nearest pair")
        far = build_map(1, ground=[[(float(x), 0.0, 0.0) for x in range(0, 101)],
                                   [(float(x), 0.0, 60.0) for x in range(0, 101)]])
        self.assertEqual(0, far.counts["hops"], "60 m apart: no hop")
        high = build_map(1, ground=[[(float(x), 0.0, 0.0) for x in range(0, 101)],
                                    [(float(x), 45.0, 30.0) for x in range(0, 101)]])
        self.assertEqual(0, high.counts["hops"], "30 m across and 45 m up: 54 m in three dimensions, no hop")
        saved = build_map(1, ground=[[(float(x), 0.0, 0.0) for x in range(0, 101)]],
                          saved=[{"id": "t", "name": "firefly", "points": [[0.0, 20.0, 0.0], [100.0, 20.0, 0.0]]}])
        self.assertEqual(2, saved.counts["pieces"])
        self.assertEqual(0, saved.counts["hops"], "his saved trails never hop (his 268)")

    def test_the_hops_travel_in_the_file_and_a_file_of_block_44_has_none(self) -> None:
        built = build_map(1, ground=[[(float(x), 0.0, 0.0) for x in range(0, 101)],
                                     [(float(x), 0.0, 30.0) for x in range(0, 101)]])
        decoded = decode(encode(built))
        self.assertEqual([(a, b, round(m, 1)) for a, b, m in built.hops], decoded.hops)
        self.assertEqual(len(built.hops), decoded.meta["hops"])
        # A file written before the hops: no "hops" in its meta, nothing after the links - read as before, no hop.
        none = build_map(1, ground=[[(float(x), 0.0, 0.0) for x in range(0, 101)]])
        data = decode_raw = encode(none)
        import zlib

        body = zlib.decompress(data[4:])
        (length,) = struct.unpack_from("<I", body, 0)
        meta = json.loads(body[4:4 + length].decode("utf-8"))
        meta.pop("hops")
        raw = json.dumps(meta, separators=(",", ":")).encode("utf-8")
        older = b"CWN1" + zlib.compress(struct.pack("<I", len(raw)) + raw + body[4 + length:], 9)
        self.assertNotEqual(decode_raw, older)
        self.assertEqual([], decode(older).hops)
        self.assertEqual(len(none.xs), len(decode(older).xs))

    def test_since_the_mount_is_recorded_gliding_and_falling_are_not_walking_either(self) -> None:
        # Block 45, 1(e) (his 288; the check of block 44, T23): the game says mount 0 while he glides or falls - 1,924
        # such steps had joined the walked ground.  The same pace as the older rows: 10 m a second, 2 up or down.
        walk = [("A", float(t), float(t) * 6.0, 0.0, 0.0, 0) for t in range(5)]
        glide = [("B", float(t), float(t) * 18.0, 100.0 - t * 1.5, 50.0, 0) for t in range(5)]
        fall = [("C", float(t), float(t) * 2.0, 100.0 - t * 6.0, 100.0, 0) for t in range(5)]
        self.assertEqual(1, len(walking_lines(walk)))
        self.assertEqual(0, len(walking_lines(glide)), "18 m a second with mount 0: gliding, not walking")
        self.assertEqual(0, len(walking_lines(fall)), "6 m a second down with mount 0: falling, not walking")
        mixed = walk + [("A", 5.0 + t, 24.0 + (t + 1) * 18.0, 0.0, 0.0, 0) for t in range(3)]
        self.assertEqual([25], [len(line) for line in walking_lines(mixed)], "the walk joined, the glide after it not")

    def test_a_waypoint_joins_the_ground_and_is_his_within_thirty_metres(self) -> None:
        rows = [("A", float(t), 10.0 + t, 0.0, 0.0, 0) for t in range(3)]
        built = build_map(1, ground=[[(float(x), 0.0, 0.0) for x in range(0, 41)]], rows=rows,
                          waypoints=[{"id": 7, "name": "Made Waypoint", "link": "[&made]", "x": 1.0, "z": 0.5},
                                     {"id": 8, "name": "Far Waypoint", "link": "[&far]", "x": 400.0, "z": 0.0}])
        near, far = built.waypoints
        self.assertTrue(near["joined"])
        self.assertTrue(near["his"], f"his rows within {HIS_WAYPOINT_M} m")
        self.assertEqual(0.0, near["y"], "its height: the ground's")
        self.assertFalse(far["joined"])
        self.assertFalse(far["his"])
        self.assertTrue(built.kinds[near["node"]] & WAYPOINT)

    def test_his_saved_trail_is_a_piece_of_its_own_never_joined(self) -> None:
        ground = [[(float(x), 0.0, 0.0) for x in range(0, 41)]]
        saved = [{"id": "f1", "name": "firefly", "loop": True, "points": [[0.0, 0.0], [20.0, 0.0], [20.0, 10.0]]}]
        built = build_map(1, ground=ground, saved=saved)
        trail = built.saved[0]
        own = {built.pieces[i] for i in range(trail["first"], trail["last"] + 1)}
        self.assertEqual(1, len(own), "the trail is one piece")
        ground_pieces = {built.pieces[i] for i in range(len(built.xs)) if built.kinds[i] & PACK}
        self.assertFalse(own & ground_pieces, "never joined to the ground it lies on (his 268)")
        self.assertTrue(all(built.kinds[i] & SAVED for i in range(trail["first"], trail["last"] + 1)))

    def test_the_mount_markers_are_kept_once_each(self) -> None:
        built = build_map(1, ground=[[(0.0, 0.0, 0.0), (2.0, 0.0, 0.0)]],
                          markers=[(1.0, 0.0, 0.0, "raptor"), (1.2, 0.1, 0.0, "raptor"), (1.0, 0.0, 0.0, "springer")])
        self.assertEqual([[1.0, 0.0, 0.0, "raptor"], [1.0, 0.0, 0.0, "springer"]], built.markers)

    def test_the_file_reads_back_to_the_decimetre(self) -> None:
        ground = [[(float(x) * 0.85 + 0.37, 3.0 + x * 0.01, -7.21) for x in range(0, 60)]]
        saved = [{"id": "s", "name": "made", "loop": False, "points": [[100.0, 100.0], [110.0, 100.0]]}]
        built = build_map(1550, name="Lowland Shore", ground=ground, saved=saved,
                          links=[("launch pad", False, [(0.0, 0.0, 0.0), (5.0, 9.0, 40.0)])])
        back = decode(encode(built))
        self.assertEqual(len(built.xs), len(back.xs))
        self.assertTrue(all(abs(a - b) <= 0.051 for a, b in zip(built.xs, back.xs)))
        self.assertTrue(all((a != a and b != b) or abs(a - b) <= 0.051 for a, b in zip(built.ys, back.ys)),
                        "a height no one knows stays unknown")
        self.assertEqual(sorted(built.edges), sorted(back.edges))
        self.assertEqual([(built.links[0][0], built.links[0][1], 2, False)], [link[:4] for link in back.links])
        self.assertAlmostEqual(built.links[0][3], back.links[0][4], places=1)
        self.assertEqual("Lowland Shore", back.meta["name"])


class TheSourcesTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.settings = make_settings(self.root)
        self.reference = Path(self.settings.reference.directory)
        self.packs = self.reference / "blish-packs"
        self.packs.mkdir(parents=True)
        a_pack(self.packs / "Made.taco", mtime=time.time() - 3600)

    def store(self):  # noqa: ANN201
        from compass.pipeline import ReferenceStore
        from compass.routes.source import BlishPacksSource, RoutesSource

        return ReferenceStore(self.settings, [RoutesSource(), BlishPacksSource()])

    def test_the_packs_first_then_the_network_and_both_adopted(self) -> None:
        store = self.store()
        self.assertEqual(["blish-packs", "routes"], [name for name, _ in store.what_is_due()],
                         "the network reads the packs: they come first")
        self.assertEqual("adopted", store.refresh("blish-packs").action)
        said = json.loads((self.packs / "packs.json").read_text(encoding="utf-8"))
        self.assertEqual(9, len(said["trails"]))
        self.assertEqual(2, len(said["markers"]))
        outcome = store.refresh("routes")
        self.assertEqual("adopted", outcome.action, outcome.message)
        routes = json.loads((self.reference / "routes" / "routes.json").read_text(encoding="utf-8"))
        self.assertIn("1550", routes["maps"])
        self.assertTrue((self.reference / "routes" / "1550.bin").is_file(), "put in place at adoption")
        built = routes["maps"]["1550"]
        self.assertEqual(2, built["markers"])
        self.assertGreater(built["nodes"], 20)

    def test_due_again_when_a_newer_copy_reaches_the_nas_and_then_not(self) -> None:
        store = self.store()
        store.refresh("blish-packs")
        store.refresh("routes")
        store = self.store()
        self.assertFalse(store.is_due("blish-packs")[0], store.is_due("blish-packs"))
        self.assertFalse(store.is_due("routes")[0], store.is_due("routes"))
        mirror = Path(self.settings.storage.published_directory)
        # Blish's updater rewrote the pack - the same trails inside - and the PC he plays on carried it to the NAS.
        same = a_pack(mirror / "peers" / "CHINO-DESKTOP" / "markers" / "Made.taco", mtime=time.time() - 120)
        due, why = self.store().is_due("blish-packs")
        self.assertTrue(due)
        self.assertIn("a pack's date changed", why)
        store = self.store()
        self.assertEqual("unchanged", store.refresh("blish-packs").action)
        self.assertEqual(int(same.stat().st_mtime), int((self.packs / "Made.taco").stat().st_mtime),
                         "the newest copy copied in whole, with its own date")
        store = self.store()
        self.assertFalse(store.is_due("blish-packs")[0], "the same trails under a new date: looked at once")
        self.assertFalse(store.is_due("routes")[0], "nothing new to build")
        # A real update: a trail more (another map) - read, and the network built again.
        a_pack(mirror / "peers" / "CHINO-DESKTOP" / "markers" / "Made.taco", map_id=1551, mtime=time.time() - 60)
        store = self.store()
        self.assertEqual("adopted", store.refresh("blish-packs").action)
        self.assertEqual((True, "the packs were read again"), self.store().is_due("routes"))

    def test_a_pack_gone_from_his_blish_folders_leaves_the_copy_and_the_network(self) -> None:
        # Block 45, 1(k) (his 292's 11): the copy here follows the lists the PCs he plays on write beside their packs.
        # Three packs, one deleted: fewer than half (block 47, (c): half or more at once waits a day).
        a_pack(self.packs / "Gone.taco", map_id=1551, mtime=time.time() - 3600)
        a_pack(self.packs / "Kept.taco", map_id=1552, mtime=time.time() - 3600)
        store = self.store()
        store.refresh("blish-packs")
        store.refresh("routes")
        routes = self.reference / "routes"
        self.assertTrue((routes / "1551.bin").is_file())
        self.assertFalse(self.store().is_due("blish-packs")[0], "no PC has listed its packs yet: nothing leaves")
        folder = Path(self.settings.storage.published_directory) / "peers" / "CHINO-DESKTOP" / "markers"
        folder.mkdir(parents=True)
        (folder / "packs-in-blish.json").write_text(json.dumps({"packs": {"Made.taco": [1, 1], "Kept.taco": [1, 1]}}),
                                                     encoding="utf-8")
        due, why = self.store().is_due("blish-packs")
        self.assertTrue(due)
        self.assertTrue(why.startswith("a pack left his Blish folders: 3 packs"), why)
        self.assertEqual("adopted", self.store().refresh("blish-packs").action)
        self.assertFalse((self.packs / "Gone.taco").exists(), "taken out of the copy here")
        self.assertTrue((self.packs / "Made.taco").is_file(), "listed, not carried yet: the copy here stands")
        said = json.loads((self.packs / "packs.json").read_text(encoding="utf-8"))
        self.assertEqual(["Gone.taco"], said["taken out this time"])
        self.assertEqual(["Kept.taco", "Made.taco"], [p["name"] for p in said["packs"]])
        self.assertEqual((True, "the packs were read again"), self.store().is_due("routes"))
        self.assertEqual("adopted", self.store().refresh("routes").action)
        self.assertFalse((routes / "1551.bin").exists(), "the map of its trails built no more")
        self.assertTrue((routes / "1550.bin").is_file())

    def test_a_list_that_does_not_read_takes_nothing_out(self) -> None:
        from compass.routes.source import held_by_blish, newest_packs

        a_pack(self.packs / "Kept.taco", map_id=1551)
        folder = Path(self.settings.storage.published_directory) / "peers" / "CHINO-DESKTOP" / "markers"
        folder.mkdir(parents=True)
        (folder / "packs-in-blish.json").write_text("{half a lis", encoding="utf-8")
        self.assertIsNone(held_by_blish(self.settings))
        self.assertEqual(["Kept.taco", "Made.taco"], sorted(newest_packs(self.settings)))

    def test_the_network_is_built_again_when_his_trails_change(self) -> None:
        store = self.store()
        store.refresh("blish-packs")
        store.refresh("routes")
        trails = Path(self.settings.storage.state_directory) / "trails" / "trails.json"
        trails.parent.mkdir(parents=True, exist_ok=True)
        trails.write_text(json.dumps({"trails": []}), encoding="utf-8")
        self.assertEqual((True, "his saved trails changed"), self.store().is_due("routes"))

    def test_both_follow_the_game_build_and_their_own_code(self) -> None:
        from compass.routes.source import BlishPacksSource, RoutesSource

        for source in (BlishPacksSource, RoutesSource):
            self.assertTrue(source.refresh_on_game_build)
            self.assertTrue(source.builds_from_local_data)
            self.assertGreaterEqual(source.builder_version, 1)
        store = self.store()
        store.note_game_build(208039)
        store.refresh("blish-packs")
        store.refresh("routes")
        store = self.store()
        store.note_game_build(208039)
        self.assertEqual((False, "nothing to build again: the packs and his saved trails are as they were"),
                         store.is_due("routes"), "never daily in the week after an update: only at a change")
        self.assertFalse(store.is_due("blish-packs")[0])
        store = self.store()
        store.note_game_build(208040)
        self.assertEqual((True, "game build changed 208039 -> 208040"), store.is_due("blish-packs"))
        self.assertEqual((True, "game build changed 208039 -> 208040"), store.is_due("routes"))


class TheRoadTests(unittest.TestCase):
    """The packs from the PC he plays on to the NAS, whole (2(b)); the keeper keeps every version, dated."""

    def test_one_changed_pack_a_pass_whole_with_its_date(self) -> None:
        from compass.local_copy import LocalCopy

        from tests.test_the_viewer import Heard

        root = temp_root()
        self.addCleanup(shutil.rmtree, root, True)
        settings = make_settings(root)
        addon = root / "Documents" / "Guild Wars 2" / "addons" / "compass-overlay"
        addon.mkdir(parents=True)
        blish = root / "Documents" / "Guild Wars 2" / "addons" / "blishhud" / "markers"
        blish.mkdir(parents=True)
        first = a_pack(blish / "A.taco", mtime=time.time() - 7200)
        a_pack(blish / "B.taco", mtime=time.time() - 3600)
        mirror = root / "mirror"
        mirror.mkdir()
        copy = LocalCopy.__new__(LocalCopy)
        copy.settings, copy.mirror, copy.log, copy.record = settings, mirror, Heard(), {}
        with mock.patch.dict(os.environ, {"COMPASS_OVERLAY_DIR": str(addon), "COMPASS_MACHINE_NAME": "CHINO-DESKTOP"}):
            self.assertEqual(1, copy._publish_the_markers())
            self.assertEqual(1, copy.record["markers_waiting"])
            self.assertEqual(1, copy._publish_the_markers())
            self.assertEqual(0, copy._publish_the_markers(), "nothing moved: nothing sent")
            sent = mirror / "peers" / "CHINO-DESKTOP" / "markers" / "A.taco"
            self.assertEqual(first.read_bytes(), sent.read_bytes())
            self.assertEqual(first.stat().st_mtime_ns, sent.stat().st_mtime_ns, "its own date travels with it")
            os.utime(first, (time.time(), time.time()))
            self.assertEqual(1, copy._publish_the_markers(), "Blish's updater rewrote it: sent again")
            # Block 45, 1(k) (his 292's 11): the list of what Blish's folders hold, beside the packs on the NAS ...
            folder = mirror / "peers" / "CHINO-DESKTOP" / "markers"
            listed = json.loads((folder / "packs-in-blish.json").read_text(encoding="utf-8"))
            self.assertEqual(["A.taco", "B.taco"], sorted(listed["packs"]))
            self.assertEqual("CHINO-DESKTOP", listed["machine"])
            # ... and a pack he deleted from Blish: the list says so, and the NAS's copy goes (the keeper kept it).
            (blish / "B.taco").unlink()
            self.assertEqual(0, copy._publish_the_markers())
            listed = json.loads((folder / "packs-in-blish.json").read_text(encoding="utf-8"))
            self.assertEqual(["A.taco"], sorted(listed["packs"]))
            self.assertEqual(["A.taco", "packs-in-blish.json"], sorted(p.name for p in folder.iterdir()))
            self.assertNotIn("B.taco", copy.record["markers_sent"])
            self.assertTrue(any("taken off the NAS" in line for line in copy.log.lines), copy.log.lines)

    def test_no_blish_folder_here_no_list_and_nothing_taken_off(self) -> None:
        from compass.local_copy import LocalCopy

        from tests.test_the_viewer import Heard

        root = temp_root()
        self.addCleanup(shutil.rmtree, root, True)
        addon = root / "Documents" / "Guild Wars 2" / "addons" / "compass-overlay"
        addon.mkdir(parents=True)
        mirror = root / "mirror"
        kept = a_pack(mirror / "peers" / "DEDICATED-PC" / "markers" / "A.taco")
        copy = LocalCopy.__new__(LocalCopy)
        copy.settings, copy.mirror, copy.log, copy.record = make_settings(root), mirror, Heard(), {}
        with mock.patch.dict(os.environ, {"COMPASS_OVERLAY_DIR": str(addon), "COMPASS_MACHINE_NAME": "DEDICATED-PC"}):
            self.assertEqual(0, copy._publish_the_markers())
        self.assertTrue(kept.is_file(), "no game here: nothing listed, nothing taken off")
        self.assertFalse((kept.parent / "packs-in-blish.json").exists())

    def test_the_keeper_keeps_every_version_dated_and_the_mirror_never_carries_the_packs(self) -> None:
        from compass.keeper import DATED_KINDS, KINDS, dated, kind_of
        from compass.published_parts import REFERENCE_SKIPPED_DIRS, keeper_listings

        root = temp_root()
        self.addCleanup(shutil.rmtree, root, True)
        settings = make_settings(root)
        folder = Path(settings.storage.published_directory) / "peers" / "CHINO-DESKTOP" / "markers"
        a_pack(folder / "A.taco")
        (folder / "A.taco.1234abcd.copying").write_bytes(b"half")
        listed = keeper_listings(settings)["kept-markers"]()
        self.assertEqual([(folder / "A.taco", "markers/CHINO-DESKTOP/A.taco")], listed, "never a landing file")
        self.assertIn("markers", KINDS)
        self.assertIn("markers", DATED_KINDS)
        self.assertTrue(dated("markers/CHINO-DESKTOP/A.taco"))
        self.assertEqual("markers", kind_of("markers/CHINO-DESKTOP/A.taco"))
        self.assertIn("blish-packs", REFERENCE_SKIPPED_DIRS)
        self.assertNotIn("routes", REFERENCE_SKIPPED_DIRS, "the network travels as every reference dataset does")


if __name__ == "__main__":
    unittest.main()
