"""Regression: ChatGPT editor + cover from any chat, site-first safety."""
import datetime as dt
import json
from pathlib import Path
import tempfile
import unittest

from PIL import Image
from scripts.site_first_inbox import stage, validate_story, cover_info, published_markdown_matches
from scripts.site_rich_text import markdown_to_blocks
from scripts.publish_approved_article import approved_article

ID = "sample-chatgpt-editor-story-20261104"
UTC = dt.datetime(2026, 11, 4, 11, 15, 32, tzinfo=dt.timezone.utc)


class SiteFirstInboxTests(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.TemporaryDirectory()
        self.addCleanup(self.work.cleanup)
        self.root = Path(self.work.name)
        self.story_path = self.root / "editorial_inbox" / "stories" / (ID + ".json")
        self.cover_path = self.root / "editorial_inbox" / "covers" / (ID + ".webp")
        self.story_path.parent.mkdir(parents=True)
        self.cover_path.parent.mkdir(parents=True)
        self.story = {
            "schema_version": 1, "id": ID, "status": "editor_approved",
            "approved_by": "human_editor", "approved_at": "2026-11-04",
            "title": "Проверенная новость об ИИ — редакционный пример",
            "dzen_title": "Проверенная новость об ИИ — редакционный пример",
            "summary": "Проверенный материал со ссылкой на первоисточник и корректной датой.",
            "rubric": "news", "section": "НОВОСТИ ИИ",
            "source_url": "https://example.org/story/verified",
            "source_title": "Проверенный первоисточник",
            "threads_queue_id": ID, "x_queue_id": ID,
            "related_dzen_ids": [],
            "paragraphs": [
                {"type": "lead", "text": "Речь идёт о проверенной новости из первоисточника. " * 6},
                {"type": "p", "text": "Редактор подтверждает факты и сохраняет исходный заголовок. " * 6},
                {"type": "h2", "text": "Зачем это нужно"},
                {"type": "p", "text": "Только после обложки статья готовится к выпуску на сайт. " * 6},
            ],
        }
        (self.root / "news.json").write_text("[]\n", encoding="utf-8")
        self.save_story()

    def save_story(self):
        self.story_path.write_text(
            json.dumps(self.story, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )

    def save_cover(self, *, size=(960, 540), path=None):
        dest = path or self.cover_path
        # A decodable nontrivial image, not a file renamed to .webp.
        im = Image.effect_noise(size, 56).convert("RGB")
        im.save(dest, format="WEBP", quality=88)
        self.assertGreater(dest.stat().st_size, 15_000)

    def test_wide_chart_passes_release_preflight(self):
        from scripts.site_first_inbox import illustrations_info
        src = "illustrations/" + ID + "/wide.webp"
        path = self.root / "editorial_inbox" / src
        path.parent.mkdir(parents=True)
        Image.effect_noise((1133,310),50).convert("RGB").save(path, "WEBP", quality=80)
        found, missing = illustrations_info(self.root, ID, [{"type":"image","src":src,"alt":""}])
        self.assertEqual(len(found),1)
        self.assertEqual(missing,[])
        Image.effect_noise((1133,99),50).convert("RGB").save(path, "WEBP", quality=80)
        with self.assertRaisesRegex(ValueError,"dimensions"):
            illustrations_info(self.root, ID, [{"type":"image","src":src,"alt":""}])

    def test_dzen_link_policy_is_optional_strict_and_preserved(self):
        validate_story(self.root, ID, today=UTC.date())
        for bad in ("false", 0, None):
            self.story["dzen_external_links"] = bad
            self.save_story()
            with self.assertRaisesRegex(ValueError, "dzen_external_links"):
                validate_story(self.root, ID, today=UTC.date())
        self.story["dzen_external_links"] = False
        self.save_story()
        self.save_cover()
        staged = stage(self.root, ID, apply=True, now=UTC)
        self.assertIs(staged["dzen_external_links"], False)
        self.assertEqual(staged["paragraphs"], self.story["paragraphs"])
        self.assertIs(approved_article(self.root, ID)["dzen_external_links"], False)

    def test_optional_dzen_cta_preserved_outside_article_blocks(self):
        for bad in ("", None, 1, "a\nb", "*Подписывайтесь*", "https://example.org", "x" * 301):
            self.story["dzen_cta"] = bad
            self.save_story()
            with self.assertRaisesRegex(ValueError, "dzen_cta"):
                validate_story(self.root, ID, today=UTC.date())
        self.story["dzen_cta"] = "Подписывайтесь на «Хроники Пикирующего ИИ»."
        self.save_story()
        self.save_cover()
        staged = stage(self.root, ID, apply=True, now=UTC)
        self.assertEqual(staged["dzen_cta"], self.story["dzen_cta"])
        self.assertEqual(staged["paragraphs"], self.story["paragraphs"])
        from scripts.site_rich_text import render_blocks
        self.assertNotIn(staged["dzen_cta"], render_blocks(staged["paragraphs"]))
        self.assertEqual(approved_article(self.root, ID)["dzen_cta"], staged["dzen_cta"])

    def test_optional_vk_copy_reaches_approved_source_without_changing_article(self):
        self.story["vk_title"] = "🧬 Google ищет ПРИЧИНЫ БОЛЕЗНЕЙ"
        self.story["vk_summary"] = "ИИ исследует влияние вариантов ДНК на гены."
        self.save_story()
        self.save_cover()
        staged = stage(self.root, ID, apply=True, now=UTC)
        self.assertEqual(staged["vk_title"], self.story["vk_title"])
        self.assertEqual(staged["vk_summary"], self.story["vk_summary"])
        verified = approved_article(self.root, ID)
        self.assertEqual(verified["title"], self.story["title"])
        self.assertEqual(verified["summary"], self.story["summary"])
        self.assertEqual(verified["vk_title"], self.story["vk_title"])

    def test_vk_copy_is_optional_but_malformed_fields_are_rejected(self):
        validate_story(self.root, ID, today=UTC.date())
        for name, bad in (("vk_title", ""), ("vk_summary", "x" * 351),
                          ("vk_title", "TEXT\nSECOND LINE"),
                          ("vk_title", "<script>"), ("vk_summary", None)):
            with self.subTest(name=name, value=bad):
                self.story[name] = bad
                self.save_story()
                with self.assertRaisesRegex(ValueError, "VK editorial"):
                    validate_story(self.root, ID, today=UTC.date())
                self.story.pop(name)

    def test_vk_character_limits_are_checked_before_article_is_staged(self):
        # The same validator is called by the read-only editorial intake CI.
        self.story["vk_title"] = "З" * 200
        self.story["vk_summary"] = "Т" * 350
        self.save_story()
        validate_story(self.root, ID, today=UTC.date())
        self.story["vk_summary"] += "!"
        self.save_story()
        with self.assertRaisesRegex(ValueError, "Invalid optional VK editorial field: vk_summary"):
            validate_story(self.root, ID, today=UTC.date())
        self.story["vk_summary"] = "Т" * 350
        self.story["vk_title"] += "!"
        self.save_story()
        with self.assertRaisesRegex(ValueError, "Invalid optional VK editorial field: vk_title"):
            validate_story(self.root, ID, today=UTC.date())

    def test_editor_entity_choices_reach_approved_json_unchanged(self):
        self.story["companies"] = ["google"]
        self.story["products"] = ["gemini"]
        self.save_story()
        self.save_cover()
        staged = stage(self.root, ID, apply=True, now=UTC)
        self.assertEqual(staged["companies"], ["google"])
        self.assertEqual(staged["products"], ["gemini"])
        approved = approved_article(self.root, ID)
        self.assertEqual(approved["companies"], ["google"])
        self.assertEqual(approved["products"], ["gemini"])

    def test_product_fills_owner_and_unknown_key_fails_closed(self):
        self.story["companies"], self.story["products"] = [], ["grok"]
        self.save_story()
        selected = validate_story(self.root, ID, today=UTC.date())
        self.assertEqual(selected["products"], ["grok"])
        self.save_cover()
        staged = stage(self.root, ID, apply=False, now=UTC)
        self.assertEqual(staged["companies"], ["xai"])
        self.assertEqual(staged["products"], ["grok"])
        self.story["products"] = ["invented-agent"]
        self.save_story()
        with self.assertRaisesRegex(ValueError, "Unknown"):
            validate_story(self.root, ID, today=UTC.date())

    def test_stage_accepts_six_companies_after_product_owner_expansion(self):
        self.story["companies"] = ["openai", "microsoft", "amazon"]
        self.story["products"] = ["grok", "claude", "gemini"]
        self.save_story()
        self.save_cover()
        staged = stage(self.root, ID, apply=True, now=UTC)
        self.assertEqual(len(staged["companies"]), 6)
        self.assertEqual(approved_article(self.root, ID)["companies"], staged["companies"])

    def test_empty_entity_arrays_and_legacy_missing_fields_are_valid(self):
        self.story["companies"], self.story["products"] = [], []
        self.save_story()
        validate_story(self.root, ID, today=UTC.date())
        self.story.pop("companies")
        self.story.pop("products")
        self.save_story()
        validate_story(self.root, ID, today=UTC.date())

    def test_priority_queue_and_fixed_time_are_distinct_validated_modes(self):
        self.story["site_queue"] = "priority"
        self.save_story()
        self.assertEqual(validate_story(self.root, ID, today=UTC.date())["site_queue"],
                         "priority")
        self.save_cover()
        staged = stage(self.root, ID, apply=False, now=UTC)
        self.assertEqual(staged["site_release_mode"], "priority")
        self.story["site_publish_at"] = "2026-11-06T16:30:00+05:00"
        self.save_story()
        with self.assertRaisesRegex(ValueError, "either site_publish_at or site_queue"):
            validate_story(self.root, ID, today=UTC.date())
        self.story.pop("site_queue")
        self.save_story()
        self.assertEqual(stage(self.root, ID, apply=False, now=UTC)["site_release_mode"],
                         "timed")
        self.story.pop("site_publish_at")
        self.story["site_queue"] = "fastest"
        self.save_story()
        with self.assertRaisesRegex(ValueError, "site_queue"):
            validate_story(self.root, ID, today=UTC.date())
        self.story.pop("site_queue")
        self.save_story()
        self.assertEqual(stage(self.root, ID, apply=False, now=UTC)["site_release_mode"],
                         "standard")

    def test_priority_release_mode_survives_staging_to_approved_json(self):
        self.story["site_queue"] = "priority"
        self.save_story()
        self.save_cover()
        staged = stage(self.root, ID, apply=True, now=UTC)
        self.assertEqual(staged["site_release_mode"], "priority")
        self.assertEqual(approved_article(self.root, ID)["site_release_mode"], "priority")

    def test_no_cover_leaves_site_unchanged(self):
        self.assertIsNone(stage(self.root, ID, apply=True, now=UTC))
        self.assertFalse((self.root / "content").exists())
        self.assertFalse((self.root / "assets").exists())

    def test_real_cover_and_text_create_approved_site_source_only(self):
        self.save_cover()
        preview = stage(self.root, ID, apply=False, now=UTC)
        self.assertEqual(preview["published_at_utc"], "2026-11-04T11:15:32Z")
        self.assertEqual(preview["published"], "2026-11-04")
        self.assertFalse((self.root / "content").exists())
        stage(self.root, ID, apply=True, now=UTC)
        approved = approved_article(self.root, ID)
        self.assertEqual(approved["title"], self.story["dzen_title"])
        self.assertEqual(approved["published_at_utc"], "2026-11-04T11:15:32Z")
        self.assertTrue((self.root / approved["cover"]).exists())
        self.assertFalse((self.root / "articles").exists(), "Stage cannot publish a site page")
        self.assertNotIn("dzen_id", approved)
        self.assertNotIn("dzen_url", approved)
        with self.assertRaisesRegex(ValueError, "Already staged"):
            stage(self.root, ID, apply=True, now=UTC)

    def test_editor_rich_formatting_survives_inbox_to_site_html(self):
        self.story["paragraphs"] = [
            {"type": "lead", "text": "Первый абзац с **жирным** словом и *курсивом*. " * 5},
            {"type": "p", "text": "Подробности в [первоисточнике](https://example.org/story/verified). " * 4},
            {"type": "h2", "text": "Что произошло"},
            {"type": "ul", "items": ["**Первое:** результат исследования", "Второе: практика"]},
            {"type": "ol", "items": ["Редактор", "Художник", "Сайт", "Дзен"]},
            {"type": "quote", "text": "Подтверждённое *заявление* для читателей.",
             "attribution": "Автор исследования"},
        ]
        self.save_story()
        self.save_cover()
        staged = stage(self.root, ID, apply=True, now=UTC)
        from scripts.publish_approved_article import render_article
        html = render_article(staged)
        self.assertIn("<strong>жирным</strong>", html)
        self.assertIn("<em>курсивом</em>", html)
        self.assertIn('<ul class="editorial-list"><li><strong>Первое:</strong>', html)
        self.assertIn('<ol class="editorial-list"><li>Редактор</li>', html)
        self.assertIn('<blockquote class="editorial-quote">', html)
        self.assertIn('href="https://example.org/story/verified"', html)
        self.assertEqual(staged["paragraphs"], self.story["paragraphs"])

    def test_verbatim_markdown_is_only_source_and_survives_exactly(self):
        original = (
            "GPT-6 Astra **разработала гаджет**, а авторы проверили "
            "результат на настоящем оборудовании. " * 5
            + "\n\n## Что сделали инженеры\n\n"
            + "Основной [первоисточник](https://example.org/story/verified) "
            "описывает шаги исследования и производственные ограничения. " * 3
            + "\n\n- Первый результат\n- **Второй результат**\n\n"
            + "> Это *реальная* проверка результатов.\n> — Представитель команды\n\n"
            + "1. Сначала публикация на сайте\n2. Затем публикация в Дзене"
        )
        self.story.pop("paragraphs")
        self.story["article_markdown"] = original
        self.save_story()
        self.save_cover()
        staged = stage(self.root, ID, apply=True, now=UTC)
        self.assertEqual(staged["article_markdown"], original)
        self.assertEqual([b["type"] for b in staged["paragraphs"]],
                         ["lead", "h2", "p", "ul", "quote", "ol"])
        from scripts.publish_approved_article import render_article
        page = render_article(staged)
        self.assertIn("<strong>разработала гаджет</strong>", page)
        self.assertIn("<h2>Что сделали инженеры</h2>", page)
        self.assertIn('<ul class="editorial-list">', page)
        self.assertIn('<ol class="editorial-list">', page)
        self.assertIn('<blockquote class="editorial-quote">', page)
        self.assertIn('href="https://example.org/story/verified"', page)
        src = self.root / "content" / "approved" / (ID + ".json")
        tampered = json.loads(src.read_text(encoding="utf-8"))
        tampered["paragraphs"][0]["text"] = "Вместо оригинального текста"
        src.write_text(json.dumps(tampered, ensure_ascii=False), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "differ"):
            approved_article(self.root, ID)

    def test_optional_editor_topics_are_preserved_and_unknown_keys_rejected(self):
        self.story["topics"] = ["agents", "engineering"]
        self.save_story()
        self.assertEqual(
            validate_story(self.root, ID, today=dt.date(2026, 11, 4))["topics"],
            ["agents", "engineering"],
        )
        self.save_cover()
        approved = stage(self.root, ID, now=UTC, apply=False)
        self.assertEqual(approved["topics"], ["agents", "engineering"])
        self.story["topics"] = ["ai-agent-infrastructure-surprise"]
        self.save_story()
        with self.assertRaisesRegex(ValueError, "Unknown topic"):
            validate_story(self.root, ID, today=dt.date(2026, 11, 4))
        self.story.pop("topics")
        self.save_story()
        automatic = stage(self.root, ID, now=UTC, apply=False)
        self.assertIsInstance(automatic["topics"], list)

    def test_overflow_topics_are_capped_in_priority_order_without_rewriting_story(self):
        self.story["topics"] = ["agents", "safety", "cybersecurity", "models"]
        self.save_story()
        source = self.story_path.read_bytes()
        self.save_cover()
        selected = ["agents", "safety", "cybersecurity"]
        self.assertEqual(validate_story(self.root, ID, today=UTC.date())["topics"], selected)
        self.assertEqual(stage(self.root, ID, now=UTC, apply=False)["topics"], selected)
        self.assertEqual(self.story_path.read_bytes(), source)
        from scripts.site_topics import validate_topics
        with self.assertRaisesRegex(ValueError, "at most three"):
            validate_topics(self.story["topics"])

    def test_overflow_topics_never_hide_invalid_tail(self):
        for tail, error in (("unknown-topic", "Unknown topic"),
                            ("agents", "Repeated topic"),
                            (None, "Unknown topic")):
            with self.subTest(tail=tail):
                self.story["topics"] = ["agents", "safety", "models", tail]
                self.save_story()
                with self.assertRaisesRegex(ValueError, error):
                    validate_story(self.root, ID, today=UTC.date())

    def test_optional_schedule_must_have_explicit_ekaterinburg_offset(self):
        self.story["site_publish_at"] = "2026-11-06T14:00:00+05:00"
        self.save_story()
        self.assertEqual(
            validate_story(self.root, ID, today=dt.date(2026, 11, 4))["site_publish_at"],
            "2026-11-06T14:00:00+05:00",
        )
        self.save_cover()
        approved = stage(self.root, ID, now=UTC, apply=False)
        self.assertNotIn("site_publish_at", approved)
        for wrong in ("2026-11-06T14:00:00", "2026-11-06T14:00:00Z",
                      "2026-11-06T14:00:00+03:00", "next Tuesday"):
            with self.subTest(wrong=wrong):
                self.story["site_publish_at"] = wrong
                self.save_story()
                with self.assertRaises(ValueError):
                    validate_story(self.root, ID, today=dt.date(2026, 11, 4))

    def test_reject_duplicate_markdown_and_manual_blocks(self):
        self.story["article_markdown"] = "Текст настоящей статьи для сайта. " * 20
        self.save_story()
        with self.assertRaisesRegex(ValueError, "either"):
            validate_story(self.root, ID, today=dt.date(2026, 11, 4))

    def test_audit_accepts_real_published_inbox_but_detects_tampering(self):
        self.save_cover()
        stage(self.root, ID, apply=True, now=UTC)
        page = self.root / "articles" / ID / "index.html"
        page.parent.mkdir(parents=True)
        page.write_text("approved rendered page", encoding="utf-8")
        (self.root / "news.json").write_text(json.dumps([{
            "id": ID, "title": self.story["title"],
            "source_url": self.story["source_url"]
        }]), encoding="utf-8")
        # Archived input artwork is not required in main after release.
        self.cover_path.unlink()
        self.assertEqual(validate_story(self.root, ID, today=dt.date(2026, 11, 4),
                                        allow_published=True)["id"], ID)
        with self.assertRaisesRegex(ValueError, "already published"):
            validate_story(self.root, ID, today=dt.date(2026, 11, 4))
        self.story["paragraphs"][1]["text"] = "Подменённый опубликованный текст"
        self.save_story()
        with self.assertRaisesRegex(ValueError, "differ"):
            validate_story(self.root, ID, today=dt.date(2026, 11, 4),
                           allow_published=True)

    def test_published_audit_allows_only_additive_local_illustrations(self):
        original = "\n\n".join(p["text"].strip() for p in self.story["paragraphs"])
        self.story.pop("paragraphs")
        self.story["article_markdown"] = original
        self.save_story()
        self.save_cover()
        approved = stage(self.root, ID, apply=True, now=UTC)
        page = self.root / "articles" / ID / "index.html"
        page.parent.mkdir(parents=True)
        page.write_text("approved rendered page", encoding="utf-8")
        (self.root / "news.json").write_text(json.dumps([{
            "id": ID, "title": self.story["title"], "source_url": self.story["source_url"]
        }]), encoding="utf-8")
        image = "![Added illustration](illustrations/" + ID + "/one.webp)"
        asset = self.root / "assets/editorial/inline" / ID / "one.webp"
        asset.parent.mkdir(parents=True)
        self.save_cover(path=asset)
        first, rest = original.split("\n\n", 1)
        illustrated = first + "\n\n" + image + "\n\n" + rest
        approved["article_markdown"] = illustrated
        approved["paragraphs"] = markdown_to_blocks(illustrated)
        path = self.root / "content/approved" / (ID + ".json")
        path.write_text(json.dumps(approved), encoding="utf-8")
        self.assertEqual(validate_story(self.root, ID, today=UTC.date(),
                                        allow_published=True)["id"], ID)
        # The read-only exception does not allow missing images or body edits.
        asset.unlink()
        with self.assertRaisesRegex(ValueError, "Missing approved local illustration"):
            validate_story(self.root, ID, today=UTC.date(), allow_published=True)
        self.save_cover(path=asset)
        changed = illustrated.replace(first, first + " Changed claim.", 1)
        approved["article_markdown"] = changed
        approved["paragraphs"] = markdown_to_blocks(changed)
        path.write_text(json.dumps(approved), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Markdown differs"):
            validate_story(self.root, ID, today=UTC.date(), allow_published=True)

    def test_historical_markdown_additions_cannot_remove_or_change_original_blocks(self):
        existing = "![Original](illustrations/" + ID + "/old.webp)"
        extra = "![Extra](illustrations/" + ID + "/new.webp)"
        original = "Original first.\n\n" + existing + "\n\nOriginal last."
        self.assertTrue(published_markdown_matches(original,
                        original + "\n\n" + extra, ID))
        for bad in (original.replace(existing, extra),
                    original.replace("Original last.", "Rewritten."),
                    original + "\n\n![Extra](illustrations/another-story/new.webp)",
                    original + "\n\nAnother paragraph."):
            self.assertFalse(published_markdown_matches(original, bad, ID))

    def test_refuse_unapproved_or_tampered_editorial_article(self):
        self.save_cover()
        for field, new_value in (
            ("status", "draft"),
            ("approved_by", "llm"),
            ("dzen_title", "Другой заголовок"),
            ("source_url", "http://untrusted.example/test"),
            ("source_url", "https://user:pass@example.org/"),
            ("id", "other-story"),
        ):
            with self.subTest(field=field, value=new_value):
                original = self.story[field]
                self.story[field] = new_value
                self.save_story()
                with self.assertRaises(ValueError):
                    stage(self.root, ID, apply=True, now=UTC)
                self.story[field] = original
        self.story["published_at_utc"] = "2026-10-01T00:00:00Z"
        self.save_story()
        with self.assertRaisesRegex(ValueError, "forbidden"):
            stage(self.root, ID, apply=True, now=UTC)

    def test_stable_id_prevents_wrong_cover_association(self):
        self.save_cover(path=self.root / "editorial_inbox" / "covers" / "another-story.webp")
        self.assertIsNone(cover_info(self.root, ID))
        self.assertIsNone(stage(self.root, ID, now=UTC))
        self.save_cover()
        (self.root / "editorial_inbox" / "covers" / (ID + ".png")).write_bytes(b"fake")
        with self.assertRaisesRegex(ValueError, "Ambiguous"):
            stage(self.root, ID, apply=True, now=UTC)

    def test_reject_fake_image_wrong_aspect_or_incomplete_text(self):
        self.cover_path.write_bytes(b"RIFF" + b"?" * 30000)
        with self.assertRaisesRegex(ValueError, "decoded"):
            stage(self.root, ID, apply=True, now=UTC)
        self.save_cover(size=(900, 900))
        with self.assertRaisesRegex(ValueError, "16:9"):
            stage(self.root, ID, apply=True, now=UTC)
        self.save_cover()
        self.story["paragraphs"] = [{"type": "lead", "text": "Слишком коротко."}]
        self.save_story()
        with self.assertRaisesRegex(ValueError, "at least two"):
            stage(self.root, ID, apply=True, now=UTC)

    def test_distinct_articles_may_share_the_same_primary_source(self):
        self.save_cover()
        (self.root / "news.json").write_text(
            json.dumps([{
                "id": "different-id", "url": "articles/different-id/",
                "title": "Другая статья", "source_url": self.story["source_url"],
            }]), encoding="utf-8"
        )
        # One large press release can support multiple distinct news articles.
        validate_story(self.root, ID, today=UTC.date())
        staged = stage(self.root, ID, apply=True, now=UTC)
        self.assertEqual(staged["source_url"], self.story["source_url"])

    def test_identical_title_is_still_rejected(self):
        self.save_cover()
        (self.root / "news.json").write_text(
            json.dumps([{
                "id": "different-id", "url": "articles/different-id/",
                "title": self.story["title"].upper(),
                "source_url": "https://different.example.org/another-source",
            }]), encoding="utf-8"
        )
        with self.assertRaisesRegex(ValueError, "duplicate article title"):
            stage(self.root, ID, apply=True, now=UTC)

    def test_no_future_approval(self):
        self.save_cover()
        self.story["approved_at"] = "2026-11-05"
        self.save_story()
        with self.assertRaisesRegex(ValueError, "future"):
            validate_story(self.root, ID, today=dt.date(2026, 11, 4))


if __name__ == "__main__":
    unittest.main()
