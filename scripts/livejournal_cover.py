"""Create immutable, publicly verified JPEG cover derivatives on Sweb."""
import hashlib
import html
import os
import re
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import urljoin

BASE = "https://lj-img.iipike.ru/"
SITE = "https://iipike.ru/"
MAX_JPEG = 3_000_000
CONVERT = "/usr/bin/convert"
COVER = re.compile(r"assets/editorial/[a-zA-Z0-9_-]+\.(?:webp|png|jpg|jpeg)\Z")
SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\Z")


def webroot():
    path = Path.home() / "lj_img_iipike_ru" / "public_html"
    if not path.is_dir() or path.is_symlink():
        raise ValueError("LJ image webroot missing or unsafe")
    return path


def jpeg_bytes(path):
    if path.is_symlink() or not path.is_file() or not 4 <= path.stat().st_size <= MAX_JPEG:
        raise ValueError("Invalid JPEG file")
    data = path.read_bytes()
    if not data.startswith(b"\xff\xd8\xff") or not data.endswith(b"\xff\xd9"):
        raise ValueError("Invalid JPEG signature")
    return data


def convert(source, target):
    subprocess.run(
        [CONVERT, "-limit", "memory", "128MiB", "-limit", "map", "256MiB",
         "-limit", "disk", "512MiB", "-limit", "thread", "1",
         str(source.resolve()) + "[0]", "-auto-orient", "-background", "white",
         "-alpha", "remove", "-alpha", "off", "-resize", "1400x1400>",
         "-strip", "-quality", "85", "jpeg:" + str(target.resolve())],
        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=60, check=True)


def verify(url, expected):
    result = subprocess.run(
        ["curl", "-q", "-4", "--silent", "--show-error", "--fail",
         "--proto", "=https", "--connect-timeout", "10", "--max-time", "30",
         "--max-filesize", str(MAX_JPEG), "--header", "Cache-Control: no-cache",
         "--write-out", "\\n%{http_code}\\n%{content_type}", url],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=35, check=False)
    if result.returncode:
        raise ValueError("LJ cover HTTPS check failed")
    body, status, mime = result.stdout.rsplit(b"\n", 2)
    if status != b"200" or mime.split(b";", 1)[0].strip().lower() != b"image/jpeg" or body != expected:
        raise ValueError("LJ cover HTTPS content mismatch")


def prepare_cover(root, row, fields, *, directory=None):
    """Publish only a verified derived cover, then replace exactly the lead image."""
    slug, relative = row["id"], row["cover"]
    if not SLUG.fullmatch(slug) or not COVER.fullmatch(relative):
        raise ValueError("Invalid cover source")
    original = '<p><img src="' + html.escape(urljoin(SITE, relative), quote=True) + '"'
    if not fields["event"].startswith(original):
        raise ValueError("Expected original leading cover")
    source = root / relative
    if source.is_symlink() or not source.is_file() or not 1 <= source.stat().st_size <= 12_000_000:
        raise ValueError("Missing or invalid cover source")
    directory = webroot() if directory is None else Path(directory)
    if directory.is_symlink() or not directory.is_dir():
        raise ValueError("Unsafe cover directory")
    with tempfile.TemporaryDirectory(prefix=".lj-cover-", dir=directory) as tmp:
        target = Path(tmp) / "cover.jpg"
        convert(source, target)
        data = jpeg_bytes(target)
        # Immutable URL based on the actual encoded JPEG, not the source date.
        name = slug + "-" + hashlib.sha256(data).hexdigest()[:24] + ".jpg"
        dest = directory / name
        os.chmod(target, 0o644)
        try:
            os.link(target, dest)
        except FileExistsError:
            if jpeg_bytes(dest) != data:
                raise ValueError("Existing cover differs; refusing overwrite")
        url = BASE + name
        verify(url, data)
    adjusted = dict(fields)
    adjusted["event"] = '<p><img src="' + url + '"' + fields["event"][len(original):]
    return adjusted, url
