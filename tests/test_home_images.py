import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from PIL import Image
from scripts.home_images import plan_home_images, enabled, is_home_derivative

class HomeImagesTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.rel = "assets/editorial/sample.webp"
        self.source = self.root / self.rel
        self.source.parent.mkdir(parents=True)
        Image.effect_noise((1600,900), 40).convert("RGB").save(self.source,"WEBP",quality=90)
        self.raw = self.source.read_bytes()
        self.rows = [{"cover":self.rel}]
        self.html = ('<div class="home-feature-image"><img src="'+self.rel+'" width="1672" height="941" loading="lazy" alt="Обложка"></div>'
                     '<a class="home-site-post"><img src="'+self.rel+'" alt="Малая" loading="lazy"></a>')
    def test_disabled_exact_no_io(self):
        self.assertFalse(enabled(self.root))
        self.assertEqual(plan_home_images(self.root,self.html,self.rows),(self.html,{}))
    def test_pure_plan_cache_and_real_dimensions(self):
        result, files = plan_home_images(self.root,self.html,self.rows,generate=True,force=True)
        self.assertIn('width="480" height="270"',result)
        self.assertIn('width="160" height="90"',result)
        self.assertEqual(result.count('fetchpriority="high"'),1)
        self.assertIn('sizes="(max-width: 700px) 110px',result)
        self.assertTrue(files)
        for path,data in files.items():
            self.assertTrue(is_home_derivative(path.relative_to(self.root)))
            self.assertFalse(path.exists())
            self.assertIn(hashlib.sha256(self.raw).hexdigest(),path.name)
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_bytes(data)
        self.assertEqual(plan_home_images(self.root,self.html,self.rows,force=True),(result,{}))
        self.assertEqual(self.source.read_bytes(),self.raw)
        self.assertEqual(plan_home_images(self.root,self.html,self.rows,force=False),(self.html,{}))
    def test_missing_and_corrupt_source_falls_back(self):
        self.assertEqual(plan_home_images(self.root,self.html,self.rows,force=True),(self.html,{}))
        self.source.write_bytes(b"bad")
        self.assertEqual(plan_home_images(self.root,self.html,self.rows,generate=True,force=True),(self.html,{}))
    def test_never_touch_unapproved_paths(self):
        self.assertEqual(plan_home_images(self.root,self.html,[],generate=True,force=True),(self.html,{}))
    def test_strict_config_and_rollback(self):
        p=self.root/"data/home_images.json"
        p.parent.mkdir()
        for v,expected in [(True,True),(False,False),("true",False)]:
            p.write_text(json.dumps({"schema_version":1,"enabled":v}))
            self.assertEqual(enabled(self.root),expected)
    def test_tiny_image_never_upscaled(self):
        Image.new("RGB",(100,56)).save(self.source,"WEBP")
        result,files=plan_home_images(self.root,self.html,self.rows,generate=True,force=True)
        self.assertEqual(len(files),1)
        self.assertEqual(result.count('width="100" height="56"'),2)


    def test_publisher_enabled_and_encoder_failure_keep_every_other_output(self):
        from unittest.mock import patch
        from scripts.publish_approved_article import publish
        from scripts.site_home import START, END, FOCUS_START, FOCUS_END, update_home
        from scripts.home_images import verify_new_derivatives
        root = self.root
        (root / "news.json").write_text("[]")
        (root / "feed.xml").write_text("<rss><channel></channel></rss>")
        (root / "index.html").write_text(START+END+FOCUS_START+FOCUS_END)
        doc = {
            "slug":"home-image-smoke", "status":"approved", "rubric":"news",
            "approved_by":"editor", "approved_at":"2026-12-07",
            "title":"Проверка выпуска с миниатюрой",
            "summary":"Обычная проверенная новость для тестового сайта.",
            "published":"2026-12-07", "published_at_utc":"2026-12-07T06:00:00Z",
            "section":"НОВОСТИ ИИ", "source_url":"https://example.org/source",
            "source_title":"Источник", "cover":self.rel,
            "paragraphs":[{"type":"lead","text":"Проверенный факт. "*10},
                          {"type":"p","text":"Дополнительные подробности. "*10},
                          {"type":"h2","text":"Как это работает"}],
        }
        source = root / "content/approved/home-image-smoke.json"
        source.parent.mkdir(parents=True)
        source.write_text(json.dumps(doc,ensure_ascii=False))
        config = root / "data/home_images.json"
        config.parent.mkdir(parents=True)
        config.write_text('{"schema_version":1,"enabled":false}')
        before = publish(root,doc["slug"],apply=False)
        config.write_text('{"schema_version":1,"enabled":true}')
        after = publish(root,doc["slug"],apply=False)
        home = root/"index.html"
        derivatives = {p:raw for p,raw in after.items() if is_home_derivative(p.relative_to(root))}
        self.assertEqual(len(derivatives),3)
        self.assertIn('fetchpriority="high"',after[home])
        self.assertEqual({p:raw for p,raw in after.items() if p!=home and p not in derivatives},
                         {p:raw for p,raw in before.items() if p!=home})
        self.assertTrue(all(not p.exists() for p in derivatives))
        with patch("scripts.home_images.variants_for",side_effect=RuntimeError("simulated encoder failure")):
            self.assertEqual(publish(root,doc["slug"],apply=False),before)
        publish(root,doc["slug"],apply=True)
        self.assertEqual(self.source.read_bytes(),self.raw)
        self.assertEqual(home.read_text(),after[home])
        records = json.loads((root/"news.json").read_text())
        self.assertEqual(update_home(home.read_text(),records,root=root),home.read_text())
        self.assertEqual(records[0]["cover"],self.rel)
        paths = [p.relative_to(root).as_posix() for p in derivatives]
        verify_new_derivatives(root,paths)
        bad = next(iter(derivatives))
        bad.write_bytes(b"corrupt")
        with self.assertRaises(ValueError):
            verify_new_derivatives(root,paths)
