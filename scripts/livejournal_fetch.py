"""Read-only pilot for a pinned public GitHub snapshot. No LiveJournal calls."""
import argparse
import datetime as dt
import json
import os
import re
import stat
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import quote
from scripts.livejournal_guard import exclusive_run, verify_public_page
from scripts.livejournal_source import article_payload
from scripts.livejournal_tags import load_registry
from scripts.site_rich_text import image_asset

API = "https://api.github.com/repos/AfterDark1000/iipike-site"
UA = "HPII-LiveJournal/1.0 (https://iipike.ru/; iipike@yandex.ru)"
SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\Z")
COVER = re.compile(r"assets/editorial/[a-zA-Z0-9_-]+\.(?:webp|png|jpg|jpeg)\Z")
UTC = dt.timezone.utc


def timestamp(value):
    stamp = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    if stamp.utcoffset() is None:
        raise ValueError("Missing timezone")
    return stamp.astimezone(UTC)


def request(url, limit, accept):
    result = subprocess.run(
        ["curl", "-q", "-4", "--silent", "--show-error", "--fail",
         "--proto", "=https", "--connect-timeout", "10", "--max-time", "45",
         "--max-filesize", str(limit), "--user-agent", UA, "--header",
         "Accept: " + accept, "--write-out", "\\n%{http_code}", url],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=50, check=False)
    if result.returncode:
        raise ValueError("GitHub download failed (curl " + str(result.returncode) + ")")
    body, code = result.stdout.rsplit(b"\n", 1)
    if code != b"200" or not body or len(body) > limit:
        raise ValueError("Unexpected GitHub response")
    return body


class Snapshot:
    def __init__(self):
        ref = json.loads(request(API + "/git/ref/heads/main", 100_000,
                                 "application/vnd.github+json"))
        self.sha = ref["object"]["sha"]
        if ref.get("ref") != "refs/heads/main" or ref["object"]["type"] != "commit" or not re.fullmatch(r"[0-9a-f]{40}", self.sha):
            raise ValueError("Unexpected GitHub main reference")

    def read(self, path, limit):
        if not all(re.fullmatch(r"[a-zA-Z0-9_.-]+", part) and part not in (".", "..")
                   for part in path.split("/")):
            raise ValueError("Invalid GitHub path")
        url = API + "/contents/" + quote(path, safe="/") + "?ref=" + self.sha
        return request(url, limit, "application/vnd.github.raw+json")

    def index(self):
        rows = json.loads(self.read("news.json", 16_000_000))
        if not isinstance(rows, list) or not rows:
            raise ValueError("Invalid or empty news index")
        seen = set()
        eligible = []
        for row in rows:
            slug = row["id"]
            if not SLUG.fullmatch(slug) or slug in seen:
                raise ValueError("Invalid/duplicate article ID")
            seen.add(slug)
            if not row.get("published_at_utc"):
                # Known legacy migration records predate precise timestamps.
                if dt.date.fromisoformat(row["published"]) <= dt.date(2026, 10, 19):
                    continue
                raise ValueError("Recent article missing publication timestamp")
            timestamp(row["published_at_utc"])
            eligible.append(row)
        if not eligible:
            raise ValueError("No timestamped articles")
        return eligible

    def prepare(self, root, row):
        slug, cover = row["id"], row["cover"]
        if not SLUG.fullmatch(slug) or row["url"] != "articles/" + slug + "/" or not COVER.fullmatch(cover):
            raise ValueError("Invalid indexed article paths")
        def save(path, limit):
            destination = root / path
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(self.read(path, limit))
            return destination
        page = save(row["url"] + "index.html", 4_000_000)
        source = "https://iipike.ru/" + row["url"]
        if not verify_public_page(source, page):
            raise ValueError("Public deployment not verified")
        article = save("content/approved/" + slug + ".json", 2_000_000)
        data = json.loads(article.read_bytes())
        images = set()
        for block in data["paragraphs"]:
            if block["type"] == "image":
                images.add(image_asset(block["src"]))
        if len(images) > 12:
            raise ValueError("Too many inline images for pilot")
        for path in [cover, *sorted(images)]:
            save(path, 12_000_000)
        registry = load_registry(self) if data.get("companies") or data.get("products") else {}
        return article_payload(root, row, private=True, registry=registry)


def choose(rows, *, since, now, preview_latest=False):
    candidates = [r for r in rows if timestamp(r["published_at_utc"]) <= now
                  and (preview_latest or timestamp(r["published_at_utc"]) > since)]
    candidates.sort(key=lambda r: (timestamp(r["published_at_utc"]), r["id"]))
    return (candidates[-1:] if preview_latest else candidates[:1])


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, required=True)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--preview-latest", action="store_true")
    mode.add_argument("--init-cutover", action="store_true")
    args = parser.parse_args()
    state = args.state
    state.mkdir(parents=True, exist_ok=True, mode=0o700)
    if state.is_symlink() or stat.S_IMODE(state.stat().st_mode) & 0o077:
        raise SystemExit("State must be private (0700)")
    with exclusive_run(state / "run.lock"):
        snapshot = Snapshot()
        rows = snapshot.index()
        now = dt.datetime.now(UTC)
        cutover = state / "livejournal-cutover.txt"
        if args.init_cutover:
            with cutover.open("x", encoding="utf-8") as stream:
                stream.write(now.isoformat() + "\n")
                stream.flush()
                os.fsync(stream.fileno())
            print("CUTOVER_SAVED", now.isoformat())
            return
        if not args.preview_latest and not cutover.is_file():
            raise SystemExit("Cutover not initialized; no historical scan")
        since = now if args.preview_latest else timestamp(cutover.read_text().strip())
        if since > now:
            raise SystemExit("Future cutover; check server clock")
        selected = choose(rows, since=since, now=now, preview_latest=args.preview_latest)
        print("GITHUB_COMMIT", snapshot.sha)
        if not selected:
            print("NO_NEW_ARTICLES")
            return
        with tempfile.TemporaryDirectory(dir=state, prefix="snapshot-") as work:
            source, fields = snapshot.prepare(Path(work), selected[0])
            print("DRY_RUN_VERIFIED", source)
            print("TITLE", fields["subject"])
            print("HTML_BYTES", len(fields["event"].encode("utf-8")))
            print("NO_LJ_SEND")


if __name__ == "__main__":
    main()
