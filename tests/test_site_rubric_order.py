"""Published rubric pages must use one UTC timeline, and remain generated assets."""
import json
from pathlib import Path
import re
import unittest

from scripts.site_rubrics import RUBRICS, render_page, publication_sort_key, publication_label
from itertools import groupby
from scripts.site_rubrics import paginate_listing, listing_markup, listing_days, read_listing_pages
from scripts.site_home import latest_by_rubric, FOCUS_RUBRICS, update_home

ROOT = Path(__file__).resolve().parents[1]


class RubricOrderingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.records = json.loads((ROOT / "news.json").read_text(encoding="utf-8"))

    def test_all_published_rubric_pages_match_canonical_generator(self):
        for key in RUBRICS:
            with self.subTest(rubric=key):
                file = ROOT / "rubrics" / key / "index.html"
                stored = file.read_text(encoding="utf-8")
                expected = paginate_listing(file, render_page(key, self.records))[file]
                self.assertEqual(stored, expected,
                                 "Rubric page must be rebuilt by generator")

    def test_all_rubric_cards_sorted_by_real_publication_time(self):
        for key in RUBRICS:
            with self.subTest(rubric=key):
                html = listing_markup(ROOT / "rubrics" / key / "index.html")
                got = re.findall(
                    r'<a class="archive-card" href="../../articles/([^/]+)/">',
                    html)
                expected = [
                    record["id"] for record in sorted(
                        (row for row in self.records
                         if row.get("rubric", "news") == key),
                        key=publication_sort_key, reverse=True)]
                self.assertEqual(got, expected)
                self.assertEqual(len(got), len(set(got)))

    def test_rubric_groups_and_real_times_match_complete_chronology(self):
        for key in RUBRICS:
            with self.subTest(rubric=key):
                html = listing_markup(ROOT / "rubrics" / key / "index.html")
                records = sorted((r for r in self.records if r.get("rubric", "news") == key),
                                 key=publication_sort_key, reverse=True)
                labels = [publication_label(r) for r in records]
                days = listing_days(labels)
                self.assertEqual(re.findall(r'<h2 class="rubric-day-title">(.*?)</h2>', html), days)
                self.assertEqual(re.findall(r'<span class="rubric-time" aria-label="([^"]+)">([^<]*)</span>', html),
                                 [(label, label.partition(" · ")[2]) for label in labels])
                self.assertTrue(all(p.count('aria-current="page"') == 1 for p in
                                    read_listing_pages(ROOT / "rubrics" / key / "index.html")))
                self.assertIn(f"Материалов: {len(records)}", html)
                self.assertNotIn("Демонстрационный снимок", html)

    def test_automatic_focus_is_latest_published_one_per_rubric(self):
        rows = latest_by_rubric(self.records)
        expected = [max((r for r in self.records if r.get("rubric", "news") == key),
                        key=publication_sort_key) for key in FOCUS_RUBRICS
                    if any(r.get("rubric", "news") == key for r in self.records)]
        self.assertEqual(rows, expected)
        html = (ROOT / "index.html").read_text(encoding="utf-8")
        self.assertEqual(update_home(html, self.records, root=ROOT), html)
        for row in rows:
            self.assertIn('href="' + row["url"] + '"', html)

    def test_same_day_order_uses_hour_not_slug(self):
        rows = [
            {"id": "z-morning", "published": "2026-11-13",
             "published_at_utc": "2026-11-13T06:15:00Z"},
            {"id": "a-evening", "published": "2026-11-13",
             "published_at_utc": "2026-11-13T18:15:00Z"},
            {"id": "yesterday", "published": "2026-11-12"},
        ]
        actual = sorted(rows, key=publication_sort_key, reverse=True)
        self.assertEqual([row["id"] for row in actual],
                         ["a-evening", "z-morning", "yesterday"])


if __name__ == "__main__":
    unittest.main()
