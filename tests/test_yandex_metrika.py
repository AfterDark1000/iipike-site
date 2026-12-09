"""Regression coverage for Yandex.Metrika on existing and future HPII pages."""
from html.parser import HTMLParser
from pathlib import Path
import re
import shutil
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
SHARED = ROOT / "assets" / "social-footer.js"
COUNTER = "114100188"


class ScriptSources(HTMLParser):
    def __init__(self):
        super().__init__()
        self.script_srcs = []

    def handle_starttag(self, tag, attrs):
        if tag == "script":
            src = dict(attrs).get("src")
            if src:
                self.script_srcs.append(src)


class YandexMetrikaTests(unittest.TestCase):
    def test_single_counter_and_requested_options(self):
        script = SHARED.read_text(encoding="utf-8")
        self.assertEqual(script.count("https://mc.yandex.ru/metrika/tag.js?id=" + COUNTER), 1)
        self.assertEqual(len(re.findall(r"ym\(114100188, 'init'", script)), 1)
        for option in ("ssr", "webvisor", "clickmap", "ecommerce",
                       "referrer", "url", "accurateTrackBounce", "trackLinks"):
            self.assertRegex(script, rf'{option}\s*:')
        self.assertIn('window.localStorage.getItem(KEY)', script)
        self.assertIn('if (choice === "yes") startTracking()', script)
        self.assertIn('if (running) return', script)
        self.assertIn('window.location.reload()', script)
        self.assertIn('https://iipike.ru/privacy/', script)

    def test_all_public_html_pages_load_shared_tracker(self):
        # All first-party pages (including historical and future generated news
        # pages) use the shared footer JS. The Yandex verification HTML is not a page.
        pages = sorted(ROOT.rglob("index.html"))
        self.assertGreater(len(pages), 200)
        for page in pages:
            # Isolated, noindex design prototypes are not reader analytics.
            # Their separate regression test below enforces this boundary.
            if (ROOT / "lab" / "design" in page.parents
                    or page == ROOT / "lab" / "favicon" / "index.html"
                    or page == ROOT / "lab" / "dzen-rss-test" / "index.html"):
                continue
            # Campaign shortcuts are redirect-only and must not load the tracker.
            # A tracker on these pages would count a duplicate pageview.
            if page in (ROOT / "dzen" / "index.html",
                        ROOT / "threads" / "index.html",
                        ROOT / "x" / "index.html",
                        # The editorial utility is not reader content:
                        # counting the owner's visits would pollute analytics.
                        ROOT / "admin" / "index.html") or ROOT / "admin" in page.parents:
                continue
            html = page.read_text(encoding="utf-8")
            if "<html" not in html.lower():
                continue
            parser = ScriptSources()
            parser.feed(html)
            matches = [x for x in parser.script_srcs if "social-footer.js" in x]
            self.assertEqual(len(matches), 1, str(page.relative_to(ROOT)))
            self.assertEqual((page.parent / matches[0]).resolve(), SHARED.resolve(),
                             str(page.relative_to(ROOT)))

    def test_design_lab_is_noindex_and_tracker_free(self):
        lab = ROOT / "lab" / "design"
        pages = sorted(lab.rglob("index.html"))
        self.assertTrue(pages, "Design laboratory pages missing")
        pilot = ROOT / "lab" / "dzen-rss-test" / "index.html"
        if pilot.is_file():
            pages.append(pilot)
        favicon = ROOT / "lab" / "favicon" / "index.html"
        if favicon.is_file():
            pages.append(favicon)
        for page in pages:
            with self.subTest(page=str(page.relative_to(ROOT))):
                html = page.read_text(encoding="utf-8")
                parser = ScriptSources()
                parser.feed(html)
                self.assertFalse(any("social-footer.js" in src for src in parser.script_srcs))
                self.assertNotIn("mc.yandex.ru", html)
                self.assertNotIn(COUNTER, html)
                self.assertRegex(html, r'(?i)<meta\s+name="robots"\s+content="[^"]*\bnoindex\b[^"]*">')

    def test_future_generated_templates_reference_shared_file(self):
        for file in ("scripts/publish_approved_article.py", "scripts/site_topics.py",
                     "scripts/site_rubrics.py", "scripts/publish_draft_preview.py"):
            source = (ROOT / file).read_text(encoding="utf-8")
            self.assertIn("assets/social-footer.js", source, file)

    def test_tracker_code_is_valid_javascript(self):
        node = shutil.which("node")
        if node:
            checked = subprocess.run([node, "--check", str(SHARED)],
                                     capture_output=True, text=True, timeout=10)
            self.assertEqual(checked.returncode, 0, checked.stderr)


if __name__ == "__main__":
    unittest.main()
