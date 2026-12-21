"""Durable single-host delivery ledger. No automatic retries of uncertain sends."""
import sqlite3
from contextlib import closing
from datetime import datetime, timezone


def now():
    return datetime.now(timezone.utc).isoformat()


class Ledger:
    def __init__(self, path):
        self.path = str(path)
        with closing(self.connect()) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS delivery (
                article_id TEXT PRIMARY KEY, source_url TEXT NOT NULL UNIQUE,
                digest TEXT NOT NULL, status TEXT NOT NULL,
                itemid INTEGER, ditemid INTEGER, remote_url TEXT,
                updated TEXT NOT NULL)""")

    def connect(self):
        db = sqlite3.connect(self.path, timeout=15)
        db.row_factory = sqlite3.Row
        return db

    def register(self, article_id, source_url, digest):
        with closing(self.connect()) as db, db:
            db.execute("""INSERT INTO delivery
                (article_id, source_url, digest, status, updated)
                VALUES (?, ?, ?, 'LJ_PENDING', ?)
                ON CONFLICT(article_id) DO NOTHING""",
                (article_id, source_url, digest, now()))
            row = db.execute("SELECT * FROM delivery WHERE article_id=?",
                             (article_id,)).fetchone()
            if row["source_url"] != source_url or row["digest"] != digest:
                raise ValueError("Article identity or content changed; manual review required")

    def get(self, article_id):
        with closing(self.connect()) as db:
            row = db.execute("SELECT * FROM delivery WHERE article_id=?",
                             (article_id,)).fetchone()
            return dict(row) if row else None

    def claim(self, article_id):
        with closing(self.connect()) as db, db:
            result = db.execute("""UPDATE delivery SET status='LJ_SENDING', updated=?
                WHERE article_id=? AND status='LJ_PENDING'""", (now(), article_id))
            return result.rowcount == 1

    def hold(self, article_id):
        with closing(self.connect()) as db, db:
            db.execute("""UPDATE delivery SET status='LJ_UNCONFIRMED_HELD', updated=?
                WHERE article_id=? AND status='LJ_SENDING'""", (now(), article_id))

    def confirm(self, article_id, itemid, ditemid, remote_url):
        if not isinstance(itemid, int) or itemid <= 0 or not remote_url:
            raise ValueError("Invalid remote identity")
        with closing(self.connect()) as db, db:
            result = db.execute("""UPDATE delivery SET status='LJ_PUBLISHED',
                itemid=?, ditemid=?, remote_url=?, updated=?
                WHERE article_id=? AND status IN ('LJ_SENDING','LJ_UNCONFIRMED_HELD')""",
                (itemid, ditemid, remote_url, now(), article_id))
            if result.rowcount != 1:
                raise ValueError("Invalid delivery transition")
