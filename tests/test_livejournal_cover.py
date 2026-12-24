import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from scripts.livejournal_cover import prepare_cover, verify, jpeg_bytes

JPEG = b"\xff\xd8\xfffake\xff\xd9"


class CoverTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.web = self.root / "web"
        self.web.mkdir()
        self.row = {"id": "a", "cover": "assets/editorial/a.webp"}
        source = self.root / self.row["cover"]
        source.parent.mkdir(parents=True)
        source.write_bytes(b"source")
        self.fields = {"event": '<p><img src="https://iipike.ru/assets/editorial/a.webp" alt="A"></p><p>Lead</p><lj-cut text="Read"><p>Body</p></lj-cut>'}
        self.converter = patch("scripts.livejournal_cover.convert", side_effect=lambda src, dst: dst.write_bytes(JPEG)).start()
        self.verify = patch("scripts.livejournal_cover.verify").start()
        self.addCleanup(patch.stopall)

    def run_cover(self):
        return prepare_cover(self.root, self.row, self.fields, directory=self.web)

    def test_preserves_body_and_uses_immutable_jpeg(self):
        adjusted, url = self.run_cover()
        self.assertTrue(url.startswith("https://lj-img.iipike.ru/a-"))
        self.assertEqual(adjusted["event"], self.fields["event"].replace("https://iipike.ru/assets/editorial/a.webp", url, 1))
        output = self.web / url.rsplit("/", 1)[1]
        self.assertEqual(output.read_bytes(), JPEG)
        self.assertEqual(output.stat().st_mode & 0o777, 0o644)
        self.verify.assert_called_once_with(url, JPEG)

    def test_existing_same_bytes_reused_and_reverified(self):
        _, url = self.run_cover()
        same = self.web / url.rsplit("/", 1)[1]
        stamp = same.stat().st_ino
        self.assertEqual(self.run_cover()[1], url)
        self.assertEqual(same.stat().st_ino, stamp)
        self.assertEqual(self.verify.call_count, 2)

    def test_existing_conflict_not_overwritten(self):
        _, url = self.run_cover()
        same = self.web / url.rsplit("/", 1)[1]
        same.write_bytes(b"conflict")
        with self.assertRaises(ValueError):
            self.run_cover()
        self.assertEqual(same.read_bytes(), b"conflict")

    def test_invalid_conversion_stops_before_verify(self):
        self.converter.side_effect = lambda src, dst: dst.write_bytes(b"bad")
        with self.assertRaises(ValueError):
            self.run_cover()
        self.verify.assert_not_called()
        self.assertEqual(list(self.web.iterdir()), [])

    def test_network_failure_stops_delivery(self):
        self.verify.side_effect = ValueError("bad response")
        with self.assertRaises(ValueError):
            self.run_cover()
        self.assertNotIn("lj-img", self.fields["event"])

    def test_invalid_lead_rejected(self):
        self.fields["event"] = "<p>Missing cover</p>"
        with self.assertRaises(ValueError):
            self.run_cover()
        self.converter.assert_not_called()

    def test_traversal_rejected(self):
        self.row["cover"] = "../secret"
        with self.assertRaises(ValueError):
            self.run_cover()
        self.converter.assert_not_called()


class VerifyTests(unittest.TestCase):
    @patch("scripts.livejournal_cover.subprocess.run")
    def test_requires_mime_status_and_exact_bytes(self, run):
        from types import SimpleNamespace
        for body in (JPEG+b"\n200\nimage/jpeg",):
            run.return_value = SimpleNamespace(returncode=0, stdout=body)
            verify("https://lj-img.iipike.ru/a.jpg", JPEG)
        for body in (JPEG+b"\n200\ntext/html", JPEG+b"\n301\nimage/jpeg", b"other\n200\nimage/jpeg"):
            run.return_value = SimpleNamespace(returncode=0, stdout=body)
            with self.assertRaises(ValueError):
                verify("https://lj-img.iipike.ru/a.jpg", JPEG)
