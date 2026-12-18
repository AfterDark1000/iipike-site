import datetime as dt
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from scripts import rss_media_retention as r

NOW = dt.datetime(2026, 11, 30, tzinfo=dt.timezone.utc)
OLD = "2026-10-01T00:00:00Z"

class RetentionTests(unittest.TestCase):
    def test_only_verified_old_unreferenced_derivatives_are_eligible(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rows, proof = [], []
            def write(rel, body):
                p = root / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(body)
                return p
            def item(slug, platform="vk", confirmed=True, date=OLD):
                original = "assets/editorial/" + slug + ".webp"
                rel = "assets/vk/" + slug + ".jpg" if platform == "vk" else "assets/dzen/" + slug + "/cover.jpg"
                rows.append({"id":slug, "url":"articles/"+slug+"/", "cover":original})
                write(original, b"original")
                write("articles/"+slug+"/index.html", b"<html>article</html>")
                p = write(rel, b"jpeg")
                if confirmed:
                    proof.append({"path":rel,"sha256":hashlib.sha256(b"jpeg").hexdigest(),
                        "confirmed_at_utc":date,"publication_url":"https://vk.com/wall-1_1" if platform=="vk" else "https://dzen.ru/a/test",
                        "platform_image_url":"https://sun1.userapi.com/photo.jpg" if platform=="vk" else "https://avatars.dzeninfra.ru/photo.jpg",
                        "evidence":"owner_verified_independent_platform_copy"})
                return p
            active = item("active-story")
            old = item("old-story")
            dzen = item("dzen-story","dzen")
            unknown = item("unknown-story",confirmed=False)
            recent = item("recent-story",date="2026-11-29T00:00:00Z")
            exact_week = item("exact-week-story", date="2026-11-23T00:00:00Z")
            under_week = item("under-week-story", date="2026-11-23T00:00:01Z")
            changed = item("changed-story")
            changed.write_bytes(b"other jpeg")
            missing = item("missing-story")
            (root/"assets/editorial/missing-story.webp").unlink()
            referenced = item("referenced-story")
            write("archive.html", str(referenced.relative_to(root)).encode())
            pinned = item(r.VK_PROBE_IDS[0])
            write("news.json",json.dumps(rows).encode())
            write(str(r.MANIFEST),json.dumps({"schema_version":1,"items":proof}).encode())
            write("dzen-rss.xml",b"dzen")
            write("vk-rss.xml",b"vk")
            with patch.object(r.build_dzen_rss,"render_bundle",return_value=("dzen",{})), \
                 patch.object(r.build_vk_rss,"render",return_value=("vk",{active:b"jpeg"})):
                report = r.plan(root,now=NOW)
                self.assertEqual(report["eligible"],sorted([str(old.relative_to(root)),str(dzen.relative_to(root)),str(exact_week.relative_to(root))]))
                self.assertEqual(report["active_or_pinned"],2)
                self.assertEqual(report["unconfirmed"],1)
                self.assertEqual(report["retained"],5)
                self.assertEqual(report["eligible_bytes"],12)
                self.assertTrue(all(p.exists() for p in [active,old,dzen,unknown,recent,exact_week,under_week,changed,missing,referenced,pinned]))
                write("vk-rss.xml",b"stale")
                with self.assertRaisesRegex(ValueError,"Stale RSS"):
                    r.plan(root,now=NOW)

    def test_unsafe_paths_and_source_urls_cannot_be_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            p=root/r.MANIFEST
            p.parent.mkdir()
            row={"path":"assets/editorial/original.jpg","sha256":"a"*64,
                 "confirmed_at_utc":OLD,"publication_url":"https://vk.com/wall-1_1",
                 "platform_image_url":"https://sun1.userapi.com/photo.jpg",
                 "evidence":"owner_verified_independent_platform_copy"}
            def validate():
                p.write_text(json.dumps({"schema_version":1,"items":[row]}))
                return r.confirmations(root)
            with self.assertRaises(ValueError):validate()
            row["path"]="assets/vk/story.jpg"
            row["platform_image_url"]="https://iipike.ru/assets/vk/story.jpg"
            with self.assertRaises(ValueError):validate()
            row["platform_image_url"]="https://userapi.com.evil.example/photo.jpg"
            with self.assertRaises(ValueError):validate()
            row["platform_image_url"]="https://sun1.userapi.com/photo.jpg"
            self.assertEqual(len(validate()),1)

    def test_external_automatic_evidence_accepts_only_expected_platform_cdn(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            p=root/r.MANIFEST
            p.parent.mkdir()
            p.write_text(json.dumps({"schema_version":1,"items":[]}))
            ext=root/"external.json"
            row={"path":"assets/vk/story.jpg","sha256":"a"*64,
                 "confirmed_at_utc":OLD,"publication_url":"https://vk.com/wall-242308928_1",
                 "platform_image_url":"https://sun1.userapi.com/photo.jpg",
                 "evidence":"automatic_verified_platform_copy"}
            def validate():
                ext.write_text(json.dumps({"schema_version":1,"items":[row]}))
                return r.confirmations(root,external=ext)
            self.assertEqual(len(validate()),1)
            row["publication_url"]="https://vk.com/wall-1_1"
            with self.assertRaises(ValueError):validate()
            row.update(path="assets/dzen/story/cover.jpg",publication_url="https://dzen.ru/a/abcdefghijklmnop",
                       platform_image_url="https://avatars.dzeninfra.ru/get-zen_doc/123/abc/scale_1200")
            self.assertEqual(len(validate()),1)
            row["platform_image_url"]+="?url=https://iipike.ru/image.jpg"
            with self.assertRaises(ValueError):validate()
