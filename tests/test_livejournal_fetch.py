import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from scripts.livejournal_fetch import Snapshot, choose, timestamp
from scripts.site_rich_text import markdown_to_blocks


class FetchTests(unittest.TestCase):
    def setUp(self):
        self.now = timestamp("2026-12-24T12:00:00Z")
        self.since = timestamp("2026-12-24T10:00:00Z")
        self.rows = [dict(id="old", published_at_utc="2026-12-24T09:00:00Z"),
                     dict(id="newer", published_at_utc="2026-12-24T11:45:00Z"),
                     dict(id="new", published_at_utc="2026-12-24T10:01:00Z"),
                     dict(id="future", published_at_utc="2026-12-24T13:00:00Z")]

    def test_no_backfill_and_oldest_first(self):
        self.assertEqual(choose(self.rows, since=self.since, now=self.now)[0]["id"], "new")

    def test_preview_only_latest(self):
        self.assertEqual(choose(self.rows, since=self.since, now=self.now, preview_latest=True)[0]["id"], "newer")

    def test_future_and_equal_cutover(self):
        self.assertEqual(choose(self.rows[:1] + self.rows[3:], since=self.since, now=self.now), [])
        self.assertEqual(choose([dict(id="same", published_at_utc=self.since.isoformat())],
                                since=self.since, now=self.now), [])

    def test_timezone_required(self):
        with self.assertRaises(ValueError):
            timestamp("2026-12-24T10:00:00")

    @patch("scripts.livejournal_fetch.request")
    def test_snapshot_pins_revision(self, request):
        sha = "a" * 40
        request.side_effect = [json.dumps({"ref":"refs/heads/main","object":{"sha":sha,"type":"commit"}}).encode(), b"ok"]
        snapshot = Snapshot()
        self.assertEqual(snapshot.read("news.json", 100), b"ok")
        self.assertTrue(request.call_args.args[0].endswith("?ref=" + sha))

    @patch("scripts.livejournal_fetch.request")
    def test_duplicate_index_refused(self, request):
        request.side_effect = [json.dumps({"ref":"refs/heads/main","object":{"sha":"a"*40,"type":"commit"}}).encode(),
                               json.dumps([self.rows[0], self.rows[0]]).encode()]
        with self.assertRaises(ValueError):
            Snapshot().index()

    @patch("scripts.livejournal_fetch.request")
    def test_legacy_dates_only(self, request):
        old = dict(id="legacy", published="2026-10-19")
        ref = {"ref":"refs/heads/main","object":{"sha":"a"*40,"type":"commit"}}
        request.side_effect = [json.dumps(ref).encode(),json.dumps([old,self.rows[0]]).encode()]
        self.assertEqual(Snapshot().index(), [self.rows[0]])
        old["published"] = "2026-12-24"
        request.side_effect = [json.dumps(ref).encode(),json.dumps([old,self.rows[0]]).encode()]
        with self.assertRaisesRegex(ValueError, "timestamp"):
            Snapshot().index()

    @patch("scripts.livejournal_fetch.verify_public_page", return_value=False)
    def test_unavailable_page_stops_before_asset_download(self, verify):
        snap = Snapshot.__new__(Snapshot)
        row = dict(id="demo", url="articles/demo/", cover="assets/editorial/demo.webp")
        with tempfile.TemporaryDirectory() as tmp, patch.object(snap, "read", return_value=b"html") as read:
            with self.assertRaisesRegex(ValueError, "deployment"):
                snap.prepare(Path(tmp), row)
            read.assert_called_once_with("articles/demo/index.html", 4_000_000)

    @patch("scripts.livejournal_fetch.verify_public_page", return_value=True)
    def test_complete_preview(self, verify):
        snap = Snapshot.__new__(Snapshot)
        md = "Начало. "*65 + "\n\nТекст [по теме](https://iipike.ru/articles/other/)."
        row = dict(id="demo",url="articles/demo/",cover="assets/editorial/demo.webp",
                   title="Тест",published_at_utc="2026-12-24T10:01:00Z",
                   source_url="https://example.org/news")
        data = dict(row,slug="demo",status="approved",approved_by="human",
                    article_markdown=md,paragraphs=markdown_to_blocks(md), companies=["xai"], topics=["agents"])
        contents = {"articles/demo/index.html":b"<html/>",
                    "content/approved/demo.json":json.dumps(data).encode(),
                    row["cover"]:b"cover", "data/entity_registry.json":json.dumps({"schema_version":1,"companies":[{"key":"xai","name":"xAI"}]}).encode()}
        with tempfile.TemporaryDirectory() as tmp, patch.object(snap,"read",side_effect=lambda p,l:contents[p]):
            _, fields = snap.prepare(Path(tmp), row)
            self.assertEqual(fields["security"], "private")
            self.assertEqual(fields["props"]["taglist"], "xAI, ИИ-агенты")
            self.assertIn("https://iipike.ru/articles/other/", fields["event"])
            self.assertNotIn("Источник:", fields["event"])
