"""Static, indexable homepage selection from articles actually published on iipike.ru."""
from html import escape
import json
from pathlib import Path
import re
from scripts.site_dossier import plan_home_dossier
from scripts.home_images import plan_home_images
from scripts.site_models_day import START as MODELS_START, END as MODELS_END
from scripts.site_rubrics import RUBRICS, publication_sort_key, publication_label

START = "<!-- HPII_PUBLISHED_SECTION_START -->"
END = "<!-- HPII_PUBLISHED_SECTION_END -->"
FOCUS_START = "<!-- HPII_FOCUS_SECTION_START -->"
FOCUS_END = "<!-- HPII_FOCUS_SECTION_END -->"
FOCUS_PATH = "data/home_focus.json"
FOCUS_RUBRICS = ("skynet", "what-are-you-doing", "quotes", "made-with-ai", "news")
COVER_PATTERN = re.compile(r"assets/[a-zA-Z0-9_/-]+\.(?:webp|png|jpg|jpeg|svg)\Z")
ID_PATTERN = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\Z")


def sorted_published(records):
    return sorted(records, key=publication_sort_key, reverse=True)



def load_focus_items(root):
    """Read curated article IDs. No draft, arbitrary URL or external link allowed."""
    path = Path(root) / FOCUS_PATH
    if not path.is_file():
        return []
    config = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(config, dict) or config.get("schema_version") != 1:
        raise ValueError("Unsupported homepage focus config")
    items = config.get("items")
    if not isinstance(items, list) or len(items) not in (0, 4):
        raise ValueError("Homepage focus must contain exactly four rubric picks, or be empty")
    seen = set()
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str):
            raise ValueError("Invalid homepage focus item")
        sid = item["id"]
        if not ID_PATTERN.fullmatch(sid) or len(sid) > 72 or sid in seen:
            raise ValueError("Invalid or repeated homepage focus ID")
        seen.add(sid)
        if item.get("kind") not in ("hot", "editor"):
            raise ValueError("Homepage focus kind must be hot or editor")
        if not isinstance(item.get("label"), str) or not 1 <= len(item["label"].strip()) <= 28:
            raise ValueError("Invalid homepage focus label")
        if set(item) - {"id", "kind", "label"}:
            raise ValueError("Focus picks are permanent: expiration fields are not allowed")
    return items


def public_home_rows(records):
    """The publisher passes only the canonical public catalog (including the
    atomically staged new article). Never consult drafts, the pool or old pins."""
    return [row for row in sorted_published(records)
            if ID_PATTERN.fullmatch(row.get("id", "")) and
            row.get("url") == "articles/" + row["id"] + "/" and
            COVER_PATTERN.fullmatch(row.get("cover", "")) and
            row.get("rubric", "news") in FOCUS_RUBRICS]


def latest_by_rubric(records):
    latest = {}
    for row in public_home_rows(records):
        latest.setdefault(row.get("rubric", "news"), row)
    return [latest[key] for key in FOCUS_RUBRICS if key in latest]


def image(row, *, eager=False):
    return ('<img src="' + escape(row["cover"], quote=True) +
            '" alt="Обложка: ' + escape(row["title"], quote=True) +
            '" width="640" height="360" loading="' + ("eager" if eager else "lazy") +
            '"' + (' fetchpriority="high"' if eager else ' decoding="async"') + '>')


def rubric(row):
    return '<span class="home2-rubric">' + escape(RUBRICS[row.get("rubric", "news")]["name"]) + '</span>'


def stamp(row):
    return '<time class="home2-time">' + escape(publication_label(row)) + '</time>'


def render_focus_section(records):
    cards = []
    selected = latest_by_rubric(records)
    has_fresh = any(row["id"] not in {r["id"] for r in selected}
                    for row in public_home_rows(records))
    for row in selected:
        cards.append(
            '<a class="home2-focus-card" data-rubric="' + row.get("rubric", "news") +
            '" href="' + escape(row["url"], quote=True) + '">' +
            image(row, eager=not cards and not has_fresh) +
            '<span class="home2-focus-copy">' + rubric(row) +
            '<strong class="home2-focus-title">' + escape(row["title"]) + '</strong>' +
            stamp(row) + '</span></a>')
    if not cards:
        return ""
    return (
        '  <section class="wrap home2-block" id="focus" aria-labelledby="home2-focus-heading">\n'
        '    <div class="home-section-head"><h2 id="home2-focus-heading">В фокусе</h2></div>\n'
        '    <div class="home2-focus-grid" data-count="' + str(len(cards)) + '">\n'
        + "\n".join(cards) + '\n    </div>\n  </section>')


def render_home_section(records):
    """Five most recent published stories not already in the focus strip."""
    pinned = {row["id"] for row in latest_by_rubric(records)}
    ordered = [row for row in public_home_rows(records) if row["id"] not in pinned][:5]
    lead = ""
    related = ""
    if ordered:
        row = ordered[0]
        lead = ('<a class="home2-lead" href="' + escape(row["url"], quote=True) + '">' +
                image(row, eager=True) + '<div class="home2-lead-copy">' + rubric(row) +
                stamp(row) + '<h3>' + escape(row["title"]) + '</h3><p>' +
                escape(row["summary"]) + '</p></div></a>')
        related = "\n".join(
            '<a class="home2-story" href="' + escape(r["url"], quote=True) + '">' +
            image(r) + '<div>' + rubric(r) + '<h3>' + escape(r["title"]) +
            '</h3>' + stamp(r) + '</div></a>' for r in ordered[1:])
    count = len(records)
    grid = ('<div class="home2-fresh-grid">' + lead +
            '<div class="home2-story-list">' + related + '</div></div>') if lead else ""
    return (
        '  <section class="wrap home2-block" id="archive" aria-labelledby="home2-fresh-heading">\n'
        '    <div class="home-section-head"><h2 id="home2-fresh-heading">Свежие публикации</h2>'
        f'<a class="home-text-link" href="articles/">Все {count} материалов ↗</a></div>\n'
        + grid + '\n  </section>')


def models_link():
    return ('<div class="wrap home2-models" id="models-day">'
            '<a href="models-of-day/">Подборки нейросетей <span aria-hidden="true">↗</span></a></div>')


def plan_home(existing_html, records, *, root=None, generate=False, regenerate=frozenset()):
    """Plan canonical homepage HTML and optional new derivatives without writes."""
    if root is None:
        root = Path(__file__).resolve().parents[1]
    for first, last in ((START, END), (FOCUS_START, FOCUS_END)):
        if existing_html.count(first) != 1 or existing_html.count(last) != 1:
            raise ValueError("Homepage section boundaries must be unique: " + first)
    outputs = {}
    updated = existing_html
    models_enabled = MODELS_START in existing_html or MODELS_END in existing_html
    sections = [(START, END, render_home_section(records)),
                (FOCUS_START, FOCUS_END, render_focus_section(records))]
    if models_enabled:
        if existing_html.count(MODELS_START) != 1 or existing_html.count(MODELS_END) != 1:
            raise ValueError('Models-of-day section boundaries must be unique')
        sections.append((MODELS_START, MODELS_END, models_link()))
    for first, last, section in sections:
        projected, images = plan_home_images(root, section, records, generate=generate,
                                            regenerate=regenerate)
        outputs.update(images)
        before, rest = updated.split(first, 1)
        _, after = rest.split(last, 1)
        updated = before + first + "\n" + projected + "\n" + last + after
    updated, images = plan_home_dossier(updated, records, root, generate=generate,
                                        regenerate=regenerate)
    outputs.update(images)
    return updated, outputs


def update_home(existing_html, records, *, root=None):
    """Read-only projection: use only already existing, validated derivatives."""
    return plan_home(existing_html, records, root=root)[0]
