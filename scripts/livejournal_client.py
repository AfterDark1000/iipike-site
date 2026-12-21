"""Isolated LiveJournal XML-RPC client. No automatic publishing on import."""
import hashlib
import http.client
import ssl
import subprocess
import xmlrpc.client

ENDPOINT = "https://www.livejournal.com/interface/xmlrpc"


class NoRetryTransport(xmlrpc.client.SafeTransport):
    """Never replay a POST after a dropped connection."""
    def request(self, host, handler, request_body, verbose=False):
        return self.single_request(host, handler, request_body, verbose)

    def make_connection(self, host):
        if self._connection and host == self._connection[0]:
            return self._connection[1]
        chost, self._extra_headers, _ = self.get_host_info(host)
        connection = http.client.HTTPSConnection(
            chost, timeout=20, context=ssl.create_default_context())
        self._connection = (host, connection)
        return connection


class CurlIPv4Transport(xmlrpc.client.Transport):
    """Sweb transport: verified HTTPS, IPv4, bounded execution, no replay."""
    def request(self, host, handler, request_body, verbose=False):
        if host != "www.livejournal.com" or handler != "/interface/xmlrpc":
            raise ValueError("Unexpected XML-RPC endpoint")
        result = subprocess.run(
            ["curl", "-q", "-4", "--silent", "--show-error", "--fail",
             "--proto", "=https", "--connect-timeout", "10", "--max-time", "25",
             "--header", "Content-Type: text/xml", "--data-binary", "@-", ENDPOINT],
            input=request_body, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            timeout=30, check=False)
        if result.returncode:
            raise OSError("LiveJournal curl failure: exit " + str(result.returncode))
        values, _ = xmlrpc.client.loads(result.stdout, use_builtin_types=True)
        return values


def md5(value):
    return hashlib.md5(value.encode("utf-8")).hexdigest()


class LiveJournal:
    def __init__(self, username, password, proxy=None, *, curl_ipv4=False):
        self.username = username
        self._password = password
        self.proxy = proxy if proxy is not None else xmlrpc.client.ServerProxy(
            ENDPOINT, transport=CurlIPv4Transport() if curl_ipv4 else NoRetryTransport(), use_builtin_types=True)

    def prepare(self, fields):
        challenge = self.proxy.LJ.XMLRPC.getchallenge()
        if challenge.get("auth_scheme") != "c0":
            raise ValueError("Unsupported LiveJournal authentication scheme")
        token = challenge["challenge"]
        if not token or challenge["expire_time"] <= challenge["server_time"]:
            raise ValueError("Invalid LiveJournal challenge")
        return dict(fields, username=self.username, auth_method="challenge",
                    auth_challenge=token,
                    auth_response=md5(token + md5(self._password)), ver=1)

    def call(self, method, fields):
        return getattr(self.proxy.LJ.XMLRPC, method)(self.prepare(fields))

    def read(self, itemid):
        return self.call("getevents", dict(selecttype="one", itemid=itemid,
                                           lineendings="unix"))["events"]

    def recent(self, count=50):
        return self.call("getevents", dict(selecttype="lastn", howmany=count,
                                           lineendings="unix"))["events"]


def decode_text(value):
    if isinstance(value, xmlrpc.client.Binary):
        value = value.data
    return value.decode("utf-8") if isinstance(value, bytes) else value
