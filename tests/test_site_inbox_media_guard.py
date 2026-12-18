import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from scripts.site_inbox_media_guard import confirmed_inbox_deletions, git

SID = "guard-fixture"
COVER = f"editorial_inbox/covers/{SID}.webp"
INLINE = f"editorial_inbox/illustrations/{SID}/image.webp"
PUBLIC_COVER = f"assets/editorial/{SID}.webp"
PUBLIC_INLINE = f"assets/editorial/inline/{SID}/image.webp"


class InboxMediaGuardTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        previous = Path.cwd()
        os.chdir(folder.name)
        self.addCleanup(os.chdir, previous)
        subprocess.run(["git", "init", "-q"], check=True)
        for name, body in ((COVER, b"cover"), (INLINE, b"illustration"),
                           (PUBLIC_COVER, b"cover"), (PUBLIC_INLINE, b"illustration")):
            self.write(name, body)
        self.write("news.json", json.dumps([{"id": SID}]).encode())
        self.write(f"articles/{SID}/index.html", b"published page")
        self.write(f"content/approved/{SID}.json", b"{}")
        self.write(f"editorial_inbox/stories/{SID}.json",
                   json.dumps({"article_markdown": f"![A](illustrations/{SID}/image.webp)"}).encode())
        self.base = self.commit()

    def write(self, path, value):
        dest = Path(path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(value)

    def commit(self):
        subprocess.run(["git", "add", "-A"], check=True)
        subprocess.run(["git", "-c", "user.name=test", "-c", "user.email=test@example.invalid",
                        "commit", "-qm", "fixture"], check=True)
        return git("rev-parse", "HEAD").strip()

    def delete(self):
        Path(COVER).unlink()
        Path(INLINE).unlink()

    def check(self, head, intake=None):
        changed = git("diff", "--name-only", self.base, head).splitlines()
        return confirmed_inbox_deletions(self.base, head, intake or self.base, changed)

    def test_identical_public_and_intake_copies_with_logical_markdown(self):
        self.delete()
        self.assertEqual(self.check(self.commit()), {COVER, INLINE})

    def test_rejects_inbox_modification(self):
        self.write(COVER, b"new")
        with self.assertRaisesRegex(ValueError, "not a regular-file deletion"):
            self.check(self.commit())

    def test_rejects_inbox_addition(self):
        self.write(f"editorial_inbox/covers/new.webp", b"new")
        with self.assertRaisesRegex(ValueError, "not a regular-file deletion"):
            self.check(self.commit())

    def test_rejects_changed_public_counterpart(self):
        self.delete()
        self.write(PUBLIC_COVER, b"changed")
        with self.assertRaisesRegex(ValueError, "Public media"):
            self.check(self.commit())

    def test_rejects_deleted_public_counterpart(self):
        self.delete()
        Path(PUBLIC_INLINE).unlink()
        with self.assertRaisesRegex(ValueError, "Public media"):
            self.check(self.commit())

    def test_rejects_missing_intake_copy(self):
        self.delete()
        head = self.commit()
        with self.assertRaisesRegex(ValueError, "intake copy"):
            self.check(head, intake=head)

    def test_rejects_missing_publication(self):
        self.delete()
        self.write("news.json", b"[]")
        with self.assertRaisesRegex(ValueError, "published article"):
            self.check(self.commit())

    def test_rejects_reference_in_feed(self):
        self.delete()
        self.write("feed.xml", f'<img src="https://iipike.ru/{COVER}"/>'.encode())
        with self.assertRaisesRegex(ValueError, "referenced"):
            self.check(self.commit())

    def test_rejects_relative_link_in_inbox_documentation(self):
        self.delete()
        self.write("editorial_inbox/README.md", f"![A](illustrations/{SID}/image.webp)".encode())
        with self.assertRaisesRegex(ValueError, "referenced"):
            self.check(self.commit())

    def test_rejects_actual_relative_link_in_story_json(self):
        self.delete()
        self.write(f"editorial_inbox/stories/{SID}.json",
                   json.dumps({"article_markdown": f"![A](../illustrations/{SID}/image.webp)"}).encode())
        with self.assertRaisesRegex(ValueError, "referenced"):
            self.check(self.commit())

    def test_rejects_escaped_reference(self):
        self.delete()
        self.write("data/example.json", ('{"url":"' + COVER.replace("/", r"\/") + '"}').encode())
        with self.assertRaisesRegex(ValueError, "referenced"):
            self.check(self.commit())


if __name__ == "__main__":
    unittest.main()
