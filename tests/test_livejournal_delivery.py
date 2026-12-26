import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import Mock
from scripts.livejournal_ledger import Ledger
from scripts.livejournal_delivery import payload, deliver, reconcile, matches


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

    def test_lj_en_dash_encoding_confirmed(self):
        self.fields["event"] = "<p>21–23 декабря</p>"
        self.record["event"] = b"<p>21&ndash;23 " + "декабря</p>".encode()
        self.assertEqual(self.send()["status"], "LJ_PUBLISHED")

    def test_other_html_change_not_confirmed(self):
        self.fields["event"] = '<p>21–23</p><lj-cut text="Read">body</lj-cut>'
        self.record["event"] = '<p>21&ndash;23</p>body'
        self.assertFalse(matches(self.record, self.fields))

    def test_not_broad_entity_unescape(self):
        self.fields["event"] = "<p>&lt;b&gt;</p>"
        self.record["event"] = "<p><b></p>"
        self.assertFalse(matches(self.record, self.fields))

    def test_lj_inline_figure_removal(self):
        image = '<img loading="lazy" decoding="async" src="https://iipike.ru/a.webp" alt="A">'
        self.fields['event'] = '<p>21–23</p><figure class="editorial-inline-figure">' + image + '</figure><p>Caption</p>'
        self.record['event'] = '<p>21&ndash;23</p>' + image + '<p>Caption</p>'
        self.assertEqual(self.send()['status'], 'LJ_PUBLISHED')
        for changed in (self.record['event'].replace('a.webp', 'b.webp'), self.record['event'].replace(image, ''), self.record['event'].replace('Caption', 'Other')):
            self.assertFalse(matches(dict(self.record, event=changed), self.fields))

    def test_other_figure_not_ignored(self):
        self.fields['event'] = '<figure class="other"><img src="a"></figure>'
        self.record['event'] = '<img src="a">'
        self.assertFalse(matches(self.record, self.fields))

    def test_missing_event_not_confirmed(self):
        del self.record["event"]
        self.assertFalse(matches(self.record, self.fields))

    def test_ambiguous_reconcile(self):
        self.client.call.side_effect = TimeoutError()
        self.send()
        self.client.recent.return_value = [self.record, self.record]
        self.assertEqual(reconcile(self.client, self.ledger, "a", self.fields)["status"],
                         "LJ_UNCONFIRMED_HELD")


if __name__ == "__main__":
    unittest.main()
