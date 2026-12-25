#!/usr/bin/env python3
"""Stage a ChatGPT-editor-approved story + its original artwork for iipike.ru.

This is NOT the experimental Gemini draft pipeline, and NOT Dzen crossposting.
No network requests, GitHub pushes, social dispatch or background publication.
The approved story arrives independently of the image from any ChatGPT chat.
Only an explicit --stage [--publish] on a release branch changes site files.
"""
import argparse
import datetime as dt
import hashlib
import json
from pathlib import Path
import re
import shutil
import sys
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from PIL import Image, UnidentifiedImageError

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from scripts.publish_approved_article import approved_article, publish, validated_vk_fields
from scripts.site_rubrics import RUBRICS
from scripts.site_rich_text import validate_blocks, markdown_to_blocks, IMAGE_SOURCE, IMAGE_LINE, image_asset, dzen_external_links, dzen_cta
from scripts.site_related import explicit_site_crosslinks
from scripts.site_topics import validate_topics, infer_topics, MAX_TOPICS
from scripts.site_entities import load_registry, validate_editor_entities

EDITORIAL_TZ = ZoneInfo("Asia/Yekaterinburg")
STORY_ID = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\Z")
COVER_EXTENSIONS = {"webp": "WEBP", "png": "PNG", "jpg": "JPEG", "jpeg": "JPEG"}
ALLOWED_FIELDS = {
    "schema_version", "id", "status", "approved_by", "approved_at", "title",
    "dzen_title", "dzen_cta", "summary", "vk_title", "vk_summary", "dzen_external_links", "rubric", "section", "source_url", "source_title",
    "event_date", "related_dzen_ids", "site_crosslinks", "paragraphs", "article_markdown", "topics", "companies", "products", "site_publish_at", "site_queue", "threads_queue_id", "x_queue_id",
}
MAX_IMAGE_BYTES = 16 * 1024 * 1024
MAX_INLINE_ILLUSTRATIONS = 24


def required_text(record, key, limit):
    val = record.get(key)
    if not isinstance(val, str) or not val.strip() or len(val) > limit:
        raise ValueError(f"Missing/invalid {key}")
    return val.strip()


def published_markdown_matches(original, published, story_id):
    """Allow only additive, story-local illustrations in published history.

    approved_article() has already checked the published Markdown/blocks and
    existence of every referenced local asset. Preserve every original block
    and its order byte-for-byte; no text, link, quote or old image may change.
    This exception is for the read-only audit of already published articles.
    """
    if original == published:
        return True
    if not isinstance(original, str) or not isinstance(published, str):
        return False
    before = original.split("\n\n")
    index = 0
    for block in published.split("\n\n"):
        if index < len(before) and block == before[index]:
            index += 1
            continue
        image = IMAGE_LINE.fullmatch(block)
        source = IMAGE_SOURCE.fullmatch(image.group("src")) if image else None
        if source is None or source.group("story") != story_id:
            return False
    return index == len(before)


def normalize_inbox_topics(values):
    """Treat topic order as priority; cap only valid, distinct editorial keys.

    Never hide an unknown or repeated key beyond the displayed limit. The
    canonical publisher still requires at most MAX_TOPICS, and the inbound
    story file (including its approved text) is never rewritten here.
    """
    if not isinstance(values, list) or len(values) <= MAX_TOPICS:
        return validate_topics(values)
    for key in values:
        validate_topics([key])
    if len(set(values)) != len(values):
        raise ValueError("Repeated topic key")
    return validate_topics(values[:MAX_TOPICS])


def validate_story(root, story_id, *, today=None, allow_published=False):
    if not isinstance(story_id, str) or len(story_id) > 72 or not STORY_ID.fullmatch(story_id):
        raise ValueError("Invalid stable editorial ID")
    path = root / "editorial_inbox" / "stories" / (story_id + ".json")
    if not path.is_file() or path.is_symlink():
        raise ValueError("Approved ChatGPT editorial story is missing")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or set(data) - ALLOWED_FIELDS:
        raise ValueError("Invalid or forbidden inbound story fields")
    if data.get("schema_version") != 1 or data.get("id") != story_id:
        raise ValueError("Wrong inbox schema or story ID")
    if data.get("status") != "editor_approved":
        raise ValueError("Text has not received explicit 'берём' approval")
    if data.get("approved_by") != "human_editor":
        raise ValueError("Approval must originate from the human editor")
    approval = dt.date.fromisoformat(required_text(data, "approved_at", 10))
    current = today or dt.datetime.now(EDITORIAL_TZ).date()
    if approval > current:
        raise ValueError("Approval date cannot be in the future")
    title = required_text(data, "title", 500)
    if title != required_text(data, "dzen_title", 500):
        raise ValueError("Dzen and site title must match for existing crosspost queue")
    validated_vk_fields(data)
    dzen_external_links(data)
    dzen_cta(data)
    if required_text(data, "rubric", 80) not in RUBRICS:
        raise ValueError("Unknown HPII rubric")
    for name, limit in (("summary", 1500), ("section", 120), ("source_title", 500)):
        required_text(data, name, limit)
    if "topics" in data:
        data["topics"] = normalize_inbox_topics(data["topics"])
    if "companies" in data or "products" in data:
        validate_editor_entities(load_registry(ROOT), data.get("companies"), data.get("products"))
    original = required_text(data, "source_url", 2000)
    u = urlsplit(original)
    if (u.scheme != "https" or not u.hostname or u.username or u.password or
            u.port not in (None, 443) or any(c.isspace() for c in original)):
        raise ValueError("Original source must be a safe HTTPS URL")
    if "site_queue" in data and data["site_queue"] != "priority":
        raise ValueError("site_queue may only be 'priority'; omit it for standard")
    if "site_publish_at" in data:
        from scripts.site_publication_queue import parse_slot
        parse_slot(data["site_publish_at"])
        if "site_queue" in data:
            raise ValueError("Choose either site_publish_at or site_queue, not both")
    if "event_date" in data:
        dt.date.fromisoformat(required_text(data, "event_date", 10))
    related = data.get("related_dzen_ids", [])
    if not isinstance(related, list) or len(related) > 4 or len(set(map(str, related))) != len(related):
        raise ValueError("Related article IDs must be a distinct list of at most four")
    if any(not isinstance(x, str) or not re.fullmatch(r"[0-9a-f]{24}", x) for x in related):
        raise ValueError("Related Dzen IDs must be canonical 24-hex values")
    for optional in ("threads_queue_id", "x_queue_id"):
        if optional in data and (not isinstance(data[optional], str) or
                                 not re.fullmatch(r"[a-zA-Z0-9_-]{8,72}", data[optional])):
            raise ValueError("Invalid stable social queue identifier: " + optional)
    # For new ChatGPT stories: the single verbatim Dzen Markdown body is
    # authoritative. Never ask the editor to hand-convert it into JSON blocks.
    # Old approved records with paragraphs remain fully backward-compatible.
    if "article_markdown" in data:
        if "paragraphs" in data:
            raise ValueError("Supply either verbatim article_markdown OR paragraphs, not both")
        blocks = markdown_to_blocks(data["article_markdown"])
    else:
        blocks = validate_blocks(data.get("paragraphs"), max_blocks=160, min_chars=400)
    for block in blocks:
        if block["type"] == "image" and IMAGE_SOURCE.fullmatch(block["src"]).group("story") != story_id:
            raise ValueError("Illustration must belong to the same approved story ID")
    entries = json.loads((root / "news.json").read_text(encoding="utf-8"))
    explicit_site_crosslinks(data, entries)
    published = next((x for x in entries if x.get("id") == story_id), None)
    has_page = (root / "articles" / story_id / "index.html").exists()
    if published or has_page:
        if not allow_published:
            raise ValueError("Story already published on the site")
        # A read-only audit of an already published inbox source is allowed,
        # but reject a changed title, source or missing approved source.
        if (not published or not has_page or
                published.get("title") != title or
                published.get("source_url") != original):
            raise ValueError("Published inbox record has changed since release")
        approved = approved_article(root, story_id)
        if ("article_markdown" in data and
                not published_markdown_matches(data["article_markdown"],
                                               approved.get("original_article_markdown",
                                                            approved.get("article_markdown")), story_id)):
            raise ValueError("Published editor Markdown differs from inbox original")
        if "companies" in data or "products" in data:
            selected = validate_editor_entities(
                load_registry(ROOT), data.get("companies"), data.get("products"))
            if (approved.get("companies", []), approved.get("products", [])) != selected:
                raise ValueError("Published entity choices differ from editor-approved record")
        if dzen_cta(approved) != dzen_cta(data):
            raise ValueError("Published Dzen CTA differs from approved inbox source")
        if dzen_external_links(approved) != dzen_external_links(data):
            raise ValueError("Published Dzen link policy differs from approved inbox source")
        if validated_vk_fields(approved) != validated_vk_fields(data):
            raise ValueError("Published VK editorial fields differ from approved inbox source")
        if approved.get("site_crosslinks", {}) != data.get("site_crosslinks", {}):
            raise ValueError("Site-only crosslink mapping differs from inbox original")
        if ("paragraphs" in data and
                approved.get("paragraphs") != data["paragraphs"]):
            raise ValueError("Published editor blocks differ from inbox original")
        return data
    # One press release may contain several separate newsworthy developments.
    # Reusing its source URL is valid; duplicate identity is the article ID
    # (guarded above) or an already-published identical headline.
    if any(isinstance(x.get("title"), str) and
           x["title"].casefold() == title.casefold() for x in entries):
        raise ValueError("Potential duplicate article title on the site")
    return data


def cover_info(root, story_id):
    base = root / "editorial_inbox" / "covers"
    candidates = [base / (story_id + "." + suffix) for suffix in COVER_EXTENSIONS]
    matched = [p for p in candidates if p.is_file()]
    if not matched:
        return None
    if len(matched) != 1 or matched[0].is_symlink():
        raise ValueError("Ambiguous or unsafe cover file for this exact story ID")
    path = matched[0]
    if not 15_000 <= path.stat().st_size <= MAX_IMAGE_BYTES:
        raise ValueError("Cover image too small or too large")
    try:
        with Image.open(path) as image:
            width, height = image.size
            actual_format = image.format
            image.verify()
    except (UnidentifiedImageError, OSError, SyntaxError) as exc:
        raise ValueError("Cover image cannot be decoded") from exc
    if actual_format != COVER_EXTENSIONS[path.suffix.lstrip(".")]:
        raise ValueError("Cover file extension does not match actual image data")
    if width < 780 or height < 430 or width * height > 40_000_000:
        raise ValueError("Cover does not have sufficient safe dimensions")
    if not 1.70 < width / height < 1.84:
        raise ValueError("Cover is not a proper 16:9 landscape (use a separate 4:5 version for IG)")
    return path, width, height



def illustrations_info(root, story_id, blocks):
    """Preflight all referenced images; never release a partial illustrated story."""
    found, missing = [], []
    for block in blocks:
        if block["type"] != "image":
            continue
        src = block["src"]
        match = IMAGE_SOURCE.fullmatch(src)
        if match is None or match.group("story") != story_id:
            raise ValueError("Illustration belongs to a different story")
        source = root / "editorial_inbox" / src
        if not source.is_file():
            missing.append(src)
            continue
        if source.is_symlink() or not 5_000 <= source.stat().st_size <= MAX_IMAGE_BYTES:
            raise ValueError("Unsafe illustration size or file type")
        try:
            with Image.open(source) as art:
                width, height, actual_format = *art.size, art.format
                art.verify()
        except (UnidentifiedImageError, OSError, SyntaxError) as exc:
            raise ValueError("Illustration cannot be decoded") from exc
        if actual_format != COVER_EXTENSIONS[source.suffix.lstrip(".")]:
            raise ValueError("Illustration extension does not match image bytes")
        if min(width, height) < 100 or width * height > 40_000_000:
            raise ValueError("Illustration dimensions are unsafe or too small")
        dest = root / image_asset(src)
        if (source, dest) not in found:
            found.append((source, dest))
    if len(found) + len(missing) > MAX_INLINE_ILLUSTRATIONS:
        raise ValueError(f"At most {MAX_INLINE_ILLUSTRATIONS} editorial illustrations per article")
    return found, missing


def stage(root, story_id, *, apply=False, now=None):
    """Validate independently delivered text+art, optionally create approved files.

    The publish timestamp is first assigned here, NOT at 'берём' time.
    Call only immediately before requesting a site release. The site becomes
    public only after site release branch is merged and Pages deploy succeeds.
    """
    current = now or dt.datetime.now(dt.timezone.utc)
    if current.tzinfo is None:
        raise ValueError("Release timestamp must carry a timezone")
    current = current.astimezone(dt.timezone.utc)
    data = validate_story(root, story_id, today=current.astimezone(EDITORIAL_TZ).date())
    art = cover_info(root, story_id)
    if art is None:
        print(f"AWAITING_COVER: {story_id} (article stored; cannot release yet)")
        return None
    cover, width, height = art
    blocks = (markdown_to_blocks(data["article_markdown"])
              if "article_markdown" in data else data["paragraphs"])
    illustrations, missing = illustrations_info(root, story_id, blocks)
    if missing:
        print(f"AWAITING_ILLUSTRATIONS: {story_id} ({', '.join(missing)})")
        return None
    dest_asset = root / "assets" / "editorial" / cover.name
    dest_json = root / "content" / "approved" / (story_id + ".json")
    if dest_asset.exists() or dest_json.exists() or any(dest.exists() for _, dest in illustrations):
        raise ValueError("Already staged: cannot overwrite a live or approved article")
    timestamp = current.strftime("%Y-%m-%dT%H:%M:%SZ")
    date = current.astimezone(EDITORIAL_TZ).date().isoformat()
    approved = {
        "slug": story_id, "status": "approved",
        "approved_by": "Редактор ХПИИ — подтверждено человеком",
        "approved_at": data["approved_at"],
        "title": data["title"], "summary": data["summary"],
        "rubric": data["rubric"], "section": data["section"],
        "source_url": data["source_url"], "source_title": data["source_title"],
        "published": date, "published_at_utc": timestamp,
        # Exact lane provenance for independent publication clocks.
        "site_release_mode": ("timed" if "site_publish_at" in data
                              else "priority" if data.get("site_queue") == "priority"
                              else "standard"),
        "cover": dest_asset.relative_to(root).as_posix(),
        "paragraphs": blocks,
        "related_dzen_ids": data.get("related_dzen_ids", []),
        "site_crosslinks": data.get("site_crosslinks", {}),
        # No editor busywork: source may optionally select validated keys,
        # otherwise the publisher assigns topics conservatively.
        "topics": (validate_topics(data["topics"]) if "topics" in data
                   else infer_topics(data["title"], data["summary"])),
    }
    if "companies" in data or "products" in data:
        companies, products = validate_editor_entities(
            load_registry(ROOT), data.get("companies"), data.get("products"))
        approved["companies"], approved["products"] = companies, products
    approved.update(validated_vk_fields(data))
    if "dzen_external_links" in data:
        approved["dzen_external_links"] = dzen_external_links(data)
    if "dzen_cta" in data:
        approved["dzen_cta"] = dzen_cta(data)
    if "article_markdown" in data:
        # Keep the unmodified source next to generated blocks for provenance
        # and parity validation by the actual publisher.
        approved["article_markdown"] = data["article_markdown"]
    if "event_date" in data:
        approved["event_date"] = data["event_date"]
    if not apply:
        print(f"READY_FOR_SITE_RELEASE: {story_id}, image={width}x{height}; no files changed")
        return approved
    dest_json.parent.mkdir(parents=True, exist_ok=True)
    dest_asset.parent.mkdir(parents=True, exist_ok=True)
    try:
        shutil.copyfile(cover, dest_asset)
        for src, dest in illustrations:
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dest)
        dest_json.write_text(json.dumps(approved, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        # Reuse the production publisher's entire provenance/date/text contract.
        approved_article(root, story_id)
    except Exception:
        dest_json.unlink(missing_ok=True)
        dest_asset.unlink(missing_ok=True)
        for _, dest in illustrations:
            dest.unlink(missing_ok=True)
        raise
    print(f"STAGED: {story_id} at {timestamp}; article not yet public")
    return approved


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("story_id", nargs="?", help="Stable story ID in editorial_inbox/stories/")
    parser.add_argument("--audit", action="store_true", help="Validate whole inbox without changing files")
    parser.add_argument("--stage", action="store_true", help="Explicitly create approved JSON and local cover")
    parser.add_argument("--publish", action="store_true", help="Also compile HTML and indexes in current branch")
    args = parser.parse_args()
    if args.publish and not args.stage:
        parser.exit(2, "--publish requires explicit --stage\n")
    if args.audit and (args.story_id or args.stage or args.publish):
        parser.exit(2, "--audit cannot be combined with one-story release options\n")
    if not args.audit and not args.story_id:
        parser.exit(2, "Provide story ID or --audit\n")
    try:
        if args.audit:
            stories = ROOT / "editorial_inbox" / "stories"
            covers = ROOT / "editorial_inbox" / "covers"
            seen = set()
            for item in sorted(stories.glob("*.json")):
                validate_story(ROOT, item.stem, allow_published=True)
                art = cover_info(ROOT, item.stem)
                entries = json.loads((ROOT / "news.json").read_text(encoding="utf-8"))
                already_public = any(x.get("id") == item.stem for x in entries)
                if art and not already_public:
                    data = json.loads(item.read_text(encoding="utf-8"))
                    blocks = (markdown_to_blocks(data["article_markdown"])
                              if "article_markdown" in data else data["paragraphs"])
                    _, missing = illustrations_info(ROOT, item.stem, blocks)
                else:
                    missing = []
                status = ("ALREADY_PUBLISHED" if already_public else
                          "AWAITING_COVER" if not art else
                          "AWAITING_ILLUSTRATIONS" if missing else "READY")
                print(status + ": " + item.stem)
                seen.add(item.stem)
            for suffix in COVER_EXTENSIONS:
                for item in sorted(covers.glob("*." + suffix)):
                    if item.stem not in seen:
                        print("COVER_AWAITING_ARTICLE: " + item.stem)
            print("INBOX_AUDIT_OK: " + str(len(seen)) + " approved text records")
            return
        try:
            approved = stage(ROOT, args.story_id, apply=args.stage)
        except (ValueError, KeyError, json.JSONDecodeError) as exc:
            if args.stage:
                parser.exit(3, f"Article staging validation rejected: {exc}\n")
            raise
        if approved is not None and args.publish:
            publish(ROOT, args.story_id, apply=False)
            publish(ROOT, args.story_id, apply=True)
    except (ValueError, OSError, KeyError, json.JSONDecodeError) as exc:
        parser.exit(1, f"Site-first release rejected: {exc}\n")


if __name__ == "__main__":
    main()
