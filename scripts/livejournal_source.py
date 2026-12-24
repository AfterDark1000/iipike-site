"""Adapt approved site articles without Dzen-specific exclusions or CTA."""
import datetime as dt
import html
import json
import re
from urllib.parse import urljoin
from scripts.site_rich_text import markdown_to_blocks, render_blocks, image_asset, safe_href, strip_chatgpt_utm
from scripts.livejournal_delivery import payload

BASE = "https://iipike.ru/"


def article_payload(root, row, *, private=True):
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
    captions = {}
    for index, block in enumerate(blocks):
        if block["type"] == "image":
            asset = image_asset(block["src"])
            if not (root / asset).is_file():
                raise ValueError("Missing inline image")
            if block["alt"].strip():
                captions[index] = '<p><i>' + html.escape(block["alt"]) + '</i></p>'
    body = render_blocks(blocks, after_blocks=captions)
    primary = data.get("source_url")
    if primary != row.get("source_url"):
        raise ValueError("Inconsistent primary source")
    if primary:
        primary = strip_chatgpt_utm(safe_href(primary))
        label = data.get("source_title") or primary
        body += '<p>Первоисточник: <a href="' + html.escape(primary, quote=True) + '">' + html.escape(label) + '</a></p>'
    body = re.sub(r' (href|src)="([^"]*)"', lambda m: ' ' + m[1] + '="' +
                  html.escape(urljoin(source, html.unescape(m[2])), quote=True) + '"', body)
    body = '<p><img src="' + html.escape(urljoin(BASE, cover), quote=True) + '" alt="' + html.escape(row["title"], quote=True) + '"></p>' + body.replace("\n", "")
    when = dt.datetime.fromisoformat(row["published_at_utc"].replace("Z", "+00:00"))
    when = when.astimezone(dt.timezone(dt.timedelta(hours=5)))
    return source, payload(row["title"], body, source, when,
                           "искусственный интеллект, нейросети, ХПИИ", private=private)
