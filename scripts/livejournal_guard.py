"""Host-wide lock and conservative public deployment verification."""
import fcntl
import hashlib
import os
import subprocess
from contextlib import contextmanager
from urllib.parse import urlsplit

@contextmanager
def exclusive_run(path):
    fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)

def verify_public_page(url, expected_file):
    """Require byte-identical deployed HTML, not merely a successful status."""
    parsed = urlsplit(url)
    if parsed.scheme != "https" or parsed.netloc != "iipike.ru" or not parsed.path.startswith("/articles/") or parsed.query or parsed.fragment:
        return False
    try:
        expected = expected_file.read_bytes()
        if not expected or len(expected) > 4_000_000:
            return False
        result = subprocess.run(
            ["curl", "-q", "-4", "--silent", "--show-error", "--fail",
             "--proto", "=https", "--connect-timeout", "10", "--max-time", "25",
             "--max-filesize", "4000000", "--header", "Cache-Control: no-cache",
             "--write-out", "\\n%{http_code}", url],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30, check=False)
        if result.returncode:
            return False
        body, status = result.stdout.rsplit(b"\n", 1)
        return status == b"200" and hashlib.sha256(body).digest() == hashlib.sha256(expected).digest()
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return False
