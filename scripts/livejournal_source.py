"""Adapt approved site articles without Dzen-specific exclusions or CTA."""
import base64
import datetime as dt
import html
import json
import re
from urllib.parse import urljoin
from scripts.site_rich_text import markdown_to_blocks, render_blocks, image_asset
from scripts.livejournal_delivery import payload, lj_inline_images
from scripts.livejournal_tags import article_tags

BASE = "https://iipike.ru/"


def site_link_map(data):
    """Use only the human-approved Dzen ID -> site slug crosslinks."""
    mapping = data.get("site_crosslinks", {})
    if not isinstance(mapping, dict):
        raise ValueError("Invalid site crosslinks")
    links = {}
    for dzen_id, slug in mapping.items():
        if not isinstance(dzen_id, str) or not re.fullmatch(r"[0-9a-fA-F]{24}", dzen_id):
            raise ValueError("Invalid crosslink Dzen ID")
        if not isinstance(slug, str) or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug):
            raise ValueError("Invalid crosslink site slug")
        token = base64.urlsafe_b64encode(bytes.fromhex(dzen_id)).decode("ascii")
        links["https://dzen.ru/a/" + token] = BASE + "articles/" + slug + "/"
    return links


def article_payload(root, row, *, private=True, registry=None):
    slug = row["id"]
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug):
        raise ValueError("Invalid article ID")
    relative = "articles/" + slug + "/"
    if row.get("url") != relative or not (root / relative / "index.html").is_file():
        raise ValueError("Missing published site article")
    data = json.loads((root / "content" / "approved" / (slug + ".json")).read_text(encoding="utf-8"))
    if (data.get("slug") != slug or data.get("status") != "approved"
            or not data.get("approved_by") or data.get("title") != row.get("title")
            or data.get("published_at_utc") != row.get("published_at_utc")):
        raise ValueError("Unapproved or inconsistent source")
    blocks = markdown_to_blocks(data["article_markdown"])
    if blocks != data.get("paragraphs"):
        raise ValueError("Approved block mismatch")
    cover = row["cover"]
    if not isinstance(cover, str) or not re.fullmatch(r"assets/editorial/[a-zA-Z0-9_-]+\.(?:webp|png|jpg|jpeg)", cover):
        raise ValueError("Invalid cover path")
    if data.get("cover") != cover or not (root / cover).is_file():
        raise ValueError("Missing or inconsistent cover")
    source = urljoin(BASE, relative)
    # The approved block sequence starts with a lead. Keep the cover and lead
    # visible in the journal; collapse everything after the lead.
    inserts = {0: '<lj-cut text="Читать дальше">'}
    for index, block in enumerate(blocks):
        if block["type"] == "image":
            asset = image_asset(block["src"])
            if not (root / asset).is_file():
                raise ValueError("Missing inline image")
            if block["alt"].strip():
                inserts[index] = '<p><i>' + html.escape(block["alt"]) + '</i></p>'
    body = render_blocks(blocks, site_links=site_link_map(data), after_blocks=inserts) + "</lj-cut>"
    body = lj_inline_images(body)
    primary = data.get("source_url")
    if primary != row.get("source_url"):
        raise ValueError("Inconsistent primary source")
    body = re.sub(r' (href|src)="([^"]*)"', lambda m: ' ' + m[1] + '="' +
                  html.escape(urljoin(source, html.unescape(m[2])), quote=True) + '"', body)
    body = '<p><img src="' + html.escape(urljoin(BASE, cover), quote=True) + '" alt="' + html.escape(row["title"], quote=True) + '"></p>' + body.replace("\n", "")
    when = dt.datetime.fromisoformat(row["published_at_utc"].replace("Z", "+00:00"))
    when = when.astimezone(dt.timezone(dt.timedelta(hours=5)))
    return source, payload(row["title"], body, source, when,
                           article_tags(data, registry), private=private)
