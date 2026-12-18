import datetime as dt
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from scripts.home_thumb_retention import plan, verify_deletions, apply, git

NOW = dt.datetime(2026, 12, 18, 9, tzinfo=dt.timezone.utc)
FOLDER = "assets/thumbs/home-v1/"
OLD = FOLDER + "a" * 64 + "-160x90.webp"
CURRENT = FOLDER + "b" * 64 + "-320x180.webp"
RECENT = FOLDER + "c" * 64 + "-640x360.webp"
EXTERNAL = FOLDER + "d" * 64 + "-480x270.webp"
NEW = FOLDER + "e" * 64 + "-160x90.webp"
ORIGINAL = "assets/editorial/fixture.webp"


class HomeThumbRetentionTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        previous = Path.cwd()
        os.chdir(folder.name)
        self.addCleanup(os.chdir, previous)
        subprocess.run(["git", "init", "-q"], check=True)
        for name in (OLD, CURRENT, RECENT, EXTERNAL, ORIGINAL):
            self.write(name, "image")
        self.write("index.html", f'<img src="{RECENT}">')
        self.old = self.commit("2026-12-14T00:00:00Z")
        self.write("index.html", f'<img srcset="{CURRENT} 320w">')
        self.write("articles/example/index.html", f'<img src="../../{EXTERNAL}">')
        self.write(NEW, "new")
        self.base = self.commit("2026-12-17T00:00:00Z")

    def write(self, path, text):
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)

    def commit(self, timestamp="2026-12-18T08:00:00Z"):
        subprocess.run(["git", "add", "-A"], check=True)
        env = dict(os.environ, GIT_AUTHOR_DATE=timestamp, GIT_COMMITTER_DATE=timestamp)
        subprocess.run(["git", "-c", "user.name=test", "-c", "user.email=test@example.invalid",
                        "commit", "-qm", "fixture"], check=True, env=env)
        return git("rev-parse", "HEAD").strip()

    def test_only_old_unreferenced_derivative(self):
        self.assertEqual(plan(self.base, self.base, now=NOW), [OLD])

    def test_valid_removal(self):
        Path(OLD).unlink()
        self.assertEqual(verify_deletions(self.base, self.commit(), self.base, now=NOW), {OLD})

    def test_rejects_current_recent_or_external_reference_and_new_file(self):
        for target in (CURRENT, RECENT, EXTERNAL, NEW):
            with self.subTest(target=target):
                subprocess.run(["git", "reset", "--hard", self.base], stdout=subprocess.DEVNULL, check=True)
                Path(target).unlink()
                with self.assertRaisesRegex(ValueError, "Unsafe thumbnail change"):
                    verify_deletions(self.base, self.commit(), self.base, now=NOW)

    def test_rejects_overwrite(self):
        self.write(OLD, "changed")
        with self.assertRaisesRegex(ValueError, "Unsafe thumbnail change"):
            verify_deletions(self.base, self.commit(), self.base, now=NOW)

    def test_rejects_new_reference_in_same_change(self):
        Path(OLD).unlink()
        self.write("feed.xml", f'<img src="{OLD}"/>')
        with self.assertRaisesRegex(ValueError, "Unsafe thumbnail change"):
            verify_deletions(self.base, self.commit(), self.base, now=NOW)

    def test_old_deployed_reference_is_protected(self):
        self.assertNotIn(RECENT, plan(self.base, self.old, now=NOW))

    def test_apply_does_not_change_originals(self):
        apply(plan(self.base, self.base, now=NOW))
        self.assertFalse(Path(OLD).exists())
        for target in (CURRENT, RECENT, EXTERNAL, NEW, ORIGINAL):
            self.assertTrue(Path(target).is_file())

    def test_insufficient_history_fails_closed(self):
        with self.assertRaisesRegex(ValueError, "Insufficient Git history"):
            plan(self.base, self.base, now=NOW - dt.timedelta(days=10))


if __name__ == "__main__":
    unittest.main()
