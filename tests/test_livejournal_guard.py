import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from subprocess import CompletedProcess, TimeoutExpired
from scripts.livejournal_guard import exclusive_run, verify_public_page


class GuardTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.page = self.root / 'index.html'
        self.body = b'<html>published article</html>'
        self.page.write_bytes(self.body)
        self.url = 'https://iipike.ru/articles/example/'

    def test_exclusive_lock(self):
        lock = self.root / 'run.lock'
        with exclusive_run(lock):
            with self.assertRaises(BlockingIOError):
                with exclusive_run(lock):
                    self.fail('second lock acquired')
        with exclusive_run(lock):
            pass

    @patch('scripts.livejournal_guard.subprocess.run')
    def test_matching_page(self, run):
        run.return_value = CompletedProcess([], 0, self.body + b'\n200', b'')
        self.assertTrue(verify_public_page(self.url, self.page))

    @patch('scripts.livejournal_guard.subprocess.run')
    def test_stale_page(self, run):
        run.return_value = CompletedProcess([], 0, b'old page\n200', b'')
        self.assertFalse(verify_public_page(self.url, self.page))

    @patch('scripts.livejournal_guard.subprocess.run')
    def test_404(self, run):
        run.return_value = CompletedProcess([], 22, b'', b'404')
        self.assertFalse(verify_public_page(self.url, self.page))

    @patch('scripts.livejournal_guard.subprocess.run')
    def test_timeout(self, run):
        run.side_effect = TimeoutExpired('curl', 30)
        self.assertFalse(verify_public_page(self.url, self.page))

    @patch('scripts.livejournal_guard.subprocess.run')
    def test_external_url(self, run):
        self.assertFalse(verify_public_page('https://example.org/articles/a/', self.page))
        run.assert_not_called()

    @patch('scripts.livejournal_guard.subprocess.run')
    def test_redirect(self, run):
        run.return_value = CompletedProcess([], 0, self.body + b'\n302', b'')
        self.assertFalse(verify_public_page(self.url, self.page))
