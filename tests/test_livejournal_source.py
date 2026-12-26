import json
import tempfile
import unittest
from pathlib import Path
from scripts.livejournal_source import article_payload, site_link_map
from scripts.site_rich_text import markdown_to_blocks


class SourceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.markdown = ('Вступительный абзац. ' * 20 + '\n\n## Заголовок\n\n'
                         'Обычный **текст**. [По теме](https://iipike.ru/articles/other/)\n\n![Подпись & детали](illustrations/demo/one.webp)')
        self.row = dict(id='demo', title='Тест', url='articles/demo/',
                        published_at_utc='2026-12-21T14:31:18Z',
                        cover='assets/editorial/demo.webp',
                        source_url='https://example.org/paper?utm_source=chatgpt.com&x=1')
        self.data = dict(self.row, slug='demo', status='approved', approved_by='human',
                         source_title='Научная & работа',
                         article_markdown=self.markdown, paragraphs=markdown_to_blocks(self.markdown))
        self.put('articles/demo/index.html', '<html></html>')
        self.put(self.row['cover'], 'fixture')
        self.put('assets/editorial/inline/demo/one.webp', 'fixture')
        self.save()

    def put(self, path, value):
        file = self.root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(value, encoding='utf-8')

    def save(self):
        self.put('content/approved/demo.json', json.dumps(self.data))

    def test_full_html(self):
        source, fields = article_payload(self.root, self.row)
        event = fields['event']
        self.assertEqual(fields['security'], 'private')
        self.assertEqual(fields['hour'], 19)
        self.assertIn('<strong>текст</strong>', event)
        self.assertIn('https://iipike.ru/assets/editorial/demo.webp', event)
        self.assertIn('https://iipike.ru/assets/editorial/inline/demo/one.webp', event)
        self.assertNotIn('<figure', event)
        self.assertIn('<i>Подпись &amp; детали</i>', event)
        self.assertNotIn('https://example.org/paper', event)
        self.assertNotIn('Первоисточник:', event)
        self.assertNotIn('Источник:', event)
        self.assertNotIn(source, event)
        self.assertIn('https://iipike.ru/articles/other/', event)

    def test_editorial_tags(self):
        self.data.update(companies=['xai'], products=['grok'], topics=['agents'])
        self.save()
        registry = {'companies':[{'key':'xai','name':'xAI'}], 'products':[{'key':'grok','name':'Grok'}]}
        _, fields = article_payload(self.root, self.row, registry=registry)
        self.assertEqual(fields['props']['taglist'], 'xAI, Grok, ИИ-агенты')

    def test_cut_after_lead(self):
        _, fields = article_payload(self.root, self.row)
        event = fields['event']
        opener = '<lj-cut text="Читать дальше">'
        self.assertEqual(event.count(opener), 1)
        self.assertEqual(event.count('</lj-cut>'), 1)
        before, after = event.split(opener)
        self.assertIn('https://iipike.ru/assets/editorial/demo.webp', before)
        self.assertIn('Вступительный абзац.', before)
        self.assertTrue(before.endswith('</p>'))
        self.assertNotIn('Обычный', before)
        self.assertIn('<h2>Заголовок</h2>', after)
        self.assertIn('<strong>текст</strong>', after)
        self.assertIn('Подпись &amp; детали', after)
        self.assertTrue(after.endswith('</lj-cut>'))

    def test_approved_crosslink_to_site(self):
        self.data["article_markdown"] += "\n\n[Kimi K3.2 Flash](https://dzen.ru/a/aypDh8-rWCRYwj74?utm_source=chatgpt.com) и [чужой материал](https://dzen.ru/a/ayRKItpA9EOJAGBT) и [источник](https://example.org/news)."
        self.data["paragraphs"] = markdown_to_blocks(self.data["article_markdown"])
        self.data["site_crosslinks"] = {"6b2a4387cfab582458c23ef8": "ai-models-day-20261222"}
        self.save()
        _, fields = article_payload(self.root, self.row)
        event = fields["event"]
        self.assertIn('href="https://iipike.ru/articles/ai-models-day-20261222/"', event)
        self.assertNotIn("aypDh8-rWCRYwj74", event)
        self.assertIn("Kimi K3.2 Flash", event)
        self.assertIn('href="https://dzen.ru/a/ayRKItpA9EOJAGBT"', event)
        self.assertIn('href="https://example.org/news"', event)

    def test_crosslink_mapping_validation(self):
        self.assertEqual(site_link_map({}), {})
        for bad in ([], {"wrong": "demo"}, {"6b2a4387cfab582458c23ef8": "../secret"}):
            with self.assertRaises(ValueError):
                site_link_map({"site_crosslinks": bad})

    def test_missing_inline(self):
        (self.root / 'assets/editorial/inline/demo/one.webp').unlink()
        with self.assertRaises(ValueError):
            article_payload(self.root, self.row)

    def test_source_mismatch(self):
        self.data['source_url'] = 'https://example.org/other'
        self.save()
        with self.assertRaises(ValueError):
            article_payload(self.root, self.row)

    def test_unapproved(self):
        self.data['status'] = 'draft'
        self.save()
        with self.assertRaises(ValueError):
            article_payload(self.root, self.row)

    def test_block_mismatch(self):
        self.data['paragraphs'][0]['text'] = 'changed'
        self.save()
        with self.assertRaises(ValueError):
            article_payload(self.root, self.row)
