import tempfile
import unittest
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from scripts.livejournal_ledger import Ledger


class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "delivery.sqlite"
        self.ledger = Ledger(self.path)
        self.ledger.register("a", "https://iipike.ru/a", "digest")

    def test_parallel_claim(self):
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda _: self.ledger.claim("a"), range(8)))
        self.assertEqual(sum(results), 1)

    def test_restart_does_not_replay(self):
        self.assertTrue(self.ledger.claim("a"))
        reopened = Ledger(self.path)
        self.assertFalse(reopened.claim("a"))
        reopened.hold("a")
        self.assertFalse(reopened.claim("a"))

    def test_confirm_after_hold(self):
        self.ledger.claim("a")
        self.ledger.hold("a")
        self.ledger.confirm("a", 2, 747, "https://iipike.livejournal.com/747.html")
        self.assertEqual(self.ledger.get("a")["status"], "LJ_PUBLISHED")
        self.assertFalse(self.ledger.claim("a"))

    def test_changed_content_rejected(self):
        with self.assertRaises(ValueError):
            self.ledger.register("a", "https://iipike.ru/a", "changed")

    def test_duplicate_registration_preserves_status(self):
        self.ledger.claim("a")
        self.ledger.register("a", "https://iipike.ru/a", "digest")
        self.assertEqual(self.ledger.get("a")["status"], "LJ_SENDING")


if __name__ == "__main__":
    unittest.main()
