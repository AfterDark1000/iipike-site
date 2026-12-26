"""Build and deliver one verified article; never replay an uncertain POST."""
import hashlib
import re
from datetime import datetime
from urllib.parse import urlsplit
from .livejournal_client import decode_text


def payload(title, body, source_url, published_at, tags="", private=True):
    url = urlsplit(source_url)
    if url.scheme != "https" or url.netloc != "iipike.ru" or not url.path.strip("/") or url.fragment:
        raise ValueError("Expected canonical article URL on iipike.ru")
    if not isinstance(published_at, datetime) or published_at.utcoffset() is None:
        raise ValueError("Timezone-aware publication date required")
    if not title.strip() or not body.strip():
        raise ValueError("Empty article")
    event = body
    return dict(subject=title, event=event, security="private" if private else "public",
                year=published_at.year, mon=published_at.month, day=published_at.day,
                hour=published_at.hour, min=published_at.minute, lineendings="unix",
                props=dict(taglist=tags, opt_preformatted=1))


def lj_inline_images(event):
    """Remove only the site wrapper around a single inline image."""
    return re.sub(r'<figure class="editorial-inline-figure">(<img\b[^<>]*>)</figure>', r'\1', event)


def equivalent_event(actual, expected):
    """Allow observed dash encoding and removal of the inline image wrapper."""
    if not isinstance(actual, str) or not isinstance(expected, str):
        return False
    return actual.replace("&ndash;", "\u2013") == expected.replace("&ndash;", "\u2013") or (
        actual.replace("&ndash;", "\u2013") == lj_inline_images(expected).replace("&ndash;", "\u2013"))


def matches(record, fields):
    return (decode_text(record.get("subject")) == fields["subject"]
            and equivalent_event(decode_text(record.get("event")), fields["event"])
            and record.get("security", "public") == fields["security"])


def confirm(ledger, article_id, record):
    ledger.confirm(article_id, record["itemid"], record["ditemid"], record["url"])


def deliver(client, ledger, article_id, source_url, fields, verify_source):
    import json
    digest = hashlib.sha256(json.dumps(fields, sort_keys=True, ensure_ascii=False)
                            .encode("utf-8")).hexdigest()
    ledger.register(article_id, source_url, digest)
    if ledger.get(article_id)["status"] != "LJ_PENDING":
        return ledger.get(article_id)
    if not verify_source(source_url):
        return ledger.get(article_id)
    if not ledger.claim(article_id):
        return ledger.get(article_id)
    try:
        result = client.call("postevent", fields)
        records = client.read(result["itemid"])
        if len(records) == 1 and records[0]["itemid"] == result["itemid"] and matches(records[0], fields):
            confirm(ledger, article_id, dict(records[0], ditemid=result["ditemid"], url=result["url"]))
        else:
            ledger.hold(article_id)
    except Exception:
        ledger.hold(article_id)
    return ledger.get(article_id)


def reconcile(client, ledger, article_id, fields):
    import json
    row = ledger.get(article_id)
    digest = hashlib.sha256(json.dumps(fields, sort_keys=True, ensure_ascii=False)
                            .encode("utf-8")).hexdigest()
    if not row or row["digest"] != digest:
        raise ValueError("Delivery payload mismatch")
    if row["status"] not in ("LJ_SENDING", "LJ_UNCONFIRMED_HELD"):
        return row
    records = [r for r in client.recent() if matches(r, fields)]
    if len(records) == 1:
        confirm(ledger, article_id, records[0])
    else:
        ledger.hold(article_id)
    return ledger.get(article_id)
