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
from scripts.dzen_table_images import table_images, table_links
from scripts.social_release_delay import rss_watermark, dzen_admitted_ids
from scripts.site_legal_notes import dzen_body, TextRuns

BASE = "https://iipike.ru"
FILE = "dzen-rss.xml"
CONFIG = Path("data/dzen_rss_export.json")
EXCLUSIONS = Path("data/dzen_rss_exclusions.json")
SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\Z")
CONTENT_NS = "http://purl.org/rss/1.0/modules/content/"
MAX_BYTES = 10_000_000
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


def draft_html(root, sid, blocks, images):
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
                         + '">' + ('<figcaption>' + alt + '</figcaption>'
                                    if block["alt"].strip() else '') + '</figure>')
        elif kind == "lead":
            # A site lead is bold by CSS; RSS must express it explicitly.
            body = inline(block["text"]).replace("<b>", "").replace("</b>", "")
            parts.append("<p><b>" + body + "</b></p>")
        elif kind == "table":
            table_number += 1
            # Real draft test 01 confirmed images work, native tables do not.
            try:
                pages = table_images(root, sid, block, table_number)
            except (OSError, ValueError) as error:
                print("::warning::DZEN_TABLE_TEXT_FALLBACK " + sid + ": " + str(error), file=sys.stderr)
                for row in block["rows"]:
                    cells = [inline(header) + ": " + inline(value)
                             for header, value in zip(block["headers"], row)]
                    parts.append("<p>" + " · ".join(cells) + "</p>")
                continue
            for i, (target, contents) in enumerate(pages, 1):
                images[target] = contents
                caption = "Таблица " + str(table_number)
                if len(pages) > 1:
                    caption += " — часть " + str(i) + " из " + str(len(pages))
                src = BASE + "/" + target.relative_to(root).as_posix()
                parts.append('<figure><img src="' + src + '" alt="' + caption
                             + '"><figcaption>' + caption + '</figcaption></figure>')
            links = table_links(block)
            if links:
                parts.append("<p>Ссылки из таблицы: " + " · ".join(
                    '<a href="' + escape(url, quote=True) + '">' + escape(url) + '</a>'
                    for url in links) + "</p>")
        elif kind in ("ul", "ol"):
            # Real draft test 01 confirmed nested emphasis and links.
            parts.append("<" + kind + ">" + "".join(
                "<li>" + inline(item) + "</li>" for item in block["items"]) + "</" + kind + ">")
        elif kind == "quote":
            body = inline(block["text"])
            if block.get("attribution"):
                body += "</p><p>— " + inline(block["attribution"])
            parts.append("<blockquote><p>" + body + "</p></blockquote>")
        else:
            tag = kind if kind in ("h2", "h3") else "p"
            parts.append("<" + tag + ">" + inline(block["text"]) + "</" + tag + ">")
    return "\n".join(parts)


# Temporary, explicitly requested draft-only acceptance fixture.
LEGAL_PILOT_SOURCE = Path("lab/dzen-rss-test/legal-02.md")
LEGAL_PILOT_PAGE = Path("lab/dzen-rss-test/legal-02.html")
LEGAL_PILOT_TITLE = "ТЕСТ RSS ХПИИ — НЕ ПУБЛИКОВАТЬ (02): Meta"
LEGAL_PILOT_DATE = "2026-12-04T19:34:42Z"
LEGAL_PILOT_COVER = "assets/dzen/dzen-rss-test-20261202/cover.jpg"


def legal_pilot_item(root):
    source, page, cover_path = (root / LEGAL_PILOT_SOURCE, root / LEGAL_PILOT_PAGE,
                                root / LEGAL_PILOT_COVER)
    if not source.is_file():
        return None
    if any(p.is_symlink() or not p.is_file() for p in (source, page, cover_path)):
        raise ValueError("Missing isolated legal pilot fixture")
    if '<meta name="robots" content="noindex,nofollow,noarchive">' not in page.read_text(encoding="utf-8"):
        raise ValueError("Legal pilot page must be noindex")
    blocks = markdown_to_blocks(source.read_text(encoding="utf-8"))
    if any(block["type"] in ("image", "table") for block in blocks):
        raise ValueError("Legal pilot must not generate new images")
    body = dzen_body(draft_html(root, "dzen-rss-test-20261202", blocks, {}),
                     LEGAL_PILOT_TITLE)
    cover, url = BASE + "/" + LEGAL_PILOT_COVER, BASE + "/" + LEGAL_PILOT_PAGE.as_posix()
    full = ('<p><img src="' + cover + '" alt="' + escape(LEGAL_PILOT_TITLE, quote=True)
            + '"></p>\n' + body)
    return ("<item><title>" + escape(LEGAL_PILOT_TITLE) + "</title><link>" + url
            + '</link><guid isPermaLink="true">' + url + "</guid><pubDate>"
            + format_datetime(utc(LEGAL_PILOT_DATE), usegmt=True)
            + "</pubDate><description>Служебная проверка юридических сносок. Не публиковать.</description>"
            + "<category>native-draft</category><category>format-article</category>"
            + '<enclosure url="' + cover + '" length="' + str(cover_path.stat().st_size)
            + '" type="image/jpeg"/><content:encoded>' + cdata(full)
            + "</content:encoded></item>")


def render_bundle(root, records, *, staged=None, settings=None):
    """Build deterministic RSS 2.0 for published site-first approved stories."""
    settings = settings or read_settings(root)
    if not isinstance(records, list):
        raise ValueError("RSS records must be a list")
    cutover = (utc(settings["cutover_at_utc"])
               if settings["mode"] in ("active", "draft") else None)
    draft = settings["mode"] == "draft"
    excluded = excluded_ids(root) if cutover else set()
    watermark = rss_watermark(root, "dzen") if cutover else None
    early_ids = dzen_admitted_ids(root) if watermark is not None else set()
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
        if watermark is not None and when > watermark and sid not in early_ids:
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
        # Native-draft tables are JPEGs: include their visible cell text for
        # note detection, but never rewrite or regenerate the image itself.
        table_text = "\n".join(text for block in blocks if block["type"] == "table"
                               for cell in [*block["headers"], *(v for r in block["rows"] for v in r)]
                               for _, text, _ in TextRuns(inline_html(cell)).runs)
        body = dzen_body(body, row["title"], row["summary"] + "\n" + table_text)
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
    # Additional slot: never displace a real draft, never export in active mode.
    if draft and len(items) < 100:
        try:
            pilot = legal_pilot_item(root)
            if pilot:
                items.insert(0, pilot)
        except (OSError, ValueError) as error:
            print("::warning::DZEN_LEGAL_PILOT_SKIPPED " + str(error), file=sys.stderr)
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
