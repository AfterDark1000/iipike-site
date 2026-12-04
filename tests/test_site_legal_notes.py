import tempfile
import unittest
from pathlib import Path
from scripts.site_legal_notes import annotate, article_body, patch_page, audit, registry


class LegalNotesTests(unittest.TestCase):
    def test_first_mention_per_object_and_pilot_note(self):
        fragment = ("<p><strong>Meta</strong> объявила. Meta и Instagram. Instagram.</p>"
                    '<a class="editorial-related-card" href="https://example.org/Meta">Facebook</a>'
                    "<p>WhatsApp и Telegram.</p>")
        result = article_body(fragment, "Meta в новостях")
        self.assertEqual(result.count('data-hpii-legal="1"'), 2)
        self.assertIn('<strong>Meta</strong><sup data-hpii-legal="1">*</sup>', result)
        self.assertIn('Instagram<sup data-hpii-legal="1">*</sup>. Instagram.', result)
        self.assertEqual(result.count('class="article-legal-note"'), 1)
        self.assertIn("её деятельность по реализации социальных сетей Facebook и Instagram запрещена в РФ.", result)
        self.assertIn("WhatsApp и Telegram.", result)
        self.assertIn('href="https://example.org/Meta">Facebook</a>', result)
        self.assertEqual(article_body(result, "Meta в новостях"), result)

    def test_title_only_note_and_no_heading_star(self):
        body, notes = annotate("<h2>Meta</h2><p>Компания выпустила продукт.</p>", "Meta")
        self.assertEqual(body, "<h2>Meta</h2><p>Компания выпустила продукт.</p>")
        self.assertIn("Meta Platforms Inc.", notes)

    def test_skip_code_urls_attributes_and_related_cards(self):
        fragment = ('<p>metadata and meta. https://example.org/Meta.</p>'
                    '<p><code>Meta</code><a href="https://example.org/Instagram">Документация</a></p>'
                    '<figure><img alt="Facebook" src="meta.jpg"></figure>'
                    '<a class="editorial-related-card">Instagram</a>')
        self.assertEqual(annotate(fragment), (fragment, ""))

    def test_context_and_distinct_statuses(self):
        self.assertEqual(annotate("<p>Threads in Python.</p>"), ("<p>Threads in Python.</p>", ""))
        body, notes = annotate("<p>Соцсеть Threads и Павел Дуров. WhatsApp.</p>")
        self.assertEqual(body.count('data-hpii-legal="1"'), 2)
        self.assertIn("Threads — социальная сеть компании", notes)
        self.assertIn("30 июля 2026 года Павел Дуров был включён", notes)
        self.assertNotIn("WhatsApp<sup", body)
        self.assertNotIn("запрещённый Telegram", notes)
        self.assertEqual(annotate("<p>Николай Дуров.</p>"), ("<p>Николай Дуров.</p>", ""))

    def test_moore_threads_is_not_the_social_network(self):
        text = "<p>Производители чипов Moore Threads и MetaX подешевели.</p>"
        self.assertEqual(annotate(text), (text, ""))
        body, notes = annotate("<p>Moore Threads выпускает чипы для Meta. Соцсеть Threads растёт.</p>")
        self.assertIn("Moore Threads выпускает", body)
        self.assertIn('Соцсеть Threads<sup data-hpii-legal="1">*</sup>', body)
        self.assertIn("Threads — социальная сеть компании", notes)

    def test_pilot_and_archive_patch_are_idempotent(self):
        page = '<h1>Meta</h1><article class="article-text"><p>Meta и Meta.</p></article>'
        result = patch_page(page)
        self.assertTrue(result.startswith("<h1>Meta</h1>"))
        self.assertEqual(result.count('data-hpii-legal="1"'), 1)
        self.assertEqual(patch_page(result), result)
        pilot = '<h1>Meta</h1><article class="article-text"><p>Meta<sup>*</sup></p><p class="article-legal-note">note</p></article>'
        self.assertEqual(patch_page(pilot), pilot)
        brief = '<h1>Meta</h1><p class="brief-full-text">Meta.</p><p class="brief-source">Link</p>'
        rendered = patch_page(brief, brief=True)
        self.assertIn('</sup>.</p>\n<p class="article-legal-note"', rendered)

    def test_audit_is_read_only_by_default(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            path = root / "articles/example/index.html"
            path.parent.mkdir(parents=True)
            old = '<h1>Meta</h1><article class="article-text"><p>Meta.</p></article>'
            path.write_text(old, encoding="utf-8")
            self.assertEqual(audit(root)["changes"], ["articles/example/index.html"])
            self.assertEqual(path.read_text(encoding="utf-8"), old)
            self.assertEqual(audit(root, apply=True)["changed_count"], 1)
            self.assertEqual(audit(root)["changed_count"], 0)

    def test_registry_is_valid(self):
        self.assertGreaterEqual(len(registry()), 3)


if __name__ == "__main__":
    unittest.main()
