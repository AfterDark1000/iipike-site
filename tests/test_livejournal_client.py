import unittest
from types import SimpleNamespace
from unittest.mock import Mock
from scripts.livejournal_client import LiveJournal, md5, decode_text, NoRetryTransport


class ClientTests(unittest.TestCase):
    def setUp(self):
        self.api = Mock()
        self.api.getchallenge.return_value = dict(
            auth_scheme="c0", challenge="test-token",
            server_time=100, expire_time=160)
        self.client = LiveJournal("iipike", "test-password",
                                  SimpleNamespace(LJ=SimpleNamespace(XMLRPC=self.api)))

    def test_auth_and_read(self):
        self.api.getevents.return_value = {"events": [{"itemid": 2}]}
        self.assertEqual(self.client.read(2), [{"itemid": 2}])
        fields = self.api.getevents.call_args[0][0]
        self.assertEqual(fields["auth_response"], md5("test-token" + md5("test-password")))
        self.assertEqual(fields["selecttype"], "one")
        self.assertNotIn("password", fields)

    def test_fresh_challenge(self):
        self.api.getevents.return_value = {"events": []}
        self.client.read(2)
        self.client.recent()
        self.assertEqual(self.api.getchallenge.call_count, 2)

    def test_invalid_scheme(self):
        self.api.getchallenge.return_value["auth_scheme"] = "unknown"
        with self.assertRaises(ValueError):
            self.client.read(2)
        self.api.getevents.assert_not_called()

    def test_decode(self):
        self.assertEqual(decode_text("метки".encode("utf-8")), "метки")

    def test_transport_does_not_retry(self):
        transport = NoRetryTransport()
        transport.single_request = Mock(side_effect=ConnectionResetError())
        with self.assertRaises(ConnectionResetError):
            transport.request("example.org", "/", b"test")
        self.assertEqual(transport.single_request.call_count, 1)


if __name__ == "__main__":
    unittest.main()
