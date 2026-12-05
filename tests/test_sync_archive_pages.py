import json
import tempfile
import unittest
from pathlib import Path

from scripts.sync_archive_pages import sync


class ArchiveSyncTests(unittest.TestCase):
    def test_historical_headline_and_summary_repair_is_exact_and_idempotent(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            records = [
                dict(id=f"story-{i}", url=f"articles/story-{i}/",
                     title=f"Title {i}", summary=f"Summary {i}", cover=f"assets/{i}.webp",
                     published="2026-12-01", published_at_utc=f"2026-12-01T{i:02}:00:00Z",
                     rubric="news")
                for i in range(22)
            ]
            news = root / "news.json"
            news.write_text(json.dumps(records), encoding="utf-8")
            sync(root, write=True)
            self.assertEqual(sync(root), [])
            article = root / "articles/story-0/index.html"
            article.parent.mkdir()
            article.write_text("article body", encoding="utf-8")
            feed = root / "feed.xml"
            feed.write_text("feed unchanged", encoding="utf-8")
            records[0].update(title="New & approved title", summary="New summary")
            news.write_text(json.dumps(records), encoding="utf-8")
            source = news.read_bytes()
            expected = {root / "articles/page-2.html", root / "rubrics/news/page-2.html"}
            self.assertEqual(set(sync(root)), expected)
            self.assertNotIn("New summary", (root / "articles/page-2.html").read_text())
            self.assertEqual(set(sync(root, write=True)), expected)
            for path in expected:
                self.assertIn("New &amp; approved title", path.read_text())
                self.assertIn("New summary", path.read_text())
            self.assertEqual(sync(root, write=True), [])
            self.assertEqual(news.read_bytes(), source)
            self.assertEqual(article.read_text(), "article body")
            self.assertEqual(feed.read_text(), "feed unchanged")

    def test_symlink_is_rejected_before_any_write(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "news.json").write_text("[]", encoding="utf-8")
            (root / "articles").symlink_to(root / "external", target_is_directory=True)
            with self.assertRaisesRegex(ValueError, "symlink"):
                sync(root, write=True)
            self.assertFalse((root / "rubrics").exists())


if __name__ == "__main__":
    unittest.main()
