"""Static, offline checks for shared HPII social footer; no network calls."""
from html.parser import HTMLParser
from pathlib import Path
import re
import json
import shutil
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "assets" / "social-footer.js"
CSS = ROOT / "assets" / "site.css"


class Scripts(HTMLParser):
    def __init__(self):
        super().__init__()
        self.scripts = []
        self.footers = 0

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == "script" and values.get("src"):
            self.scripts.append(values["src"])
        if tag == "footer" and "footer" in values.get("class", "").split():
            self.footers += 1


class SocialFooterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = SCRIPT.read_text(encoding="utf-8")
        cls.css = CSS.read_text(encoding="utf-8")

    def test_only_confirmed_platform_urls_are_clickable(self):
        expected = [
            "https://dzen.ru/iipike",
            "https://t.me/iipike",
            "https://vk.com/club242308928",
            "https://www.threads.com/@iipike.ai",
            "https://x.com/iipike_ai",
            "https://max.ru/channel_iipike",
            "https://www.youtube.com/channel/UCCEtLy-Id7ynkGtI_M-OtUQ",
            "https://rutube.ru/channel/82377426",
            "https://www.instagram.com/iipike.ai/",
            "https://iipike.livejournal.com/",
        ]
        for address in expected:
            self.assertIn('url: "' + address + '"', self.source)
        self.assertEqual(len(re.findall(r'url: "https://', self.source)), 10)
        self.assertIn('kind: "rutube"', self.source)
        self.assertIn('kind === "rutube"', self.source)
        self.assertIn(".hpi-social-rutube", self.css)
        self.assertIn('kind: "livejournal"', self.source)
        self.assertIn('kind === "livejournal"', self.source)
        self.assertIn(".hpi-social-livejournal", self.css)
        self.assertIn(".hpi-social-grid{display:grid;grid-template-columns:repeat(5", self.css)
        self.assertNotIn("ссылка на канал уточняется", self.source)
        self.assertIn("paused: true", self.source)

    def test_accessible_secure_links_and_no_external_dependencies(self):
        for text in ('a.target = "_blank"', 'a.rel = "noopener noreferrer"',
                     'aria-label', 'document.createElementNS',
                     'footer.footer', 'if (footer.querySelector(".hpi-social-section"))'):
            self.assertIn(text, self.source)
        self.assertNotIn("innerHTML", self.source)
        self.assertNotIn("fetch(", self.source)
        self.assertNotIn("document.write", self.source)
        self.assertIn("prefers-reduced-motion:reduce", self.css)
        self.assertIn(".hpi-social-grid", self.css)
        self.assertIn("grid-template-columns:repeat(2", self.css)
        node = shutil.which("node")
        if node:
            result = subprocess.run([node, "--check", str(SCRIPT)],
                                    capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_paused_card_text_contrast(self):
        opacity = float(re.search(r"\.hpi-social-paused\{opacity:([.\d]+)\}", self.css)[1])
        # Composite the paused card and its small text over the dark footer.
        # Check even against a black backdrop (conservative lower bound).
        def rgb(value):
            return tuple(int(value[i:i+2],16) for i in (0,2,4))
        def mix(color):
            return tuple(v*opacity for v in rgb(color))
        def luminance(color):
            values=[v/255 for v in color]
            return sum(w*(v/12.92 if v<=.04045 else ((v+.055)/1.055)**2.4)
                       for w,v in zip((.2126,.7152,.0722),values))
        self.assertGreaterEqual((luminance(mix("b7bfbe"))+.05) /
                                (luminance(mix("2a3035"))+.05),4.5)

    def test_footer_legal_copy_matches_registry(self):
        registry = json.loads((ROOT / "data/legal_notices.json").read_text(encoding="utf-8"))
        note = next(g["footer_note"] for g in registry["groups"] if g["id"] == "meta")
        self.assertIn("var legalNote = " + json.dumps(note, ensure_ascii=False), self.source)
        self.assertIn('"* " + legalNote', self.source)
        self.assertIn('platform.kind === "threads" || platform.kind === "instagram"', self.source)
        self.assertIn('wrap.append(heading, grid, bottom, notes)', self.source)

    def test_every_existing_page_has_working_relative_script(self):
        htmls = [
            ROOT / "index.html",
            ROOT / "registry/index.html",
            ROOT / "drafts/index.html",
            ROOT / "articles/google-search-ai-links/index.html",
        ] + sorted((ROOT / "drafts").glob("*/index.html"))
        self.assertGreaterEqual(len(htmls), 10)
        for path in htmls:
            parser = Scripts()
            parser.feed(path.read_text(encoding="utf-8"))
            self.assertEqual(parser.footers, 1, str(path))
            self.assertEqual(sum("social-footer.js" in x for x in parser.scripts), 1, str(path))
            src = next(x for x in parser.scripts if "social-footer.js" in x)
            self.assertTrue((path.parent / src).resolve() == SCRIPT.resolve(), str(path))
            self.assertEqual((path.parent / src).is_file(), True, str(path))

    def test_generated_drafts_keep_the_same_footer(self):
        template = (ROOT / "scripts" / "publish_draft_preview.py").read_text(encoding="utf-8")
        self.assertIn('src="{prefix}assets/social-footer.js"', template)


if __name__ == "__main__":
    unittest.main()
