"""The production N1 series must remain a pure projection of published news."""
import json
from pathlib import Path
import unittest

from scripts.site_models_day import model_rows, home_section, render_archive, START, END
from scripts.site_home import update_home

ROOT = Path(__file__).resolve().parents[1]


class ModelsDayTests(unittest.TestCase):
    def test_catalog_home_archive_and_no_duplicates(self):
        rows = json.loads((ROOT / "news.json").read_text(encoding="utf-8"))
        issues = model_rows(rows)
        self.assertGreaterEqual(len(issues), 4)
        home = (ROOT / "index.html").read_text(encoding="utf-8")
        section = home.split(START, 1)[1].split(END, 1)[0]
        self.assertEqual(section.count('class="models-day-card"'), 0)
        self.assertIn('href="models-of-day/"', section)
        self.assertIn("Подборки нейросетей", section)
        self.assertEqual(home, update_home(home, rows, root=ROOT))
        archive = (ROOT / "models-of-day/index.html").read_text(encoding="utf-8")
        self.assertEqual(archive, render_archive(rows))
        for row in issues:
            self.assertIn('href="/' + row["url"] + '"', archive)
            self.assertLessEqual(home.count('href="' + row["url"] + '"'), 1)
        self.assertIn('rel="canonical" href="https://iipike.ru/models-of-day/"', archive)
        self.assertNotIn("/lab/", archive)
        self.assertIn('id="models-day"', home)
        self.assertLess(home.index('id="short-news"'), home.index('id="models-day"'))
        self.assertLess(home.index('id="dossier"'), home.index('id="models-day"'))

    def test_future_issue_and_unsafe_record(self):
        rows = json.loads((ROOT / "news.json").read_text(encoding="utf-8"))
        issue = dict(model_rows(rows)[0], id="ai-models-day-20990101", title="Нейросети дня, 1 января 2099 г.: новый <релиз>",
                     url="articles/ai-models-day-20990101/", published="2099-01-01", published_at_utc="2099-01-01T00:00:00Z")
        self.assertEqual(model_rows(rows + [issue])[0]["id"], issue["id"])
        self.assertIn("новый &lt;релиз&gt;", home_section(rows + [issue]))
        self.assertNotIn(issue["url"], home_section(rows + [dict(issue, cover="../secret.webp")]))
        self.assertNotIn(issue["url"], home_section(rows + [issue], [issue["id"]]))

    def test_weekly_issue_uses_the_same_series_without_changing_its_title(self):
        rows = json.loads((ROOT / "news.json").read_text(encoding="utf-8"))
        issue = next(row for row in rows if row["id"] == "ai-models-day-20261216")
        self.assertTrue(issue["title"].startswith("Нейросети недели:"))
        self.assertIn(issue, model_rows(rows))
        section = home_section([issue])
        archive = render_archive([issue])
        self.assertIn('href="' + issue["url"] + '"', section)
        self.assertIn('href="/' + issue["url"] + '"', archive)
        self.assertIn(issue["title"], archive)
        self.assertEqual(model_rows([dict(issue, title="Нейросети месяца: не эта серия")]), [])


if __name__ == "__main__":
    unittest.main()
