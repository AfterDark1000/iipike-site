import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from scripts import auto_editor_cancel as c, site_news_pool as pool, triage_apply_requests as triage
from scripts.editorial_collections import empty

NOW = "2026-11-25T03:00:00+00:00"


def write(root, rel, obj):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj) + "\n", encoding="utf-8")
    return path


class CancellationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.main = Path(self.temp.name) / "main"
        self.intake = Path(self.temp.name) / "intake"
        self.pool, _ = pool.add({"schema_version": 1, "note": "fixture", "items": []},
            [{"title": "Experimental AI news", "source_url": "https://example.org/1"}], now=NOW)
        item = self.pool["items"][0]
        aid, claim = "auto-unpublished-article", "auto-request-1.json"
        item.update(status="in_review", review_started_at=NOW,
                    note=f"AUTO_EDITOR claim={claim}; article_id={aid}")
        self.routes = {"schema_version": 1, "approved_date": "2026-11-25", "source": "test",
                       "source_pool_sha": "test", "note": "test",
                       "items": [{"sequence": 1, "pool_id": item["id"], "lane": "long", "decision": "full"}]}
        rq = write(self.main, Path("data/auto_editor/requests") / claim, {"test": 1})
        write(self.main, Path("data/auto_editor/receipts") / claim,
              {"status": "reserved", "request": claim, "pool_id": item["id"], "pool_sequence": 1,
               "article_id": aid, "claimed_at": NOW, "request_sha256": hashlib.sha256(rq.read_bytes()).hexdigest()})
        write(self.main, "news.json", [])
        draft = write(self.intake, f"editorial_inbox/auto_drafts/{aid}.json",
                      {"article_id": aid, "revision": 3, "pool_id": item["id"], "pool_sequence": 1,
                       "request": claim, "status": "ready_for_review", "updated_at": NOW})
        draft_sha = c.blob(draft.read_bytes())
        self.decision = write(self.intake, f"editorial_inbox/auto_decisions/{aid}-r3.json",
                              {"article_id": aid, "revision": 3, "updated_at": NOW,
                               "draft_blob_sha": draft_sha, "action": "approve_text",
                               "status": "text_approved_cover_pending", "decided_by": "AfterDark1000",
                               "decided_at": NOW, "note": "", "schema_version": 1})
        self.req = {"schema_version": 1, "worker": "hpii-morning-triage",
                    "approval": "explicit_chief_editor_chat_command", "action": c.ACTION,
                    "sequence": 1, "pool_id": item["id"], "article_id": aid, "claim": claim,
                    "review_started_at": NOW, "revision": 3, "draft_sha": draft_sha,
                    "decision_sha": c.blob(self.decision.read_bytes()), "reason": "Chief cancelled unpublished material."}
        self.old = self.decision.read_bytes()

    def prepare(self):
        return c.prepare(self.main, self.intake, self.pool, self.routes, self.req)

    def close(self):
        return c.close(self.main, self.intake, self.pool, self.routes, self.req, source="test")

    def test_cancel_then_close_and_replay_intake(self):
        with self.assertRaises(ValueError):
            self.close()
        self.assertEqual(len(self.prepare()), 2)
        archive = self.intake / c.paths(self.req)[2]
        self.assertEqual(archive.read_bytes(), self.old)
        self.assertEqual(json.loads(self.decision.read_bytes())["action"], "reject")
        self.assertEqual(self.prepare(), [])
        p, r, receipt = self.close()
        self.assertEqual(p["items"][0]["status"], "rejected")
        self.assertEqual(r["items"][0]["lane"], "hold")
        self.assertEqual(receipt["archived_approval_blob"], self.req["decision_sha"])
        self.assertEqual(self.pool["items"][0]["status"], "in_review")

    def test_existing_story_handoff_or_publication_blocks(self):
        aid = self.req["article_id"]
        for root, rel in [(self.intake, f"editorial_inbox/stories/{aid}.json"),
                          (self.intake, f"editorial_inbox/auto_handoffs/{aid}-r3-v1.json"),
                          (self.main, f"editorial_inbox/stories/{aid}.json")]:
            path = write(root, rel, {})
            with self.assertRaises(ValueError):
                self.prepare()
            path.unlink()
        write(self.main, "news.json", [{"id": aid}])
        with self.assertRaises(ValueError):
            self.prepare()
        self.assertEqual(self.decision.read_bytes(), self.old)

    def test_wrong_approval_or_reservation_blocks(self):
        before = copy.deepcopy(self.req)
        self.req["decision_sha"] = "a"*40
        with self.assertRaises(ValueError):
            self.prepare()
        self.req = before
        self.pool["items"][0]["note"] += " changed"
        with self.assertRaises(ValueError):
            self.prepare()
        self.assertEqual(self.decision.read_bytes(), self.old)

    def test_consumer_requires_intake_and_records_sha_bound_receipt(self):
        write(self.main, triage.POOL, self.pool)
        write(self.main, triage.ROUTES, self.routes)
        write(self.main, "data/editorial_collections.json", empty())
        name = "cancel-test.json"
        path = write(self.main, triage.REQUESTS / name, self.req)
        self.prepare()
        result = triage.consume(self.main, intake_root=self.intake)[name]
        self.assertEqual(result["status"], "applied")
        self.assertEqual(result["request_sha256"], hashlib.sha256(path.read_bytes()).hexdigest())
        self.assertEqual(triage.consume(self.main, intake_root=self.intake), {})
