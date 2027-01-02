"""Exercise the same Git readers and filters that assemble the site."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from handbook import sources
from handbook.lifecycle import stable_source
from handbook.sources import Invalid, Source


class Inputs(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.site = self.root / "manual"
        self.repo = self.root / "repo"
        self.repo.mkdir()
        self.git("init", "--quiet", "--object-format=sha1")
        self.page = self.repo / "website/content/docs/page.md"
        self.page.parent.mkdir(parents=True)
        self.page.write_text("# A task\n")
        self.snapshot = self.repo / "website/snapshots/0.6.x/docs/page.md"
        self.snapshot.parent.mkdir(parents=True)
        self.snapshot.write_text("# Frozen\n")
        self.git("add", "website")
        self.git("commit", "-qm", "Initial manual")
        self.commit = self.git("rev-parse", "HEAD")
        self.git("tag", sources.LIFECYCLE["release"])
        self.page.write_text("# A local edit\n")

    def git(self, *args):
        env = dict(
            sources.git_env(),
            GIT_CONFIG_GLOBAL=os.devnull,
            GIT_CONFIG_NOSYSTEM="1",
            GIT_AUTHOR_NAME="Fixture",
            GIT_AUTHOR_EMAIL="example@example.invalid",
            GIT_COMMITTER_NAME="Fixture",
            GIT_COMMITTER_EMAIL="example@example.invalid",
        )
        return subprocess.check_output(["git", "-C", self.repo, *args], env=env).decode().strip()

    def test_selects_exact_commit_without_local_overrides(self):
        source = Source(self.repo, self.commit)
        with patch.dict(
            os.environ,
            GIT_DIR="/missing",
            GIT_WORK_TREE="/missing",
            GIT_INDEX_FILE="/missing",
            GIT_OBJECT_DIRECTORY="/missing",
        ):
            self.assertTrue(source.read("website/content/docs/page.md").startswith(b"# A task"))
        for ref in ("main", "HEAD", source.commit[:12], None, self.git("write-tree")):
            with self.subTest(ref=ref), self.assertRaises(Invalid):
                Source(self.repo, ref)

    def test_release_tag_must_match_the_recorded_commit(self):
        with patch.dict(sources.LIFECYCLE, stable=self.commit):
            self.assertEqual(sources.select(self.repo, self.commit).commit, self.commit)
        with self.assertRaises(Invalid):
            sources.select(self.repo, self.commit)

    def stable_catalog(self, manual, reviewed=None):
        return patch.dict(
            sources.LIFECYCLE,
            commit=self.commit,
            stable=self.commit,
            stableManual=manual,
            stableExtraBlobs=reviewed or {},
        )

    def test_pinned_manual_requires_the_reviewed_backport(self):
        self.git("commit", "-qam", "Correct the stable manual")
        manual = self.git("rev-parse", "HEAD")
        source = Source(self.repo, self.commit)
        tag = sources.LIFECYCLE["release"]
        with self.stable_catalog(manual):
            self.assertEqual(stable_source(source, f'sourceRef: "{manual}"').commit, manual)
            with self.assertRaisesRegex(Invalid, "review the stable manual"):
                stable_source(source, f'sourceRef: "{tag}"')
            candidate = Source(self.repo, manual)
            self.assertEqual(stable_source(candidate, f'sourceRef: "{tag}"').commit, self.commit)

    def test_pinning_a_manual_does_not_allow_product_changes(self):
        (self.repo / "main.go").write_text("package main\n")
        self.git("add", "main.go")
        self.git("commit", "-qm", "Change the operator")
        manual = self.git("rev-parse", "HEAD")
        source = Source(self.repo, self.commit)
        with self.stable_catalog(manual):
            with self.assertRaisesRegex(Invalid, "also changes main.go"):
                stable_source(source, f'sourceRef: "{manual}"')

    def test_stable_manual_with_reviewed_changes_outside_the_handbook(self):
        policy = self.repo / "SECURITY.md"
        policy.write_text("Migration support dates\n")
        self.git("add", "SECURITY.md")
        self.git("commit", "-qam", "Update the manual and security policy")
        manual = self.git("rev-parse", "HEAD")
        reviewed = {"SECURITY.md": self.git("rev-parse", "HEAD:SECURITY.md")}
        with self.stable_catalog(manual, reviewed):
            source = Source(self.repo, self.commit)
            stable = stable_source(source, f'sourceRef: "{manual}"')
            self.assertEqual(stable.commit, manual)
            paths = stable.markdown("website/content", self.site)
            self.assertEqual(paths, ["website/content/docs/page.md"])
            self.assertFalse((self.site / "SECURITY.md").exists())
            with patch.dict(reviewed, {"other.md": reviewed["SECURITY.md"]}):
                with self.assertRaisesRegex(Invalid, "review the files outside"):
                    stable_source(source, f'sourceRef: "{manual}"')

            self.page.write_text("# Revised procedure\n")
            self.git("commit", "-qam", "Edit only the manual")
            candidate = Source(self.repo, self.git("rev-parse", "HEAD"))
            preview = stable_source(candidate, f'sourceRef: "{candidate.commit}"')
            self.assertEqual(preview.commit, candidate.commit)

            self.git("update-index", "--chmod=+x", "SECURITY.md")
            self.git("commit", "-qm", "Make the reviewed file executable")
            executable = self.git("rev-parse", "HEAD")
            with self.assertRaisesRegex(Invalid, "file mode for SECURITY.md"):
                stable_source(candidate, f'sourceRef: "{executable}"')

            self.git("update-index", "--chmod=-x", "SECURITY.md")
            policy.write_text("Different policy\n")
            self.git("commit", "-qam", "Change an already reviewed file")
            changed = self.git("rev-parse", "HEAD")
            with self.assertRaisesRegex(Invalid, "unreviewed stable change to SECURITY.md"):
                stable_source(candidate, f'sourceRef: "{changed}"')

    def test_extra_blobs_cannot_allow_other_website_content(self):
        path = "website/content/contribute.md"
        (self.repo / path).write_text("# Contribute\n")
        self.git("add", path)
        self.git("commit", "-qm", "Change a shared page")
        manual = self.git("rev-parse", "HEAD")
        reviewed = {path: self.git("rev-parse", f"HEAD:{path}")}
        with self.stable_catalog(manual, reviewed):
            with self.assertRaisesRegex(Invalid, "also changes website/content/contribute.md"):
                stable_source(Source(self.repo, self.commit), f'sourceRef: "{manual}"')

    def test_author_edits_are_limited_to_tracked_current_pages(self):
        self.snapshot.write_text("# Changed snapshot\n")
        self.page.with_name("new.md").write_text("# New\n")
        source = Source(self.repo, self.commit)
        source.preview_edits()
        self.page.write_text("# Changed during the build\n")
        paths = source.markdown("website/content", self.site)
        self.assertEqual(paths, ["website/content/docs/page.md"])
        self.assertEqual((self.site / "docs/page.md").read_text(), "# A local edit\n")
        self.assertEqual(source.read("website/snapshots/0.6.x/docs/page.md"), b"# Frozen\n")
        _, revisions = source.history(paths, "website/content")
        self.assertEqual(revisions, {})
        original = Source(self.repo, self.commit)
        _, revisions = original.history(paths, "website/content")
        self.assertEqual(revisions, {"docs/page.md": self.commit})

    def test_editing_requires_the_selected_checkout(self):
        self.git("commit", "-qam", "Changed page")
        with self.assertRaises(Invalid):
            Source(self.repo, self.commit).preview_edits()

    def test_author_edits_reject_linked_files(self):
        self.page.unlink()
        self.page.symlink_to(self.snapshot)
        with self.assertRaises(Invalid):
            Source(self.repo, self.commit).preview_edits()
