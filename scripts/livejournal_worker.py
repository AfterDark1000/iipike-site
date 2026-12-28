"""Explicit public pilot and periodic delivery; durable held-state reconciliation."""
import argparse
import datetime as dt
import hashlib
import json
import os
import sqlite3
import sys
import stat
import tempfile
from contextlib import closing
from pathlib import Path
from scripts.livejournal_client import LiveJournal
from scripts.livejournal_cover import prepare_cover
from scripts.livejournal_delivery import matches
from scripts.livejournal_fetch import Snapshot, timestamp, UTC, SLUG
from scripts.livejournal_guard import exclusive_run, verify_public_page
from scripts.livejournal_health import monitor

INTERVAL = dt.timedelta(hours=2)
JOURNAL = "https://iipike.livejournal.com/"


def now():
    return dt.datetime.now(UTC)


def json_text(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def identity(record):
    itemid, ditemid = record["itemid"], record["ditemid"]
    if type(itemid) is not int or type(ditemid) is not int or min(itemid, ditemid) <= 0:
        raise ValueError("Invalid LJ identifiers")
    url = record.get("url") or JOURNAL + str(ditemid) + ".html"
    if url != JOURNAL + str(ditemid) + ".html":
        raise ValueError("Unexpected journal URL")
    return dict(itemid=itemid, ditemid=ditemid, url=url)


class Queue:
    def __init__(self, path):
        self.path = path
        with closing(self.connect()) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS posts (
              slug TEXT PRIMARY KEY, source TEXT UNIQUE NOT NULL,
              payload TEXT NOT NULL, digest TEXT NOT NULL, status TEXT NOT NULL,
              ack TEXT, updated TEXT NOT NULL)""")

    def connect(self):
        db = sqlite3.connect(self.path, timeout=15)
        db.row_factory = sqlite3.Row
        return db

    def all(self):
        with closing(self.connect()) as db:
            return [dict(r) for r in db.execute("SELECT * FROM posts ORDER BY updated, slug")]

    def get(self, slug):
        with closing(self.connect()) as db:
            r = db.execute("SELECT * FROM posts WHERE slug=?", (slug,)).fetchone()
            return dict(r) if r else None

    def claim(self, slug, source, fields):
        if fields.get("security") != "public":
            raise ValueError("Public payload required")
        payload = json_text(fields)
        digest = hashlib.sha256(payload.encode()).hexdigest()
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM posts WHERE status IN ('SENDING','HELD')").fetchone():
                return False
            if db.execute("SELECT 1 FROM posts WHERE slug=? OR source=?", (slug, source)).fetchone():
                return False
            db.execute("INSERT INTO posts VALUES (?,?,?,?, 'SENDING', NULL, ?)",
                       (slug, source, payload, digest, now().isoformat()))
            return True

    def transition(self, slug, status, ack=None):
        if status not in ("SENDING", "HELD", "PUBLISHED"):
            raise ValueError("Invalid status")
        if status == "PUBLISHED" and ack is None:
            raise ValueError("Missing confirmed identity")
        with closing(self.connect()) as db, db:
            r = db.execute("""UPDATE posts SET status=?, ack=COALESCE(?,ack), updated=?
                WHERE slug=? AND status IN ('SENDING','HELD')""",
                (status, json_text(ack) if ack else None, now().isoformat(), slug))
            if r.rowcount != 1:
                raise ValueError("Invalid queue transition")


def send(client, queue, slug, source, fields):
    if not queue.claim(slug, source, fields):
        return queue.get(slug)
    stage = "POST"
    try:
        ack = identity(client.call("postevent", fields))
        queue.transition(slug, "SENDING", ack)
        stage = "READBACK"
        records = client.read(ack["itemid"])
        if len(records) != 1 or records[0]["itemid"] != ack["itemid"] or not matches(records[0], fields):
            raise ValueError("LJ readback mismatch")
        if records[0].get("ditemid", ack["ditemid"]) != ack["ditemid"]:
            raise ValueError("LJ display ID mismatch")
        queue.transition(slug, "PUBLISHED", ack)
    except Exception as exc:
        print("LJ_REVIEW", stage, type(exc).__name__, file=sys.stderr)
        queue.transition(slug, "HELD")
    return queue.get(slug)


def reconcile(client, queue, slug):
    row = queue.get(slug)
    if row is None or row["status"] not in ("SENDING", "HELD"):
        raise ValueError("No uncertain delivery for this ID")
    fields = json.loads(row["payload"])
    if hashlib.sha256(row["payload"].encode()).hexdigest() != row["digest"]:
        raise ValueError("Stored payload checksum mismatch")
    try:
        ack = identity(json.loads(row["ack"])) if row["ack"] else None
        records = client.read(ack["itemid"]) if ack else client.recent()
        records = [r for r in records if matches(r, fields)
                   and (not ack or r["itemid"] == ack["itemid"]
                        and r.get("ditemid", ack["ditemid"]) == ack["ditemid"])]
        if len(records) != 1:
            raise ValueError("No unique match")
        confirmed = ack or identity(records[0])
        for other in queue.all():
            if other["slug"] != slug and other["ack"]:
                prior = identity(json.loads(other["ack"]))
                if prior["itemid"] == confirmed["itemid"] or prior["ditemid"] == confirmed["ditemid"]:
                    raise ValueError("LJ identity already assigned")
        queue.transition(slug, "PUBLISHED", confirmed)
    except Exception as exc:
        print("LJ_REVIEW", "RECONCILE", type(exc).__name__, file=sys.stderr)
        if row["status"] != "HELD":
            queue.transition(slug, "HELD")
    return queue.get(slug)


def next_row(rows, posts, since, at):
    if any(p["status"] in ("SENDING", "HELD") for p in posts):
        return None, "HELD_REVIEW_REQUIRED"
    published = [p for p in posts if p["status"] == "PUBLISHED"]
    if not published:
        return None, "PUBLIC_PILOT_REQUIRED"
    if at - max(timestamp(p["updated"]) for p in published) < INTERVAL:
        return None, "RATE_WAIT"
    known = {p["slug"] for p in posts}
    eligible = [r for r in rows if r["id"] not in known and since < timestamp(r["published_at_utc"]) <= at]
    eligible.sort(key=lambda r: (timestamp(r["published_at_utc"]), r["id"]))
    return (eligible[0], "READY") if eligible else (None, "NO_NEW_ARTICLES")


def credentials(state):
    file = state / "credentials.json"
    if file.is_symlink() or not file.is_file() or stat.S_IMODE(file.stat().st_mode) & 0o077:
        raise ValueError("Credentials file must be private (0600)")
    config = json.loads(file.read_text(encoding="utf-8"))
    if config["username"] != "iipike":
        raise ValueError("Unexpected journal")
    return LiveJournal(config["username"],config["password"],curl_ipv4=True,
                       contact_email=config["contact_email"])


def report(row):
    if not row:
        raise SystemExit("HELD_REVIEW_REQUIRED")
    print("LJ_" + row["status"], row["slug"])
    if row["ack"]:
        print(json.loads(row["ack"])["url"])
    if row["status"] != "PUBLISHED":
        raise SystemExit(1)


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--publish-one", metavar="SLUG")
    mode.add_argument("--publish-next", action="store_true")
    mode.add_argument("--recover-only", action="store_true", help="Reconcile held delivery; never create a new LJ post")
    mode.add_argument("--check-next", action="store_true", help="Verify next article and JPEG; do not send to LJ")
    mode.add_argument("--status", action="store_true")
    mode.add_argument("--reconcile", metavar="SLUG")
    args = parser.parse_args()
    state = args.state
    if state.is_symlink() or not state.is_dir() or stat.S_IMODE(state.stat().st_mode) & 0o077:
        raise SystemExit("State must be private (0700)")
    with exclusive_run(state / "run.lock"):
        queue = Queue(state / "public.sqlite")
        if args.publish_next or args.recover_only:
            with monitor(state, queue) as health:
                run_job(args, state, queue, health)
        else:
            run_job(args, state, queue, None)


def run_job(args, state, queue, health):
    posts = queue.all()
    if args.status:
        for post in posts:
            print(post["slug"], post["status"], json.loads(post["ack"])["url"] if post["ack"] else "")
        return
    if args.reconcile:
        report(reconcile(credentials(state), queue, args.reconcile))
        return
    held = [p for p in posts if p["status"] in ("SENDING", "HELD")]
    if held:
        if not (args.publish_next or args.recover_only) or len(held) != 1:
            raise SystemExit("HELD_REVIEW_REQUIRED")
        # One read-only attempt per cron invocation. Never call postevent here,
        # even if the previous POST had no acknowledgement or no match is found.
        print("LJ_AUTO_RECONCILE", held[0]["slug"])
        recovered = reconcile(credentials(state), queue, held[0]["slug"])
        if health is not None:
            health["result"] = "RECOVERED" if recovered["status"] == "PUBLISHED" else "HELD"
        report(recovered)
        return
    if args.recover_only:
        health["result"] = "NO_HELD"
        print("NO_HELD")
        return
    if args.publish_one and posts:
        raise SystemExit("Manual pilot already attempted; use status or reconcile")
    cutover = state / "livejournal-cutover.txt"
    if (args.publish_next or args.check_next) and not cutover.is_file():
        raise SystemExit("PUBLIC_PILOT_REQUIRED")
    if (args.publish_next or args.check_next) and not posts:
        raise SystemExit("PUBLIC_PILOT_REQUIRED")
    if (args.publish_next or args.check_next) and now() - max(timestamp(p["updated"]) for p in posts) < INTERVAL:
        if health is not None:
            health["result"] = "RATE_WAIT"
        print("RATE_WAIT")
        return
    at = now()
    snapshot = Snapshot()
    rows = snapshot.index()
    if args.publish_one:
        if not SLUG.fullmatch(args.publish_one):
            raise SystemExit("Invalid article ID")
        selected = [r for r in rows if r["id"] == args.publish_one and timestamp(r["published_at_utc"]) <= at]
        if len(selected) != 1:
            raise SystemExit("Expected one published article")
        row = selected[0]
        # Do not create a public duplicate of the old private test.
        pilot = state / "private-pilot.sqlite"
        if pilot.exists():
            with closing(sqlite3.connect(str(pilot))) as db:
                if db.execute("SELECT 1 FROM delivery WHERE article_id=?", (row["id"],)).fetchone():
                    raise SystemExit("Article already used in private pilot")
    else:
        since = timestamp(cutover.read_text().strip())
        if since > at:
            raise SystemExit("Future cutover; check clock")
        if health is not None:
            known = {p["slug"] for p in posts}
            pending = sorted((r for r in rows if r["id"] not in known and since < timestamp(r["published_at_utc"]) <= at), key=lambda r: (timestamp(r["published_at_utc"]), r["id"]))
            health["pending_count"] = len(pending)
            health["first_pending"] = pending[0]["id"] if pending else None
        row, reason = next_row(rows, posts, since, at)
        if not row:
            if health is not None:
                health["result"] = reason
            print(reason)
            return
    with tempfile.TemporaryDirectory(dir=state, prefix="snapshot-") as work:
        source, fields = snapshot.prepare(Path(work), row)
        fields, cover_url = prepare_cover(Path(work), row, fields)
        print("JPEG_VERIFIED", cover_url)
        fields["security"] = "public"
        if not verify_public_page(source, Path(work) / row["url"] / "index.html"):
            raise SystemExit("Public deployment changed; no send")
        if args.check_next:
            print("GITHUB_COMMIT", snapshot.sha)
            print("ARTICLE_VERIFIED", source)
            print("NO_LJ_SEND")
            return
        client = credentials(state)
        if args.publish_one and not cutover.exists():
            with cutover.open("x", encoding="utf-8") as stream:
                stream.write(at.isoformat() + "\n")
                stream.flush()
                os.fsync(stream.fileno())
            print("CUTOVER_SAVED", at.isoformat())
        print("GITHUB_COMMIT", snapshot.sha)
        sent = send(client, queue, row["id"], source, fields)
        if health is not None and sent:
            health["result"] = sent["status"]
            if sent["status"] == "PUBLISHED" and health["pending_count"] is not None:
                health["pending_count"] -= 1
                health["first_pending"] = pending[1]["id"] if len(pending) > 1 else None
        report(sent)


if __name__ == "__main__":
    main()
