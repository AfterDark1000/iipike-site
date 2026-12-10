"""Offline regression checks for the site-only editorial candidate pool."""
from datetime import datetime, timezone
import copy
import unittest

from scripts.site_news_pool import (
    add, candidate_id, canonical_url, next_item, continue_item, checkpoint, local_date,
    transition, validate, repair_placeholder_ids
)

NOW = "2026-11-12T07:00:00+00:00"


def fresh():
    return {"schema_version": 1, "note": "Site candidates only; not a publication queue.",
            "items": []}


def record(title, url, **kwargs):
    return {"title": title, "source_url": url, **kwargs}


class SiteNewsPoolTests(unittest.TestCase):
    # Keep unit tests independent of the production pool on disk.
    # Production JSON is validated only by site-news-pool-safety.yml,
    # not by site-first's global unittest discovery: a broken candidate
    # must not block publishing previously approved articles.

    def test_raw_ids_repaired_to_canonical_hashes_without_changing_other_fields(self):
        from copy import deepcopy
        src = fresh()
        src, _ = add(src, [
            record("First announcement from the same source", "https://example.org/press"),
            record("Different update from the same press page", "https://example.org/press"),
            record("Independent third story in this batch", "https://example.org/other"),
        ], now=NOW)
        expected = deepcopy(src)
        for i, item in enumerate(src['items'], start=1):
            item['id'] = f'n-20261115-{i}-raw'
        repaired, report = repair_placeholder_ids(src)
        self.assertEqual(repaired, expected)
        self.assertEqual([x['sequence'] for x in report['repaired']], [1, 2, 3])
        self.assertEqual(len(report['repaired']), 3)
        self.assertTrue(all(x['status'] == 'queued' for x in repaired['items']))
        self.assertEqual(repair_placeholder_ids(repaired)[1]['repaired'], [])

    def test_placeholder_id_repair_refuses_processed_or_unexpected_records(self):
        src, _ = add(fresh(), [record("Unprocessed story", "https://example.org/source")], now=NOW)
        src['items'][0]['id'] = 'n-20261115-1-raw'
        src['items'][0]['status'] = 'in_review'
        src['items'][0]['review_started_at'] = NOW
        with self.assertRaisesRegex(ValueError, 'Refusing to rekey'):
            repair_placeholder_ids(src)
        src['items'][0]['status'] = 'queued'
        src['items'][0]['review_started_at'] = None
        src['items'][0]['id'] = 'unsafe-1'
        with self.assertRaisesRegex(ValueError, 'Refusing unknown candidate ID'):
            repair_placeholder_ids(src)
        src['items'][0]['id'] = 'n-20261115-2-raw'
        with self.assertRaisesRegex(ValueError, 'Refusing unknown candidate ID'):
            repair_placeholder_ids(src)

    def test_raw_placeholder_id_fails_with_identifying_sequence(self):
        pool, _ = add(fresh(), [record('Test candidate title', 'https://example.org/news')],
                      now=NOW)
        pool['items'][0]['id'] = 'n-20261115-124-raw'
        with self.assertRaisesRegex(ValueError, r'Candidate #1.*n-20261115-124-raw'):
            validate(pool)

    def test_empty_file_is_valid(self):
        self.assertEqual(validate(fresh()), fresh())

    def test_batch_keeps_distinct_stories_sharing_one_source(self):
        pool, report = add(fresh(), [
            record("A useful AI story", "https://example.org/story/?utm_source=chat"),
            record("Another title same URL", "https://example.org/story"),
            record("A useful AI story", "https://another.org/story"),
            record("A genuinely different story", "https://example.org/different"),
        ], now=NOW)
        self.assertEqual(len(pool["items"]), 3)
        self.assertEqual([x["sequence"] for x in pool["items"]], [1, 2, 3])
        self.assertEqual(len(report["duplicates"]), 1)
        self.assertEqual(pool["items"][0]["source_url"], "https://example.org/story")
        self.assertEqual(pool["items"][0]["id"], candidate_id("https://example.org/story"))
        self.assertEqual(pool["items"][1]["id"], candidate_id("https://example.org/story",
                                                               "Another title same URL"))
        self.assertNotEqual(pool["items"][0]["id"], pool["items"][1]["id"])
        self.assertFalse(any(x["status"] != "queued" for x in pool["items"]))

    def test_sources_must_be_valid_https(self):
        for bad in ("http://example.com/a", "https://user:pw@example.org/a",
                    "https://example.com:8080/a", "javascript:alert(1)"):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    add(fresh(), [record("A good title", bad)], now=NOW)

    def test_next_selects_hot_first_then_standard_fifo(self):
        pool, _ = add(fresh(), [
            record("Old normal item", "https://example.org/a"),
            record("Fresh urgent item", "https://example.org/b", priority="high"),
            record("Low priority item", "https://example.org/c", priority="low"),
            record("New hot item", "https://example.org/d", priority="high"),
        ], now=NOW)
        claimed_pool, chosen = next_item(pool, now="2026-11-12T08:00:00+00:00")
        self.assertEqual(chosen["title"], "Fresh urgent item")
        self.assertEqual(chosen["sequence"], 2)
        self.assertEqual(chosen["status"], "in_review")
        self.assertEqual(sum(x["status"] == "in_review" for x in claimed_pool["items"]), 1)
        self.assertTrue(all(x["status"] == "queued" for x in pool["items"]))
        second_pool, second = next_item(claimed_pool, now="2026-11-12T08:01:00+00:00")
        self.assertEqual(second["title"], "New hot item")
        self.assertEqual(second["sequence"], 4)
        third_pool, third = next_item(second_pool, now="2026-11-12T08:02:00+00:00")
        self.assertEqual(third["title"], "Old normal item")
        self.assertEqual(third["sequence"], 1)
        final_pool, fourth = next_item(third_pool, now="2026-11-12T08:03:00+00:00")
        self.assertEqual(fourth["title"], "Low priority item")
        self.assertEqual(fourth["sequence"], 3)
        self.assertEqual([x["sequence"] for x in final_pool["items"]], [1, 2, 3, 4])

    def test_newest_event_first_without_renumbering(self):
        pool, _ = add(fresh(), [
            record("Old event added later", "https://example.org/old", event_date="2026-11-01"),
            record("Recent legacy event", "https://example.org/new", summary="11 ноября: announcement"),
            record("Older legacy event", "https://example.org/legacy", summary="8 ноября: announcement"),
            record("Newest explicit event", "https://example.org/latest", event_date="2026-11-12"),
            record("Older high priority event", "https://example.org/hot", event_date="2026-11-02", priority="high"),
        ], now=NOW)
        order = []
        for _ in range(5):
            pool, item = next_item(pool, now=NOW, routing={})
            order.append(item["sequence"])
        self.assertEqual(order, [5, 4, 2, 3, 1])
        self.assertEqual([x["sequence"] for x in pool["items"]], [1, 2, 3, 4, 5])

    def test_invalid_event_date_is_rejected(self):
        with self.assertRaises(ValueError):
            add(fresh(), [record("Invalid event date", "https://example.org/date", event_date="2026-11-31")], now=NOW)

    def test_batch_preserves_explicit_selection_order_across_chat_batches(self):
        first, _ = add(fresh(), [
            record("First item in first chat", "https://example.org/a"),
            record("Second item in first chat", "https://example.org/b"),
        ], now=NOW)
        later, _ = add(first, [
            record("First item in second chat", "https://example.org/c"),
            record("Second item in second chat", "https://example.org/d"),
        ], now=NOW)
        self.assertEqual([i["sequence"] for i in later["items"]], [1, 2, 3, 4])
        self.assertEqual([i["title"] for i in later["items"]],
                         ["First item in first chat", "Second item in first chat",
                          "First item in second chat", "Second item in second chat"])

    def test_continue_is_read_only_and_keeps_original_reservation_date(self):
        pool, _ = add(fresh(), [
            record("Old held item", "https://example.org/a"),
            record("Another held item", "https://example.org/b")
        ], now=NOW)
        pool, first = next_item(pool, now="2026-11-12T08:00:00+00:00")
        pool, second = next_item(pool, now="2026-11-12T09:00:00+00:00")
        before = copy.deepcopy(pool)
        resumed = continue_item(pool)
        self.assertEqual(resumed["id"], first["id"])
        self.assertEqual(resumed["review_started_at"], "2026-11-12T08:00:00+00:00")
        self.assertEqual(continue_item(pool, item_id=second["id"])["id"], second["id"])
        self.assertIsNone(continue_item(pool, item_id="n-fake"))
        self.assertEqual(pool, before)
        self.assertEqual(local_date("2026-11-12T08:00:00+00:00"),
                         "12.11.2026 13:00 (UTC+05:00)")

    def test_checkpoint_survives_resume_without_resetting_date(self):
        pool, _ = add(fresh(), [record("Long analysis to resume", "https://example.org/a")], now=NOW)
        pool, item = next_item(pool, now="2026-11-12T10:00:00+00:00")
        reserved_at = item["review_started_at"]
        pool, updated = checkpoint(pool, item["id"],
                                   "Sources verified; next: draft the introduction")
        self.assertEqual(updated["review_started_at"], reserved_at)
        self.assertEqual(continue_item(pool)["note"],
                         "Sources verified; next: draft the introduction")
        with self.assertRaises(ValueError):
            checkpoint(pool, item["id"], "")
        with self.assertRaises(ValueError):
            checkpoint(pool, item["id"], "x" * 1501)
        pool, _ = transition(pool, item["id"], "return", now=NOW)
        with self.assertRaises(ValueError):
            checkpoint(pool, item["id"], "Invalid after return")

    def test_return_goes_back_to_original_fifo_position(self):
        pool, _ = add(fresh(), [
            record("Old first item", "https://example.org/a"),
            record("Later second item", "https://example.org/b")
        ], now=NOW)
        pool, selected = next_item(pool, now=NOW)
        pool, _ = transition(pool, selected["id"], "return", now=NOW)
        self.assertEqual(next_item(pool, now=NOW)[1]["id"], selected["id"])
        self.assertEqual(pool["items"][0]["sequence"], 1)

    def test_incorrect_sequence_is_rejected(self):
        pool, _ = add(fresh(), [
            record("Some news title", "https://example.org/a"),
            record("Another news title", "https://example.org/b")
        ], now=NOW)
        broken = copy.deepcopy(pool)
        broken["items"][1]["sequence"] = 1
        with self.assertRaises(ValueError):
            validate(broken)

    def test_repeated_add_does_not_reset_claimed_item(self):
        pool, _ = add(fresh(), [record("Interesting new launch", "https://example.org/a")], now=NOW)
        pool, selected = next_item(pool, now=NOW)
        next_pool, report = add(pool, [
            record("Interesting new launch", "https://example.org/a?utm_campaign=test")
        ], now=NOW)
        self.assertEqual(report["added"], [])
        self.assertEqual(next_pool["items"][0]["status"], "in_review")
        self.assertEqual(selected["id"], next_pool["items"][0]["id"])

    def test_existing_url_id_survives_new_story_from_same_source(self):
        pool, _ = add(fresh(), [record("One announcement about AI", "https://example.org/big-release")],
                      now=NOW)
        existing_id = pool["items"][0]["id"]
        later, report = add(pool, [
            record("Another announcement about robots", "https://example.org/big-release")
        ], now=NOW)
        self.assertEqual(later["items"][0]["id"], existing_id)
        self.assertEqual(later["items"][1]["sequence"], 2)
        self.assertNotEqual(later["items"][1]["id"], existing_id)
        self.assertEqual(len(report["added"]), 1)

    def test_return_and_approve_require_real_article_id(self):
        pool, _ = add(fresh(), [record("Interesting new launch", "https://example.org/a")], now=NOW)
        pool, selected = next_item(pool, now=NOW)
        with self.assertRaises(ValueError):
            transition(pool, selected["id"], "approve", now=NOW)
        returned, item = transition(pool, selected["id"], "return", now=NOW)
        self.assertEqual(item["status"], "queued")
        self.assertIsNone(item["review_started_at"])
        resumed, selected = next_item(returned, now=NOW)
        finished, item = transition(resumed, selected["id"], "approve",
                                    article_id="verified-story-20261112", now=NOW)
        self.assertEqual(item["article_id"], "verified-story-20261112")
        self.assertEqual(item["status"], "approved")
        self.assertEqual(sum(i["status"] == "queued" for i in finished["items"]), 0)

    def test_reject_does_not_create_article(self):
        pool, _ = add(fresh(), [record("Incorrect claim story", "https://example.org/b")], now=NOW)
        pool, selected = next_item(pool, now=NOW)
        pool, item = transition(pool, selected["id"], "reject", note="No primary source", now=NOW)
        self.assertIsNone(item["article_id"])
        self.assertEqual(item["status"], "rejected")
        self.assertIsNone(next_item(pool)[1])

    def test_validation_rejects_duplicate_and_unsafe_state(self):
        pool, _ = add(fresh(), [record("Interesting new launch", "https://example.org/a")], now=NOW)
        damaged = copy.deepcopy(pool)
        damaged["items"].append(copy.deepcopy(damaged["items"][0]))
        with self.assertRaises(ValueError):
            validate(damaged)
        damaged = copy.deepcopy(pool)
        damaged["items"][0]["status"] = "approved"
        with self.assertRaises(ValueError):
            validate(damaged)


if __name__ == "__main__":
    unittest.main()
