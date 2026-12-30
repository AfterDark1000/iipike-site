"""Automatic homepage focus: actual public catalog, priority, and stable refresh."""
import json
import re
from pathlib import Path
import tempfile
import unittest

from scripts.site_home import (
    FOCUS_END, FOCUS_START, FOCUS_RUBRICS, load_focus_items, latest_by_rubric,
    render_focus_section, render_home_section, sorted_published, update_home,
)

ROOT = Path(__file__).resolve().parents[1]


class FocusTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.records = json.loads((ROOT / "news.json").read_text(encoding="utf-8"))
        cls.html = (ROOT / "index.html").read_text(encoding="utf-8")

    def section(self):
        return self.html.split(FOCUS_START)[1].split(FOCUS_END)[0]

    def test_latest_published_one_per_rubric_in_priority_order(self):
        rows = sorted_published(self.records)
        expected = [next(r for r in rows if r.get("rubric", "news") == key)
                    for key in FOCUS_RUBRICS if any(r.get("rubric", "news") == key for r in rows)]
        self.assertEqual(latest_by_rubric(self.records), expected)
        got = re.findall(r'data-rubric="([^"]+)" href="([^"]+)"', self.section())
        self.assertEqual(got, [(r.get("rubric", "news"), r["url"]) for r in expected])
        self.assertEqual(len(got), len(set(got)))
        for _, url in got:
            self.assertTrue((ROOT / url / "index.html").is_file())
        self.assertEqual(self.html.count(FOCUS_START), 1)
        self.assertEqual(self.html.count(FOCUS_END), 1)
        blocks = ["focus", "archive", "short-news", "dossier", "models-day"]
        offsets = [self.html.index(f'id="{key}"') for key in blocks]
        self.assertEqual(offsets, sorted(offsets))
        fresh = self.html.split("<!-- HPII_PUBLISHED_SECTION_START -->")[1].split(
            "<!-- HPII_PUBLISHED_SECTION_END -->")[0]
        ids = {r["id"] for r in expected}
        self.assertEqual(re.findall(r'href="(articles/[^"]+/)"', fresh),
                         [r["url"] for r in rows if r["id"] not in ids][:5])
        self.assertNotIn('href="drafts/', self.section())
        self.assertNotIn("Выбор редакции", self.section())
        self.assertNotIn('href="promises/', self.html)

    def test_new_release_replaces_only_its_rubric_and_tie_break_is_stable(self):
        start = latest_by_rubric(self.records)
        row = dict(start[0], id="zzzz-new-release", url="articles/zzzz-new-release/",
                   published="2099-01-01", published_at_utc="2099-01-01T00:00:00Z")
        tie = dict(row, id="aaaa-new-release", url="articles/aaaa-new-release/")
        expected = [row] + start[1:]
        self.assertEqual(latest_by_rubric(self.records + [tie, row]), expected)
        self.assertEqual(latest_by_rubric(list(reversed(self.records + [tie, row]))), expected)
        self.assertIn(row["url"], render_focus_section(self.records + [row]))
        self.assertNotIn(start[0]["url"], render_focus_section(self.records + [row]))
        self.assertNotIn(row["url"], render_home_section(self.records + [row]))

    def test_empty_rubrics_and_unsafe_links_are_omitted(self):
        one = next(r for r in self.records if r.get("rubric") == "news")
        bad = dict(one, id="draft", url="drafts/draft/", published="2099-01-01")
        bad_cover = dict(one, id="bad-cover", url="articles/bad-cover/", cover="../secret.webp")
        unknown = dict(one, id="unknown", url="articles/unknown/", rubric="unknown")
        self.assertEqual(latest_by_rubric([bad, bad_cover, unknown, one]), [one])
        self.assertEqual(latest_by_rubric([]), [])
        self.assertEqual(render_focus_section([]), "")
        self.assertNotIn(one["url"], render_home_section([one]))
        self.assertIn('href="articles/"', render_home_section([one]))

    def test_rebuild_idempotent_and_independent_of_old_editorial_picks(self):
        self.assertEqual(update_home(self.html, self.records, root=ROOT), self.html)
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "data").mkdir()
            (root / "data/home_focus.json").write_text('{"obsolete":true}')
            # Preserve existing Dossier slot and give it its normal configuration.
            (root / "data/dossier.json").write_text((ROOT / "data/dossier.json").read_text())
            rendered = update_home(self.html, self.records, root=root)
            self.assertEqual(re.findall(r'data-rubric="([^"]+)" href="([^"]+)"', rendered),
                             re.findall(r'data-rubric="([^"]+)" href="([^"]+)"', self.html))
        # Historical editorial choices remain stored, untouched.
        self.assertEqual(len(load_focus_items(ROOT)), 4)

    def test_injected_headline_is_escaped(self):
        record = {"id":"in-news","title":'Alert <script>"not safe"</script>',
                  "url":"articles/in-news/","cover":"assets/safe.webp",
                  "published":"2026-11-05","rubric":"news"}
        markup = render_focus_section([record])
        self.assertNotIn("<script>", markup)
        self.assertIn("&lt;script&gt;", markup)
        self.assertIn("articles/in-news/", markup)


if __name__ == "__main__":
    unittest.main()
