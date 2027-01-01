"""Verify navigation, release isolation and replacement of a successful build."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from handbook import check, lifecycle
from handbook.__main__ import inventory, promote
from handbook.sources import HOST, Invalid


def redirect(target):
    return check.Page(f'<meta http-equiv="refresh" content="0; url={target}">'.encode())


class Pages(unittest.TestCase):
    def test_follow_aliases(self):
        pages = {"/old/": redirect("/now/"), "/now/": check.Page(b"<h1>Title</h1>")}
        self.assertEqual(check.landing(pages, "/old/"), ("/now/", 1))
        for target in ("/old/", "/missing/", "https://other.invalid/", "/now/#fragment"):
            with self.subTest(target=target), self.assertRaises(Invalid):
                check.landing(pages | {"/now/": redirect(target)}, "/old/")

    def test_reject_duplicate_anchor_or_canonical(self):
        for html in (
            b'<h2 id="one">A</h2><i id="one">B</i>',
            b'<link rel="canonical" href="a"><link rel="canonical" href="b">',
        ):
            with self.assertRaises(Invalid):
                check.Page(html)

    def test_routes_and_fragments(self):
        self.assertEqual(check.route("index.html"), "/")
        self.assertEqual(check.route("v1/index.html"), "/v1/")
        self.assertEqual(check.route("v1/alt-index.html"), "/v1/alt-index.html")
        self.assertEqual(check.internal("/docs/one/", "../two/#A%20B"), ("/docs/two/", "A B"))
        self.assertIsNone(check.internal("/docs/", "https://example.invalid/docs/"))

    def test_sitemap_requires_local_unique_urls(self):
        entry = f"<url><loc>{HOST}/docs/</loc><lastmod>2026-01-26</lastmod></url>"
        self.assertEqual(check.sitemap(f"<urlset>{entry}</urlset>"), {"/docs/": "2026-01-26"})
        for items in ("", entry * 2, entry.replace(HOST, HOST + ".invalid")):
            with self.assertRaises(Invalid):
                check.sitemap(f"<urlset>{items}</urlset>")


class Output(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.output = self.root / "preview"
        self.stage = self.root / "tmp/verified"
        self.output.mkdir()
        self.stage.mkdir(parents=True)

    def test_only_a_generated_directory_is_replaced(self):
        (self.output / "handwritten").write_text("keep")
        with self.assertRaises(Invalid):
            promote(self.stage, self.output)
        self.assertEqual((self.output / "handwritten").read_text(), "keep")
        (self.output / "build.json").write_text('{"schemaVersion":1}')
        with self.assertRaises(Invalid):
            promote(self.stage, self.output)
        (self.output / "build.json").write_text('{"localPreview":true,"schemaVersion":1}')
        (self.stage / "site").mkdir()
        promote(self.stage, self.output)
        self.assertTrue((self.output / "site").is_dir())
        self.assertFalse((self.output / "handwritten").exists())

    def test_failed_install_restores_the_previous_site(self):
        original = self.output / "build.json"
        original.write_text('{"localPreview":true,"schemaVersion":1}')
        with self.assertRaises(OSError):
            promote(self.stage.parent / "absent", self.output)
        self.assertTrue(original.is_file())
        self.assertFalse((self.stage.parent / "previous").exists())

    def test_reject_private_content_and_links(self):
        for data in (
            "/Users/author/work",
            "/home/user/.t3/work",
            "file:///tmp/secret",
        ):
            (self.stage / "unwanted.md").write_text(data)
            with self.assertRaises(Invalid):
                inventory(self.stage)
        (self.stage / "unwanted.md").unlink()
        (self.stage / "alias").symlink_to(self.output)
        with self.assertRaises(Invalid):
            inventory(self.stage)

    def test_source_links_must_be_accounted_for_on_each_line(self):
        path = self.output / "docs/_index.md"
        path.parent.mkdir()
        name = "website/content/docs/_index.md"
        path.write_text("---\nverifiedBy:\n  - api/v1alpha1\n  - old.go\n---\n")
        with patch.object(check, "Source") as source:
            source.files = {"api/v1alpha1/types.go": "100644"}
            source.edits = {}
            source.commit = lifecycle.LIFECYCLE["commit"]
            rows = {name: ["old.go"]}
            result = lifecycle.review_sources(source, "next", [name], self.output, rows)
            self.assertEqual(result["references"], 2)
            self.assertEqual(result["unresolved"], 1)
            with self.assertRaises(Invalid):
                lifecycle.review_sources(source, "next", [name], self.output, {})
            for header in ("verifiedBy:\n  - other.go", "verifiedBy: []", "title: Index"):
                path.write_text("---\n" + header + "\n---\n")
                with self.assertRaises(Invalid):
                    lifecycle.review_sources(source, "next", [name], self.output, rows)
