""""+ changes" when the tree has edits not yet committed (block 52, section 4; question 383 of 7 Oct, the block-51
report's Finding 4).

compass\\version.py named HEAD's short sha for a git working tree.  A tree with edits not yet committed - block 50's
plan.py sat uncommitted in C:\\Projects\\Claude from 16:01 to 16:11 on 7 October - named HEAD, not what a program
started then had loaded.  Now the reader also asks `git status --porcelain --untracked-files=no` once, at the same
start, in the same five seconds, and when it prints anything the commit reads "<sha> + changes".  Tracked files only:
a file git does not track is no part of the code that loaded unless a tracked file was edited to load it.  An export
(EXPORT.json) never says it.  Every test here works on a made repository in its own scratch folder.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import unittest
from unittest import mock

from compass import version
from tests.compass_support import temp_root
from tests.test_every_program_names_its_commit import a_repository, git


class PlusChangesTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.repo = a_repository(self.root)
        self.sha = git(self.repo, "rev-parse", "--short", "HEAD")

    def test_a_clean_tree_is_the_sha(self) -> None:
        self.assertEqual(self.sha, version.read_commit(self.repo))

    def test_an_edited_tracked_file_is_the_sha_plus_changes(self) -> None:
        (self.repo / "made.txt").write_text("a made file, edited\n", encoding="utf-8")
        self.assertEqual(" + changes", version.CHANGES)
        self.assertEqual(f"{self.sha} + changes", version.read_commit(self.repo))

    def test_a_staged_edit_is_changes_too(self) -> None:
        (self.repo / "made.txt").write_text("a made file, edited and staged\n", encoding="utf-8")
        git(self.repo, "add", "made.txt")
        self.assertEqual(f"{self.sha} + changes", version.read_commit(self.repo))

    def test_a_deleted_tracked_file_is_changes_too(self) -> None:
        (self.repo / "made.txt").unlink()
        self.assertEqual(f"{self.sha} + changes", version.read_commit(self.repo))

    def test_an_untracked_file_alone_is_the_sha(self) -> None:
        (self.repo / "untracked.txt").write_text("git does not track this\n", encoding="utf-8")
        self.assertEqual(self.sha, version.read_commit(self.repo))

    def test_committing_the_edit_is_the_new_sha_alone(self) -> None:
        (self.repo / "made.txt").write_text("a made file, edited\n", encoding="utf-8")
        git(self.repo, "commit", "-q", "-am", "the edit")
        new = git(self.repo, "rev-parse", "--short", "HEAD")
        self.assertNotEqual(self.sha, new)
        self.assertEqual(new, version.read_commit(self.repo))

    def test_an_export_never_says_it(self) -> None:
        (self.repo / version.EXPORT_FILENAME).write_text(json.dumps({"commit": "e83f19e"}), encoding="utf-8")
        (self.repo / "made.txt").write_text("a made file, edited\n", encoding="utf-8")
        self.assertEqual("e83f19e", version.read_commit(self.repo))

    def test_the_words_go_to_the_health_files_rows_as_they_come(self) -> None:
        self.assertEqual("e83f19e + changes", version.said_by({"commit": "e83f19e + changes"}))


class TheGitCallTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.repo = a_repository(self.root)

    def test_one_status_call_five_seconds_no_window_no_index_lock(self) -> None:
        real = subprocess.run
        with mock.patch.object(version.subprocess, "run", side_effect=real) as run:
            version.read_commit(self.repo)
        status = [c for c in run.call_args_list if "status" in c.args[0]]
        self.assertEqual(1, len(status))
        self.assertEqual(["git", "--no-optional-locks", "status", "--porcelain", "--untracked-files=no"],
                         status[0].args[0])
        self.assertEqual(5.0, status[0].kwargs["timeout"])
        self.assertEqual(str(self.repo), status[0].kwargs["cwd"])
        self.assertEqual(getattr(subprocess, "CREATE_NO_WINDOW", 0), status[0].kwargs["creationflags"])

    def test_a_status_that_cannot_say_leaves_the_sha_alone(self) -> None:
        sha = git(self.repo, "rev-parse", "--short", "HEAD")
        real = subprocess.run

        def status_fails(cmd, *a, **kw):  # noqa: ANN001, ANN002, ANN003, ANN202
            if "status" in cmd:
                raise subprocess.TimeoutExpired(cmd, 5)
            return real(cmd, *a, **kw)

        (self.repo / "made.txt").write_text("edited\n", encoding="utf-8")
        with mock.patch.object(version.subprocess, "run", side_effect=status_fails):
            self.assertEqual(sha, version.read_commit(self.repo))

    def test_no_status_call_outside_the_repositorys_top(self) -> None:
        inside = self.repo / "a-copy-of-the-code"
        inside.mkdir()
        real = subprocess.run
        with mock.patch.object(version.subprocess, "run", side_effect=real) as run:
            self.assertEqual(version.UNKNOWN, version.read_commit(inside))
        self.assertFalse([c for c in run.call_args_list if "status" in c.args[0]])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
