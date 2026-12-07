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
