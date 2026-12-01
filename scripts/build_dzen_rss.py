#!/usr/bin/env python3
"""Generate an independent full-text RSS feed for a future Dzen site connection.

Published iipike.ru news.json is the allowlist. The feed's full article HTML
comes from approved *original Dzen* Markdown, NOT site HTML with site links.
No Dzen API, browser, secrets or posting calls. This module can be used by
the existing site-first publisher in the same atomic reviewed commit.
"""
import argparse
import datetime as dt
from email.utils import format_datetime
from html import escape
import json
import io
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from scripts.site_rich_text import markdown_to_blocks, render_blocks, inline_html, image_asset

BASE = "https://iipike.ru"
FILE = "dzen-rss.xml"
CONFIG = Path("data/dzen_rss_export.json")
EXCLUSIONS = Path("data/dzen_rss_exclusions.json")
SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\Z")
CONTENT_NS = "http://purl.org/rss/1.0/modules/content/"
MAX_BYTES = 10_000_000
# A single chief-editor-requested draft-only acceptance fixture. Never a news
# record. Removing the fixture Markdown disables it without changing live GUIDs.
PILOT_ID = "dzen-rss-test-20261202"
PILOT_DIR = Path("lab/dzen-rss-test")
PILOT_SOURCE = PILOT_DIR / "pilot.md"
PILOT_TITLE = "ТЕСТ RSS ХПИИ — НЕ ПУБЛИКОВАТЬ (01)"
PILOT_DATE = "2026-12-01T19:19:00Z"
ALLOWED_COVERS = {".png": "image/png", ".jpg": "image/jpeg",
                  ".jpeg": "image/jpeg", ".webp": "image/webp"}
ARTICLE_URL = re.compile(r"articles/([a-z0-9]+(?:-[a-z0-9]+)*)/\Z")
ASSET_PATH = re.compile(r"assets/editorial/[a-zA-Z0-9_-]+\.(?:webp|png|jpg|jpeg)\Z")


def utc(value):
    if not isinstance(value, str) or not re.fullmatch(
            r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", value):
        raise ValueError("RSS timestamp must be an exact ISO UTC second")
    return dt.datetime.fromisoformat(value.replace("Z", "+00:00"))


def read_settings(root):
    # Minimal isolated publisher test roots do not carry the deployment config.
    # The only safe fallback is standby, never an implicit active cutover.
    path = root / CONFIG
    data = (json.loads(path.read_text(encoding="utf-8")) if path.is_file()
            else {"schema_version": 1, "mode": "standby",
                  "cutover_at_utc": None, "max_items": 40})
    if not isinstance(data, dict) or set(data) != {
            "schema_version", "mode", "cutover_at_utc", "max_items"}:
        raise ValueError("Invalid RSS export settings schema")
    if data["schema_version"] != 1 or data["mode"] not in ("standby", "active", "draft"):
        raise ValueError("Unknown RSS export mode")
    if type(data["max_items"]) is not int or not 1 <= data["max_items"] <= 100:
        raise ValueError("RSS export max_items must be 1..100")
    if data["mode"] in ("active", "draft"):
        utc(data["cutover_at_utc"])
    elif data["cutover_at_utc"] is not None:
        raise ValueError("Standby RSS must not declare a misleading cutover")
    return data


def excluded_ids(root):
    path = root / EXCLUSIONS
    if not path.is_file():
        return set()
    data = json.loads(path.read_text(encoding="utf-8"))
    if (not isinstance(data, dict) or set(data) != {"schema_version", "article_ids"}
            or data["schema_version"] != 1 or not isinstance(data["article_ids"], list)
            or any(not isinstance(x, str) or not SLUG.fullmatch(x) for x in data["article_ids"])
            or len(data["article_ids"]) != len(set(data["article_ids"]))):
        raise ValueError("Invalid Dzen manual exclusion list")
    return set(data["article_ids"])


def approved_dzen_source(root, row, *, staged=None, keep_linked=False):
    """Only completed site-first publications with approved original Markdown."""
    if not isinstance(row, dict):
        return None
    rel = row.get("url")
    matched = ARTICLE_URL.fullmatch(rel) if isinstance(rel, str) else None
    if not matched or row.get("id") != matched[1]:
        return None
    if row.get("dzen_id") or (row.get("site_first_dzen_id") and not keep_linked):
        # Historical imports are never exported. After the explicit draft
        # cutover, linked RSS items keep their stable GUID for corrections;
        # manually published exceptions are separately excluded by ID.
        return None
    stamp = row.get("published_at_utc")
    try:
        when = utc(stamp)
    except ValueError:
        return None
    slug = matched[1]
    source_path = root / "content" / "approved" / (slug + ".json")
    is_staged = staged is not None and staged.get("slug") == slug
    if not is_staged and (not source_path.is_file()
                          or not (root / rel / "index.html").is_file()):
        return None
    data = staged if is_staged else json.loads(source_path.read_text(encoding="utf-8"))
    if (data.get("slug") != slug or data.get("status") != "approved"
            or not isinstance(data.get("approved_by"), str) or not data["approved_by"]
            or data.get("title") != row.get("title")
            or data.get("published_at_utc") != stamp
            or not isinstance(data.get("article_markdown"), str)):
        return None
    # This is exact parity with the approved Dzen source, not a second rewrite.
    blocks = markdown_to_blocks(data["article_markdown"])
    if data.get("paragraphs") != blocks:
        raise ValueError("RSS source differs from editor-approved Markdown: " + slug)
    title = row["title"]
    if not 1 <= len(title) <= 200 or not isinstance(row.get("summary"), str):
        return None
    cover = row.get("cover", "")
    if not isinstance(cover, str) or not ASSET_PATH.fullmatch(cover):
        # Content still publishes on site; a malformed cover is not silently
        # exported to Dzen. Keep ordinary site publication unaffected.
        return None
    if data.get("cover") != cover:
        return None
    cover_path = root / cover
    if not cover_path.is_file() or cover_path.is_symlink():
        return None
    if cover_path.stat().st_size > 16 * 1024 * 1024:
        return None
    return when, data, blocks, cover_path


def cdata(text):
    # Well-formed even if editor text contains a literal CDATA terminator.
    return "<![CDATA[" + text.replace("]]>", "]]]]><![CDATA[>") + "]]>"


def plain_html(blocks):
    """Only safe editorial HTML; no site-only crosslink transformation."""
    html = render_blocks(blocks)
    html = re.sub(r' class="[^"]*"', "", html)
    html = html.replace(' target="_blank" rel="noopener noreferrer"', "")
    return html


def jpeg_copy(root, source, relative):
    """Prepare an immutable JPEG derivative, never modify the site original."""
    from PIL import Image, ImageOps
    target = root / relative
    if source.is_symlink() or not source.is_file():
        raise ValueError("Missing approved Dzen image: " + str(source))
    if target.is_symlink():
        raise ValueError("Unexpected Dzen image symlink")
    if target.is_file():
        contents = target.read_bytes()
        with Image.open(io.BytesIO(contents)) as existing:
            if existing.format != "JPEG" or existing.width < 700:
                raise ValueError("Invalid existing Dzen JPEG: " + str(target))
            existing.verify()
        return target, contents
    with Image.open(source) as original:
        frame = ImageOps.exif_transpose(original).convert("RGBA")
        if frame.width < 700:
            frame = frame.resize((700, max(1, round(frame.height * 700 / frame.width))),
                                 Image.Resampling.LANCZOS)
        rgb = Image.new("RGB", frame.size, "white")
        rgb.paste(frame, mask=frame.getchannel("A"))
        buffer = io.BytesIO()
        rgb.save(buffer, "JPEG", quality=90, optimize=True, progressive=False)
        return target, buffer.getvalue()


def draft_html(root, sid, blocks, images, *, pilot_formats=False):
    """Use the documented Dzen HTML subset and absolute media URLs."""
    def inline(value):
        return (inline_html(value)
                .replace('<strong>', '<b>').replace('</strong>', '</b>')
                .replace('<em>', '<i>').replace('</em>', '</i>')
                .replace(' target="_blank" rel="noopener noreferrer"', ''))
    parts = []
    table_number = 0
    for block in blocks:
        kind = block["type"]
        if kind == "image":
            source = image_asset(block["src"])
            if not source.startswith("assets/editorial/inline/" + sid + "/"):
                raise ValueError("Dzen image belongs to another article")
            relative = "assets/dzen/" + sid + "/inline-" + Path(source).name + ".jpg"
            target, contents = jpeg_copy(root, root / source, relative)
            images[target] = contents
            alt = escape(block["alt"], quote=True)
            parts.append('<figure><img src="' + BASE + "/" + relative + '" alt="' + alt
                         + '"><figcaption>' + alt + '</figcaption></figure>')
        elif kind == "lead":
            # A site lead is bold by CSS; RSS must express it explicitly.
            body = inline(block["text"]).replace("<b>", "").replace("</b>", "")
            parts.append("<p><b>" + body + "</b></p>")
        elif kind == "table":
            table_number += 1
            if pilot_formats and table_number == 2:
                # Deliberately test a native table ONLY in the isolated draft.
                def row_html(row, tag):
                    return "<tr>" + "".join("<"+tag+">"+inline(v)+"</"+tag+">" for v in row) + "</tr>"
                parts.append("<table><thead>" + row_html(block["headers"], "th")
                             + "</thead><tbody>" + "".join(row_html(row, "td") for row in block["rows"])
                             + "</tbody></table>")
                continue
            # Native tables are not in the Dzen RSS HTML allowlist. Preserve
            # every cell as an explicitly labelled text row, not raw table HTML.
            for row in block["rows"]:
                cells = [inline(header) + ": " + inline(value)
                         for header, value in zip(block["headers"], row)]
                parts.append("<p>" + " · ".join(cells) + "</p>")
        elif kind in ("ul", "ol"):
            # Dzen's list items do not support nested formatting.
            parts.append("<" + kind + ">" + "".join(
                "<li>" + (inline(item) if pilot_formats else re.sub(r"</?(?:b|i|u|s)>", "", inline(item))) + "</li>"
                for item in block["items"]) + "</" + kind + ">")
        elif kind == "quote":
            body = inline(block["text"])
            if block.get("attribution"):
                body += "</p><p>— " + inline(block["attribution"])
            parts.append("<blockquote><p>" + body + "</p></blockquote>")
        else:
            tag = kind if kind in ("h2", "h3") else "p"
            parts.append("<" + tag + ">" + inline(block["text"]) + "</" + tag + ">")
    return "\n".join(parts)


def pilot_item(root):
    """Return the fixed, explicitly enabled, noindex acceptance item and media."""
    source = root / PILOT_SOURCE
    if not source.is_file():
        return None, {}
    page = root / PILOT_DIR / "index.html"
    if source.is_symlink() or not page.is_file() or page.is_symlink():
        raise ValueError("RSS pilot reference page missing")
    if '<meta name="robots" content="noindex,nofollow,noarchive">' not in page.read_text(encoding="utf-8"):
        raise ValueError("RSS pilot reference page must be noindex")
    blocks = markdown_to_blocks(source.read_text(encoding="utf-8"))
    relative = "assets/dzen/" + PILOT_ID + "/cover.jpg"
    target, contents = jpeg_copy(root, root / "assets/editorial" / (PILOT_ID + ".webp"), relative)
    images = {target: contents}
    body = draft_html(root, PILOT_ID, blocks, images, pilot_formats=True)
    cover = BASE + "/" + relative
    url = BASE + "/" + PILOT_DIR.as_posix() + "/"
    full = ('<p><img src="' + cover + '" alt="' + escape(PILOT_TITLE, quote=True)
            + '"></p>\n' + body)
    item = ("<item><title>" + escape(PILOT_TITLE) + "</title><link>" + url
            + '</link><guid isPermaLink="true">' + url + "</guid><pubDate>"
            + format_datetime(utc(PILOT_DATE), usegmt=True)
            + "</pubDate><description>Служебная проверка RSS. Не публиковать.</description>"
            + "<category>native-draft</category><category>format-article</category>"
            + '<enclosure url="' + cover + '" length="' + str(len(contents))
            + '" type="image/jpeg"/><content:encoded>' + cdata(full)
            + "</content:encoded></item>")
    return item, images


def render_bundle(root, records, *, staged=None, settings=None):
    """Build deterministic RSS 2.0 for published site-first approved stories."""
    settings = settings or read_settings(root)
    if not isinstance(records, list):
        raise ValueError("RSS records must be a list")
    cutover = (utc(settings["cutover_at_utc"])
               if settings["mode"] in ("active", "draft") else None)
    draft = settings["mode"] == "draft"
    excluded = excluded_ids(root) if cutover else set()
    candidates = []
    seen = set()
    for row in records:
        sid = row.get("id") if isinstance(row, dict) else None
        if sid in seen:
            raise ValueError("Duplicate published story ID in Dzen export index")
        seen.add(sid)
        if sid in excluded:
            continue
        if cutover:
            try:
                if utc(row.get('published_at_utc')) < cutover:
                    continue
            except (ValueError, AttributeError):
                continue
        try:
            result = approved_dzen_source(root, row, staged=staged, keep_linked=draft)
        except (OSError, ValueError) as error:
            if not draft:
                raise
            print("::warning::DZEN_RSS_ITEM_SKIPPED " + str(sid) + ": " + str(error), file=sys.stderr)
            continue
        if result is None:
            continue
        when, data, blocks, cover_path = result
        if cutover and when < cutover:
            continue
        candidates.append((when, row["id"], row, blocks, cover_path))
    candidates.sort(key=lambda item: (item[0], item[1]), reverse=True)

    items = []
    images = {}
    for when, sid, row, blocks, cover_path in candidates[:settings["max_items"]]:
        url = BASE + "/" + row["url"]
        cover = BASE + "/" + row["cover"]
        length = cover_path.stat().st_size
        mime = ALLOWED_COVERS[cover_path.suffix.lower()]
        categories = ""
        if draft:
            # Derivatives are staged together with the feed and article.
            relative = "assets/dzen/" + sid + "/cover.jpg"
            try:
                target, contents = jpeg_copy(root, cover_path, relative)
                item_images = {target: contents}
                body = draft_html(root, sid, blocks, item_images)
            except (OSError, ValueError) as error:
                print("::warning::DZEN_RSS_ITEM_SKIPPED " + sid + ": " + str(error), file=sys.stderr)
                continue
            cover = BASE + "/" + relative
            length, mime = len(contents), "image/jpeg"
            images.update(item_images)
            categories = "<category>native-draft</category><category>format-article</category>"
        else:
            body = plain_html(blocks)
        full = ('<p><img src="' + escape(cover, quote=True)
                + '" alt="' + escape(row["title"], quote=True)
                + '"></p>\n' + body)
        items.append(
            "<item>"
            "<title>" + escape(row["title"]) + "</title>"
            "<link>" + escape(url) + "</link>"
            '<guid isPermaLink="true">' + escape(url) + "</guid>"
            "<pubDate>" + format_datetime(when, usegmt=True) + "</pubDate>"
            "<description>" + escape(row["summary"]) + "</description>"
            + categories +
            '<enclosure url="' + escape(cover, quote=True)
            + '" length="' + str(length) + '" type="' + mime + '"/>'
            "<content:encoded>" + cdata(full) + "</content:encoded>"
            "</item>"
        )
    # The pilot is an additional slot, never displacing real articles.
    # Respect the absolute maximum of 100 and never export it in active mode.
    if draft and len(items) < 100:
        try:
            pilot, pilot_images = pilot_item(root)
            if pilot:
                items.insert(0, pilot)
                images.update(pilot_images)
        except (OSError, ValueError) as error:
            print("::warning::DZEN_RSS_PILOT_SKIPPED " + str(error), file=sys.stderr)
    feed = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<rss version="2.0" xmlns:content="' + CONTENT_NS + '">'
        "<channel><title>Хроники Пикирующего ИИ</title>"
        "<link>" + BASE + "/</link>"
        "<description>Полные утверждённые статьи ХПИИ для RSS-трансляции в Дзен</description>"
        + ("<language>ru</language>" if draft else "<language>ru-RU</language>") +
        "".join(items) + "</channel></rss>\n"
    )
    if len(feed.encode("utf-8")) > MAX_BYTES:
        raise ValueError("Dzen RSS exceeds 10 MB limit")
    # Always parse the actual output rather than trusting string assembly.
    parsed = ET.fromstring(feed)
    exported = parsed.findall("./channel/item")
    if len(exported) != len(items):
        raise ValueError("RSS items count mismatch")
    for item in exported:
        if not item.findtext("{" + CONTENT_NS + "}encoded") or not item.findtext("pubDate"):
            raise ValueError("Full article or RFC-822 pubDate missing")
    return feed, images


def render(root, records, *, staged=None, settings=None):
    """Compatibility renderer for read-only callers; JPEGs must already exist."""
    xml, images = render_bundle(root, records, staged=staged, settings=settings)
    if any(not p.is_file() or p.read_bytes() != body for p, body in images.items()):
        raise ValueError("Dzen JPEG derivatives must be staged together with the feed")
    return xml


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--check", action="store_true", help="Check committed feed only")
    p.add_argument("--output", type=Path, default=ROOT / FILE)
    args = p.parse_args()
    records = json.loads((ROOT / "news.json").read_text(encoding="utf-8"))
    expected, images = render_bundle(ROOT, records)
    if args.check:
        if not args.output.is_file() or args.output.read_text(encoding="utf-8") != expected:
            p.exit(1, "Dzen RSS is stale: regenerate from approved site publications\n")
        if any(not p.is_file() or p.read_bytes() != body for p, body in images.items()):
            p.exit(1, "Dzen RSS JPEG missing or stale\n")
        print("Dzen RSS matches published approved site-first source")
    else:
        for path, contents in images.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            if not path.is_file() or path.read_bytes() != contents:
                path.write_bytes(contents)
        args.output.write_text(expected, encoding="utf-8")
        print("Dzen RSS ready:", args.output, "bytes:", len(expected.encode("utf-8")))


if __name__ == "__main__":
    main()
