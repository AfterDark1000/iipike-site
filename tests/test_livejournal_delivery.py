import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import Mock
from scripts.livejournal_ledger import Ledger
from scripts.livejournal_delivery import payload, deliver, reconcile


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ledger = Ledger(Path(tmp.name) / "ledger.sqlite")
        self.url = "https://iipike.ru/article.html"
        self.fields = payload("Новости ИИ", "<p>Текст</p>", self.url,
                              datetime(2026, 12, 21, tzinfo=timezone.utc), "ИИ")
        self.client = Mock()
        self.client.call.return_value = {"itemid": 2, "ditemid": 747,
                                         "url": "https://iipike.livejournal.com/747.html"}
        self.record = dict(itemid=2, ditemid=747,
                           url="https://iipike.livejournal.com/747.html",
                           subject=self.fields["subject"].encode("utf-8"),
                           event=self.fields["event"].encode("utf-8"),
                           security="private")
        self.client.read.return_value = [self.record]

    def send(self, available=True):
        return deliver(self.client, self.ledger, "a", self.url, self.fields,
                       lambda url: available)

    def test_private_default(self):
        self.assertEqual(self.fields["security"], "private")
        self.assertEqual(self.fields["event"], "<p>Текст</p>")
        self.assertEqual(self.fields["props"]["opt_preformatted"], 1)

    def test_source_unavailable(self):
        self.assertEqual(self.send(False)["status"], "LJ_PENDING")
        self.client.call.assert_not_called()

    def test_confirm_and_no_duplicate(self):
        self.assertEqual(self.send()["status"], "LJ_PUBLISHED")
        self.send()
        self.client.call.assert_called_once()

    def test_uncertain_send_and_reconcile(self):
        self.client.call.side_effect = ConnectionResetError()
        self.assertEqual(self.send()["status"], "LJ_UNCONFIRMED_HELD")
        self.send()
        self.client.call.assert_called_once()
        self.client.recent.return_value = [self.record]
        self.assertEqual(reconcile(self.client, self.ledger, "a", self.fields)["status"],
                         "LJ_PUBLISHED")

    def test_wrong_security_not_confirmed(self):
        self.record["security"] = "public"
        self.assertEqual(self.send()["status"], "LJ_UNCONFIRMED_HELD")

    def test_ambiguous_reconcile(self):
        self.client.call.side_effect = TimeoutError()
        self.send()
        self.client.recent.return_value = [self.record, self.record]
        self.assertEqual(reconcile(self.client, self.ledger, "a", self.fields)["status"],
                         "LJ_UNCONFIRMED_HELD")


if __name__ == "__main__":
    unittest.main()
