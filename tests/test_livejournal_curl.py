import unittest
from unittest.mock import patch
from subprocess import CompletedProcess
import xmlrpc.client
from scripts.livejournal_client import CurlIPv4Transport

class CurlTests(unittest.TestCase):
    def test_contact_required(self):
        with self.assertRaises(ValueError):
            CurlIPv4Transport("")
    @patch("scripts.livejournal_client.subprocess.run")
    def test_request(self, run):
        run.return_value = CompletedProcess([], 0, xmlrpc.client.dumps(({"auth_scheme":"c0"},), methodresponse=True).encode(), b"")
        t = CurlIPv4Transport("editor@example.org")
        self.assertEqual(t.request("www.livejournal.com", "/interface/xmlrpc", b"secret"), ({"auth_scheme":"c0"},))
        args, kwargs = run.call_args
        self.assertEqual(kwargs["input"], b"secret")
        self.assertNotIn("secret", args[0])
        self.assertIn("-4", args[0])
        self.assertNotIn("--insecure", args[0])
        self.assertIn(t.user_agent, args[0])
        self.assertEqual(run.call_count, 1)
    @patch("scripts.livejournal_client.subprocess.run")
    def test_failure_no_replay(self, run):
        run.return_value = CompletedProcess([], 28, b"", b"timeout")
        with self.assertRaises(OSError):
            CurlIPv4Transport("editor@example.org").request("www.livejournal.com", "/interface/xmlrpc", b"x")
        self.assertEqual(run.call_count, 1)
    def test_endpoint(self):
        with self.assertRaises(ValueError):
            CurlIPv4Transport("editor@example.org").request("example.org", "/", b"x")

if __name__ == "__main__":
    unittest.main()
