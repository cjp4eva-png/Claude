"""(Step 6, block 1, section 4) What leaves DEDICATED-PC for the other PC, and what never does.

A clean copy of the code and the launchers, landed whole and checked, beside the
settings a viewer starts from - which carry no key and no way for one to arrive.
"""

from __future__ import annotations

import hashlib
import io
import json
import tarfile
import unittest
from pathlib import Path
from unittest import mock

from gw2api.settings import load_settings

from compass.viewer import NO_KEY_ENV, is_viewer, viewer_template
from tools.export_for_another_pc import land

from tests.compass_support import outside_the_test_folder, temp_root


def a_tar(files: dict[str, bytes]) -> bytes:
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w") as bundle:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            bundle.addfile(info, io.BytesIO(data))
    return out.getvalue()


class TheExportTests(unittest.TestCase):
    def test_it_lands_whole_with_the_template_and_says_which_commit(self) -> None:
        tar = a_tar({"compass/__init__.py": b"", "compass/cli.py": b"print('hi')\n", "Health Window.pyw": b"x"})
        root = temp_root()
        said = land(tar, root / "abc1234", commit="abc1234", template=viewer_template())
        target = root / "abc1234"
        self.assertEqual(b"print('hi')\n", (target / "compass" / "cli.py").read_bytes())
        self.assertEqual(hashlib.sha256(tar).hexdigest(), said["tar_sha256"])
        self.assertEqual(said, {**json.loads((target / "EXPORT.json").read_text(encoding="utf-8"))})
        self.assertEqual(viewer_template(), json.loads((target / "config.viewer.json").read_text(encoding="utf-8")))
        self.assertFalse((root / "abc1234.landing").exists())
        again = land(tar, target, commit="abc1234", template=viewer_template())
        self.assertEqual(3, again["files"], "a second export replaces the first whole")

    def test_a_file_that_does_not_land_whole_is_refused(self) -> None:
        tar = a_tar({"compass/cli.py": b"print('hi')\n"})
        root = temp_root()
        with mock.patch.object(Path, "write_bytes", lambda self, data: Path.write_text(self, "cut", encoding="utf-8")):
            with self.assertRaises(RuntimeError):
                land(tar, root / "abc1234", commit="abc1234", template=viewer_template())
        self.assertFalse((root / "abc1234").exists())


class TheTemplateTests(unittest.TestCase):
    def test_it_makes_a_viewer_with_no_key_and_its_own_folders(self) -> None:
        folder = temp_root()
        config = folder / "config.local.json"
        config.write_text(json.dumps(viewer_template()), encoding="utf-8")
        with mock.patch.dict("os.environ", {"GW2_API_KEY": "a-key-that-must-not-arrive"}), \
                outside_the_test_folder("the template names the folders the other PC will "
                                        "use - the NAS mirror and its own copy; this only loads it"):
            settings = load_settings(str(config))
        self.assertTrue(is_viewer(settings))
        self.assertIsNone(settings.api_key)
        self.assertEqual(NO_KEY_ENV, viewer_template()["api_key_env"])
        self.assertEqual([], viewer_template()["features"])
        self.assertTrue(settings.storage.state_directory.endswith(str(Path("GW2Compass") / "state")))
        # The window reads its own copy of the mirror, kept under its own folder (block 2).
        self.assertTrue(settings.viewer.mirror_reference_directory.startswith(str(Path("N:/GW2 Compass/published"))))
        self.assertTrue(settings.reference.directory.endswith(str(Path("GW2Compass") / "copy" / "reference")))
        self.assertTrue(settings.storage.directory.endswith(str(Path("GW2Compass") / "copy" / "archive")))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
