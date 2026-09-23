"""His unlocked mounts are on the account sweep (block 16, section 4; list item 46).

Block 16 asked for two addresses, account/mounts/skins and account/mounts/types.
They were added on 20 September (585248c, "The recorder saves everything the
game tells about his account") with every other keyed address, and his account
snapshots carry both kinds from 20 September 22:29 on (142 records of each by
23 September 21:13).  This pins it: the two addresses are read on the account
job, each answer is written under its own kind, and the gem store's mount-skin
rows are answered from the mount_skins record.
"""

from __future__ import annotations

import unittest
from types import SimpleNamespace

from compass.account import EVERYTHING_ELSE, fetch_account_rows
from compass.unlocks import his

from tests.test_every_keyed_address import a_client, area_row_of


class TheTwoAddressesTests(unittest.TestCase):
    def test_both_are_in_the_table_with_their_kinds_and_permissions(self) -> None:
        by_endpoint = {a.endpoint: a for a in EVERYTHING_ELSE}
        self.assertEqual(("mount_skins", "mount_skins", ("account", "unlocks")),
                         (by_endpoint["account/mounts/skins"].area, by_endpoint["account/mounts/skins"].kind,
                          by_endpoint["account/mounts/skins"].scopes))
        self.assertEqual(("mount_types", "mount_types", ("account", "unlocks")),
                         (by_endpoint["account/mounts/types"].area, by_endpoint["account/mounts/types"].kind,
                          by_endpoint["account/mounts/types"].scopes))

    def test_a_fixture_answer_is_asked_and_written_under_each_kind(self) -> None:
        client, transport = a_client()
        transport.respond("/v2/account/mounts/skins", body=[1, 2, 3, 46, 103], times=3)
        transport.respond("/v2/account/mounts/types", body=["raptor", "skimmer", "griffon"], times=3)
        rows, problems = fetch_account_rows(client, areas=["mount_skins", "mount_types"])
        self.assertEqual([], problems)
        skins = next(r for r in rows if r.get("kind") == "mount_skins")
        types = next(r for r in rows if r.get("kind") == "mount_types")
        self.assertEqual([1, 2, 3, 46, 103], skins.get("value", skins.get("data")))
        self.assertEqual(["raptor", "skimmer", "griffon"], types.get("value", types.get("data")))
        self.assertTrue(area_row_of(rows, "mount_skins")["observed"])
        self.assertTrue(area_row_of(rows, "mount_types")["observed"])
        asked = [str(call) for call in getattr(transport, "calls", [])]
        if asked:
            self.assertTrue(any("mounts/skins" in c for c in asked))

    def test_the_gem_store_reads_his_mount_skins_record_and_nothing_without_it(self) -> None:
        with_record = SimpleNamespace(unlocks={"mount_skins": [1, 2, 3]})
        self.assertEqual({1, 2, 3}, his(with_record, "mount_skins"))
        self.assertIsNone(his(SimpleNamespace(unlocks={}), "mount_skins"),
                          "no record of the kind: nothing is said from it")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
