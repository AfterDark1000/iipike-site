import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock
from scripts.livejournal_worker import Queue, send, reconcile, next_row, timestamp


class WorkerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/"public.sqlite"
        self.queue = Queue(self.path)
        self.client = Mock()
        self.fields = {"subject":"Новость", "event":"<p>Текст</p>", "security":"public"}
        self.ack = {"itemid":2,"ditemid":824,"url":"https://iipike.livejournal.com/824.html"}
        self.client.call.return_value = self.ack
        self.record = dict(self.ack, **self.fields)
        self.client.read.return_value = [self.record]

    def post(self):
        return send(self.client,self.queue,"a","https://iipike.ru/articles/a/",self.fields)

    def test_persisted_success_and_duplicate(self):
        self.assertEqual(self.post()["status"],"PUBLISHED")
        self.queue = Queue(self.path)
        self.assertEqual(self.post()["status"],"PUBLISHED")
        self.client.call.assert_called_once()

    def test_no_replay_if_payload_changed(self):
        self.post()
        self.fields["event"] = "<p>Новая версия</p>"
        self.assertEqual(self.post()["status"],"PUBLISHED")
        self.client.call.assert_called_once()

    def test_no_match_remains_held(self):
        self.client.call.side_effect = TimeoutError()
        self.post()
        self.client.recent.return_value = []
        self.assertEqual(reconcile(self.client,self.queue,"a")["status"],"HELD")
        self.client.call.assert_called_once()

    def test_ack_persisted_on_readback_failure(self):
        self.client.read.side_effect = TimeoutError()
        row = self.post()
        self.assertEqual(row["status"],"HELD")
        self.assertIn("824.html",row["ack"])
        self.queue = Queue(self.path)
        self.client.read.side_effect = None
        self.assertEqual(reconcile(self.client,self.queue,"a")["status"],"PUBLISHED")
        self.client.call.assert_called_once()
        self.client.recent.assert_not_called()

    def test_no_ack_recovers_by_exact_match(self):
        self.client.call.side_effect = ConnectionResetError()
        self.assertEqual(self.post()["status"],"HELD")
        self.client.recent.return_value = [self.record]
        self.assertEqual(reconcile(self.client,self.queue,"a")["status"],"PUBLISHED")
        self.client.call.assert_called_once()

    def test_multiple_matches_remain_held(self):
        self.client.call.side_effect = TimeoutError()
        self.post()
        self.client.recent.return_value = [self.record,self.record]
        self.assertEqual(reconcile(self.client,self.queue,"a")["status"],"HELD")

    def test_wrong_journal_not_confirmed(self):
        self.client.call.return_value = dict(self.ack,url="https://other.livejournal.com/824.html")
        self.assertEqual(self.post()["status"],"HELD")
        self.client.read.assert_not_called()

    def test_wrong_security_not_confirmed(self):
        self.record["security"]="private"
        self.assertEqual(self.post()["status"],"HELD")

    def test_interrupted_claim_blocks_other_article(self):
        self.assertTrue(self.queue.claim("a","https://iipike.ru/articles/a/",self.fields))
        self.queue = Queue(self.path)
        self.assertFalse(self.queue.claim("b","https://iipike.ru/articles/b/",self.fields))

    def test_no_private_claim(self):
        self.fields["security"]="private"
        with self.assertRaises(ValueError):
            self.post()

    def test_next_post_limits(self):
        since = timestamp("2026-12-24T12:00:00Z")
        at = timestamp("2026-12-24T15:00:00Z")
        rows = [{"id":"old","published_at_utc":"2026-12-24T11:00:00Z"},
                {"id":"done","published_at_utc":"2026-12-24T12:01:00Z"},
                {"id":"next","published_at_utc":"2026-12-24T13:00:00Z"}]
        posts = [{"slug":"done","status":"PUBLISHED","updated":"2026-12-24T12:30:00Z"}]
        self.assertEqual(next_row(rows,posts,since,at)[0]["id"],"next")
        self.assertEqual(next_row(rows,[],since,at)[1],"PUBLIC_PILOT_REQUIRED")
        posts[0]["updated"]="2026-12-24T14:30:00Z"
        self.assertEqual(next_row(rows,posts,since,at)[1],"RATE_WAIT")
        posts[0]["status"]="HELD"
        self.assertEqual(next_row(rows,posts,since,at)[1],"HELD_REVIEW_REQUIRED")
