"""Offline tests for Dzen full-text RSS (NO Dzen publishing)."""
import datetime as dt
import json
from pathlib import Path
import tempfile
import unittest
from xml.etree import ElementTree as ET

from scripts.build_dzen_rss import CONTENT_NS, cdata, read_settings, render, render_bundle

UTC = dt.timezone.utc
DZEN_LINK = "https://dzen.ru/a/auxfoJL-EAlB7Skz"
SITE_LINK = "https://iipike.ru/articles/openai-linux-root-948-20261104/"
SOURCE = (
    "**OpenAI** изучила Firefox и нашла опасные ошибки. " * 7
    + "\n\n## Проверка безопасности\n\n"
    + "Прежние испытания [описаны в Дзене](" + DZEN_LINK + "). "
    + "Это проверенная редакционная ссылка на прежний выпуск. " * 4
    + "\n\n**Первоисточник:** [OpenAI](https://openai.com/index/introducing-gpt-6-cyber/)"
)
SLUG = "gpt-6-cyber-firefox-81-vulnerabilities-20261105"
PUB = "2026-11-06T12:45:36Z"


class DzenRssTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        for path in ("content/approved", "articles/" + SLUG, "assets/editorial", "data"):
            (self.root / path).mkdir(parents=True, exist_ok=True)
        self.cover = self.root / "assets/editorial" / (SLUG + ".webp")
        self.cover.write_bytes(b"WEBP TEST" * 120)
        self.row = {
            "id": SLUG, "url": "articles/" + SLUG + "/",
            "title": "GPT-6 Cyber нашёл 81 уязвимость Firefox",
            "summary": "Mozilla получила результаты тестирования.",
            "published_at_utc": PUB,
            "cover": "assets/editorial/" + SLUG + ".webp",
        }
        from scripts.site_rich_text import markdown_to_blocks
        self.source = {
            "slug": SLUG, "status": "approved",
            "approved_by": "Редактор ХПИИ",
            "title": self.row["title"],
            "published_at_utc": PUB,
            "cover": self.row["cover"],
            "article_markdown": SOURCE,
            "paragraphs": markdown_to_blocks(SOURCE),
            "site_crosslinks": {"6aec5fa092fe100941ed2933": "openai-linux-root-948-20261104"},
        }
        self.approved_path = self.root / "content/approved" / (SLUG + ".json")
        self.approved_path.write_text(json.dumps(self.source, ensure_ascii=False), encoding="utf-8")
        self.page = self.root / "articles" / SLUG / "index.html"
        self.page.write_text("<html>Published</html>", encoding="utf-8")
        self.config_path = self.root / "data/dzen_rss_export.json"
        self.settings = {"schema_version": 1, "mode": "standby",
                         "cutover_at_utc": None, "max_items": 40}
        self.save_config()

    def save_config(self):
        self.config_path.write_text(json.dumps(self.settings), encoding="utf-8")

    def items(self, xml):
        root = ET.fromstring(xml)
        return root.findall("./channel/item")

    def test_dzen_cta_is_italic_in_both_rss_modes_only(self):
        from PIL import Image
        from scripts.site_rich_text import render_blocks
        cta = "Подписывайтесь на «Хроники Пикирующего ИИ»."
        self.source["dzen_cta"] = cta
        self.approved_path.write_text(json.dumps(self.source), encoding="utf-8")
        original = self.approved_path.read_bytes()
        self.assertNotIn(cta, render_blocks(self.source["paragraphs"]))
        for mode in ("standby", "draft"):
            if mode == "draft":
                Image.new("RGB", (960, 540), "blue").save(self.cover, "WEBP")
                self.settings.update(mode="draft", cutover_at_utc=PUB)
            item = self.items(render_bundle(self.root, [self.row], settings=self.settings)[0])[0]
            body = item.findtext("{" + CONTENT_NS + "}encoded")
            tag = "i" if mode == "draft" else "em"
            self.assertIn("<p><" + tag + ">" + cta + "</" + tag + "></p>", body)
            self.assertEqual(body.count(cta), 1)
            self.assertNotIn(cta, item.findtext("description"))
            self.assertEqual(self.approved_path.read_bytes(), original)

    def test_opt_out_dzen_links_only_keeps_original_and_internal_links(self):
        from PIL import Image
        from scripts.site_rich_text import markdown_to_blocks, render_blocks
        self.source["article_markdown"] = SOURCE + (
            "\n\n[Скачать модель](https://example.org/weights) · [GitHub](https://example.org/repo).\n\n"
            "**[Только документация](https://example.org/docs)**.\n\n"
            "https://example.org/bare.\n\n"
            "Модель [доступна бесплатно](https://example.org/service).\n\n"
            "[Внутренняя статья](" + DZEN_LINK + ").\n\n"
            "- **[Демо](https://example.org/demo)**\n"
            "- https://example.org/raw.\n\n"
            "| Модель | Ссылка |\n| --- | --- |\n"
            "| A | [Репозиторий](https://github.com/example/model) |\n"
            "| B | [Дзен](" + DZEN_LINK + ") |")
        self.source["paragraphs"] = markdown_to_blocks(self.source["article_markdown"])
        self.source["dzen_external_links"] = False
        self.approved_path.write_text(json.dumps(self.source), encoding="utf-8")
        original = self.approved_path.read_bytes()
        site = render_blocks(self.source["paragraphs"])
        self.assertIn('href="https://example.org/demo"', site)
        self.assertIn('href="https://github.com/example/model"', site)
        for mode in ("standby", "draft"):
            if mode == "draft":
                Image.new("RGB", (960, 540), "blue").save(self.cover, "WEBP")
                self.settings.update(mode="draft", cutover_at_utc=PUB)
            item = self.items(render_bundle(self.root, [self.row], settings=self.settings)[0])[0]
            body = item.findtext("{" + CONTENT_NS + "}encoded")
            self.assertIn('href="' + DZEN_LINK + '"', body)
            self.assertIn("Демо", body)
            self.assertNotIn("Скачать модель · GitHub", body)
            self.assertNotIn("Только документация", body)
            self.assertIn("Модель доступна бесплатно.", body)
            self.assertIn("Внутренняя статья", body)
            self.assertIn("<li>", body)
            self.assertNotIn("https://example.org", body)
            self.assertNotIn("https://github.com/example/model", body)
            self.assertNotIn("https://openai.com/index/", body)
            self.assertEqual(self.approved_path.read_bytes(), original)
            self.assertEqual(item.findtext("guid"), "https://iipike.ru/" + self.row["url"])

    def test_chatgpt_utm_guard_applies_to_dzen_body_and_table_links(self):
        from scripts.site_rich_text import markdown_to_blocks
        from scripts.dzen_table_images import table_links
        self.source["article_markdown"] = SOURCE.replace(
            "https://openai.com/index/introducing-gpt-6-cyber/",
            "https://openai.com/index/introducing-gpt-6-cyber/?utm_source=chatgpt.com&id=1#top")
        self.source["paragraphs"] = markdown_to_blocks(self.source["article_markdown"])
        self.approved_path.write_text(json.dumps(self.source, ensure_ascii=False), encoding="utf-8")
        original = self.approved_path.read_bytes()
        item = self.items(render(self.root, [self.row]))[0]
        body = item.findtext("{" + CONTENT_NS + "}encoded")
        self.assertIn('href="https://openai.com/index/introducing-gpt-6-cyber/?id=1#top"', body)
        self.assertNotIn("utm_source=chatgpt.com", body)
        self.assertEqual(self.approved_path.read_bytes(), original)
        block = {"headers": ["Модель"], "rows": [
            ["[Демо](https://example.org/demo?utm_source=chatgpt.com&id=3)"],
            ["[ХПИИ](https://iipike.ru/?utm_source=dzen&utm_medium=social)"],
        ]}
        self.assertEqual(table_links(block), [
            "https://example.org/demo?id=3",
            "https://iipike.ru/?utm_source=dzen&utm_medium=social",
        ])

    def test_legal_notes_in_rss_and_native_draft_preserve_approved_source(self):
        from PIL import Image
        from scripts.site_rich_text import markdown_to_blocks
        from scripts.site_legal_notes import registry
        self.source["article_markdown"] = ("**Meta** и **Instagram** проверяют функции. "
            "Meta повторно. Moore Threads и MetaX. " * 8
            + "\n\n## Facebook\n\nFacebook и Telegram. "
            + "[ссылка](https://example.org/Instagram)")
        self.source["paragraphs"] = markdown_to_blocks(self.source["article_markdown"])
        self.approved_path.write_text(json.dumps(self.source), encoding="utf-8")
        original = self.approved_path.read_bytes()
        note = next(note for group, note, _, _, _ in registry() if group == "meta")
        for mode in ("standby", "draft"):
            if mode == "draft":
                Image.new("RGB", (960, 540), "blue").save(self.cover, "WEBP")
                self.settings.update(mode="draft", cutover_at_utc=PUB)
            item = self.items(render_bundle(self.root, [self.row], settings=self.settings)[0])[0]
            body = item.findtext("{" + CONTENT_NS + "}encoded")
            self.assertEqual(item.findtext("title"), self.row["title"])
            self.assertEqual(body.count("*"), 4)
            self.assertEqual(body.count(note), 1)
            self.assertIn("<h2>Facebook</h2>", body)
            self.assertIn("Facebook* и Telegram", body)
            self.assertIn("Moore Threads и MetaX", body)
            self.assertIn('href="https://example.org/Instagram"', body)
            self.assertEqual(self.approved_path.read_bytes(), original)

    def test_dzen_legal_notes_are_idempotent_and_table_only_is_note_only(self):
        from scripts.site_legal_notes import dzen_body
        body = "<p><b>Meta</b> и Instagram.</p><p>Meta повторно.</p>"
        marked = dzen_body(body)
        self.assertIn("<b>Meta</b>* и Instagram*", marked)
        self.assertEqual(marked, dzen_body(marked))
        self.assertEqual(dzen_body("<p>Moore Threads и MetaX.</p>"), "<p>Moore Threads и MetaX.</p>")
        table = "<table><tr><td>Instagram</td></tr></table>"
        marked = dzen_body(table)
        self.assertTrue(marked.startswith(table + "\n<p>* "))
        self.assertNotIn("Instagram*</td>", marked)
        self.assertIn("<p>* ", dzen_body("<p>Текст.</p>", "Meta"))
        self.assertIn("<p>* ", dzen_body("<p>Текст.</p>", extra="Instagram"))

    def test_full_original_dzen_body_cover_guid_and_date(self):
        original = self.approved_path.read_bytes()
        output = render(self.root, [self.row])
        items = self.items(output)
        self.assertEqual(len(items), 1)
        item = items[0]
        url = "https://iipike.ru/articles/" + SLUG + "/"
        self.assertEqual(item.findtext("title"), self.row["title"])
        self.assertEqual(item.findtext("link"), url)
        self.assertEqual(item.findtext("guid"), url)
        self.assertEqual(item.findtext("pubDate"), "Fri, 06 Nov 2026 12:45:36 GMT")
        body = item.findtext("{" + CONTENT_NS + "}encoded")
        self.assertIn("<strong>OpenAI</strong>", body)
        self.assertIn("<h2>Проверка безопасности</h2>", body)
        self.assertIn('href="' + DZEN_LINK + '"', body)
        self.assertNotIn('href="' + SITE_LINK + '"', body)
        self.assertIn('src="https://iipike.ru/' + self.row["cover"] + '"', body)
        enclosure = item.find("enclosure")
        self.assertEqual(enclosure.get("url"), "https://iipike.ru/" + self.row["cover"])
        self.assertEqual(enclosure.get("length"), str(self.cover.stat().st_size))
        self.assertEqual(enclosure.get("type"), "image/webp")
        self.assertEqual(self.approved_path.read_bytes(), original)
        self.assertEqual(render(self.root, [self.row]), output)

    def test_only_published_and_approved_site_first_stories(self):
        self.page.unlink()
        self.assertEqual(len(self.items(render(self.root, [self.row]))), 0)
        self.page.write_text("Published", encoding="utf-8")
        altered = [{**self.row, "dzen_id": "6aec5fa092fe100941ed2933"}]
        self.assertEqual(len(self.items(render(self.root, altered))), 0)
        mirrored = [{**self.row, "site_first_dzen_id": "6aec5fa092fe100941ed2933"}]
        self.assertEqual(len(self.items(render(self.root, mirrored))), 0)
        self.source["status"] = "draft"
        self.approved_path.write_text(json.dumps(self.source), encoding="utf-8")
        self.assertEqual(len(self.items(render(self.root, [self.row]))), 0)

    def test_newly_staged_approved_article_is_exported_in_same_commit(self):
        self.page.unlink()
        self.approved_path.unlink()
        self.assertEqual(len(self.items(render(self.root, [self.row]))), 0)
        self.assertEqual(len(self.items(render(self.root, [self.row], staged=self.source))), 1)

    def test_cutover_excludes_old_manual_dzen_materials(self):
        self.settings["mode"] = "active"
        self.settings["cutover_at_utc"] = "2026-11-07T00:00:00Z"
        self.save_config()
        self.assertEqual(len(self.items(render(self.root, [self.row]))), 0)
        self.settings["cutover_at_utc"] = "2026-11-06T12:45:36Z"
        self.save_config()
        self.assertEqual(len(self.items(render(self.root, [self.row]))), 1)
        self.assertEqual(len(self.items(render(self.root, [self.row]))), 1)

    def test_illustration_without_caption(self):
        from PIL import Image
        from scripts.build_dzen_rss import draft_html
        from scripts.site_rich_text import markdown_to_blocks
        path = self.root / "assets/editorial/inline" / SLUG / "no-caption.webp"
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (800, 450), "blue").save(path, "WEBP")
        blocks = markdown_to_blocks(SOURCE + "\n\n![](illustrations/" + SLUG + "/no-caption.webp)")
        images = {}
        body = draft_html(self.root, SLUG, blocks, images)
        self.assertIn('inline-no-caption.webp.jpg" alt=""></figure>', body)
        self.assertNotIn("<figcaption></figcaption>", body)
        self.assertEqual(len(images), 1)

    def test_native_draft_jpeg_cover_inline_and_table_with_stable_guid(self):
        import io
        from PIL import Image
        from scripts.site_rich_text import markdown_to_blocks
        Image.new("RGB", (960, 540), "blue").save(self.cover, "WEBP")
        path = self.root / "assets/editorial/inline" / SLUG / "frame.webp"
        path.parent.mkdir(parents=True)
        Image.new("RGBA", (500, 300), (255, 0, 0, 100)).save(path, "WEBP")
        self.source["article_markdown"] = (
            SOURCE + "\n\n![Кадр](illustrations/" + SLUG + "/frame.webp)"
            + "\n\n| Модель | Результат |\n| --- | --- |\n| A | 42 |"
        )
        self.source["paragraphs"] = markdown_to_blocks(self.source["article_markdown"])
        self.approved_path.write_text(json.dumps(self.source), encoding="utf-8")
        self.settings.update(mode="draft", cutover_at_utc=PUB)
        self.save_config()
        xml, images = render_bundle(self.root, [self.row])
        item = self.items(xml)[0]
        self.assertEqual([x.text for x in item.findall("category")],
                         ["native-draft", "format-article"])
        self.assertEqual(item.findtext("guid"), "https://iipike.ru/" + self.row["url"])
        self.assertEqual(item.find("enclosure").get("type"), "image/jpeg")
        self.assertEqual(len(images), 3)
        for target, contents in images.items():
            with Image.open(io.BytesIO(contents)) as image:
                self.assertEqual(image.format, "JPEG")
                self.assertGreaterEqual(image.width, 700)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(contents)
        body = item.findtext("{" + CONTENT_NS + "}encoded")
        self.assertIn("<p><b>OpenAI изучила Firefox", body)
        self.assertNotIn("<b><b>", body)
        self.assertIn('href="' + DZEN_LINK + '"', body)
        self.assertIn("<figcaption>Таблица 1</figcaption>", body)
        self.assertRegex(body, r"table-01-[a-f0-9]{24}-part-001-of-001\.jpg")
        self.assertIn("<figcaption>Кадр</figcaption>", body)
        self.assertNotIn(".webp\" ", body)
        self.assertNotIn("<table", body)
        self.assertNotIn('src="../../', body)
        self.assertEqual(render(self.root, [self.row]), xml)
        exclusion = self.root / "data/dzen_rss_exclusions.json"
        exclusion.write_text(json.dumps({"schema_version": 1, "article_ids": [SLUG]}))
        xml, images = render_bundle(self.root, [self.row])
        self.assertEqual(self.items(xml), [])
        self.assertEqual(images, {})

    def test_draft_lead_and_nested_markup(self):
        from scripts.build_dzen_rss import draft_html
        blocks = [{"type":"lead","text":"Первый **абзац** и [ссылка](https://example.org)"},
                  {"type":"p","text":"**Обе модели в [ГигаЧате](https://giga.chat).**"},
                  {"type":"p","text":"[**жирный** и *курсив*](https://example.org)"},
                  {"type":"ul","items":["**70%** и *20%*"]}]
        body = draft_html(self.root, SLUG, blocks, {})
        self.assertIn("<p><b>Первый абзац и ", body)
        self.assertIn("<p><b>Обе модели в <a ", body)
        self.assertIn(">ГигаЧате</a>.</b></p>", body)
        self.assertIn("><b>жирный</b> и <i>курсив</i></a>", body)
        self.assertIn("<ul><li><b>70%</b> и <i>20%</i></li></ul>", body)

    def test_strikethrough_in_dzen_html_and_tables(self):
        from scripts.build_dzen_rss import draft_html
        from scripts.dzen_table_images import cell, wrap
        body = draft_html(self.root, SLUG, [
            {"type": "lead", "text": "~~Старое~~ новое"},
            {"type": "p", "text": "После этого ~~карета опять превратится в тыкву~~ обычный расход."},
        ], {})
        self.assertIn("<p><b><del>Старое</del> новое</b></p>", body)
        self.assertIn("<del>карета опять превратится в тыкву</del>", body)
        self.assertEqual(cell("~~Цена~~").runs, [("Цена", "normal", False, True)])
        self.assertTrue(wrap("~~Цена~~", 200)[0][0][0][3])

    def test_table_multipage_cache_and_changed_content(self):
        from scripts.dzen_table_images import table_images, layout, table_links
        from scripts.build_dzen_rss import draft_html
        from PIL import Image
        import io
        from unittest.mock import patch
        block = {"type":"table","headers":["Испытание","Результат"],
                 "align":["left","right"],
                 "rows":[["**Строка "+str(i)+"**","81,5%"] for i in range(65)]}
        files = table_images(self.root, SLUG, block, 1)
        self.assertGreater(len(files),1)
        plan=layout(block)
        self.assertEqual([r[0] for page,_ in plan[-1] for r in page],list(range(65)))
        for path,raw in files:
            with Image.open(io.BytesIO(raw)) as im:
                self.assertLessEqual(im.height,2400)
                self.assertGreaterEqual(im.width,1600)
                self.assertEqual(im.format,"JPEG")
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_bytes(raw)
        with patch("scripts.dzen_table_images.draw",side_effect=AssertionError("must reuse cache")):
            self.assertEqual(table_images(self.root,SLUG,block,1),files)
        self.assertEqual(table_images(self.root,SLUG,block,1,reuse=False),files)
        images={}
        body=draft_html(self.root,SLUG,[block],images)
        self.assertEqual(list(images.items()),files)
        self.assertIn("Таблица 1 — часть 1 из "+str(len(files)),body)
        changed={**block,"rows":[["**Новая строка**","[42](https://example.org)"]]}
        other=table_images(self.root,SLUG,changed,1)
        self.assertNotEqual(files[0][0],other[0][0])
        self.assertEqual(table_links(changed),["https://example.org"])
        self.assertIn('href="https://example.org"',draft_html(self.root,SLUG,[changed],{}))
        self.assertTrue(all(p.read_bytes()==raw for p,raw in files))
        with patch("scripts.build_dzen_rss.table_images",side_effect=OSError("test")):
            fallback=draft_html(self.root,SLUG,[changed],{})
            self.assertIn("Испытание: <b>Новая строка</b>",fallback)
        folder=self.root/"lab/dzen-rss-test"
        folder.mkdir(parents=True)
        (folder/"pilot.md").write_text(SOURCE)
        (folder/"index.html").write_text('<meta name="robots" content="noindex,nofollow,noarchive">')
        Image.new("RGB",(960,540),"blue").save(self.cover,"WEBP")
        self.settings.update(mode="draft",cutover_at_utc=PUB)
        self.save_config()
        xml,_=render_bundle(self.root,[self.row])
        self.assertEqual(len(self.items(xml)),1)
        self.assertNotIn("/lab/dzen-rss-test/",xml)

    def test_draft_bad_media_does_not_block_site_generation(self):
        self.settings.update(mode="draft", cutover_at_utc=PUB)
        self.save_config()
        xml, images = render_bundle(self.root, [self.row])
        self.assertEqual(self.items(xml), [])
        self.assertEqual(images, {})

    def test_cutover_cannot_be_active_without_timestamp(self):
        self.settings["mode"] = "active"
        self.save_config()
        with self.assertRaisesRegex(ValueError, "timestamp"):
            read_settings(self.root)
        self.settings["mode"] = "untrusted"
        self.save_config()
        with self.assertRaisesRegex(ValueError, "mode"):
            read_settings(self.root)

    def test_duplicate_site_id_not_exported_twice(self):
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            render(self.root, [self.row, self.row])

    def test_xml_cdata_and_editorial_html_are_safe(self):
        self.assertEqual(cdata("hello]]>world"), "<![CDATA[hello]]]]><![CDATA[>world]]>")
        self.source["article_markdown"] = SOURCE.replace(
            "проверенная редакционная", "<script>запуск</script> редакционная"
        )
        from scripts.site_rich_text import markdown_to_blocks
        self.source["paragraphs"] = markdown_to_blocks(self.source["article_markdown"])
        self.approved_path.write_text(json.dumps(self.source), encoding="utf-8")
        text = self.items(render(self.root, [self.row]))[0].findtext("{" + CONTENT_NS + "}encoded")
        self.assertIn("&lt;script&gt;", text)
        self.assertNotIn("<script>", text)
        self.assertIn('href="' + DZEN_LINK + '"', text)

    def test_missing_or_corrupted_source_is_never_exported(self):
        self.source["paragraphs"][0]["text"] = "ИЗМЕНЁННЫЙ ТЕКСТ"
        self.approved_path.write_text(json.dumps(self.source), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "differs"):
            render(self.root, [self.row])


if __name__ == "__main__":
    unittest.main()
