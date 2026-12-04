"""Public, controlled company/product taxonomy for the static HPII site.

Only editor-curated published article IDs appear. No text scanning, external
requests, automatic publishing, or changes to approved story content.
"""
import argparse
from html import escape
import json
from pathlib import Path
from datetime import date
from itertools import groupby
import re
import unicodedata

from scripts.site_legal_notes import registry as legal_registry, annotate, NOTE_STYLE

ENTITY_KEY = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\Z")
ARTICLE_PATH = re.compile(r"articles/[a-z0-9]+(?:-[a-z0-9]+)*/\Z")
SAFE_COVER = re.compile(r"assets/[a-z0-9][a-z0-9/_-]*\.(?:webp|png|jpg|jpeg|svg)\Z")


def validate_public_registry(registry, records):
    """Separate public validation: historic articles may use local SVG covers.

    The experimental pilot's stricter JPEG/WebP/PNG contract is not relaxed.
    """
    if (not isinstance(registry, dict) or registry.get("schema_version") != 1
            or set(registry) != {"schema_version", "note", "companies", "products"}):
        raise ValueError("Invalid public entity registry schema")
    if not isinstance(registry["note"], str) or not registry["note"].strip():
        raise ValueError("Missing registry note")
    if not isinstance(records, list):
        raise ValueError("Published article index must be a list")
    known = {}
    for row in records:
        if not isinstance(row, dict) or not isinstance(row.get("id"), str):
            raise ValueError("Invalid published article record")
        if row["id"] in known:
            raise ValueError("Duplicate published article ID")
        known[row["id"]] = row
    companies = set()
    for kind in ("companies", "products"):
        entries = registry[kind]
        if not isinstance(entries, list) or not entries:
            raise ValueError("Expected nonempty controlled entity lists")
        keys = set()
        for entry in entries:
            required = ({"key", "name", "description", "article_ids"} if kind == "companies"
                        else {"key", "name", "description", "company", "article_ids"})
            if not isinstance(entry, dict) or set(entry) != required:
                raise ValueError("Unknown/invalid entity metadata fields")
            key = entry["key"]
            if not isinstance(key, str) or not ENTITY_KEY.fullmatch(key) or key in keys:
                raise ValueError("Invalid or duplicate entity key")
            keys.add(key)
            if not all(isinstance(entry.get(k), str) and entry[k].strip()
                       for k in ("name", "description")):
                raise ValueError("Missing entity name or description")
            ids = entry["article_ids"]
            if (not isinstance(ids, list) or not ids or
                    any(not isinstance(i, str) for i in ids) or
                    len(ids) != len(set(ids))):
                raise ValueError("Invalid/repeated curated article IDs")
            for article_id in ids:
                if article_id not in known:
                    raise ValueError("Unknown unpublished article " + article_id)
                row = known[article_id]
                if (row.get("url") != "articles/" + article_id + "/" or
                        not ARTICLE_PATH.fullmatch(row["url"])):
                    raise ValueError("Invalid published article path " + article_id)
                if not all(isinstance(row.get(k), str) and row[k]
                           for k in ("title", "summary", "published", "cover")):
                    raise ValueError("Incomplete published article " + article_id)
                if not SAFE_COVER.fullmatch(row["cover"]):
                    raise ValueError("Unsafe published article cover " + article_id)
                date.fromisoformat(row["published"])
        if kind == "companies":
            companies = keys
        elif any(entry["company"] not in companies for entry in entries):
            raise ValueError("Product must refer to a registered company")
    return known

from scripts.site_rubrics import publication_sort_key, publication_label, navigation, RUBRICS

ROOT = Path(__file__).resolve().parents[1]
BASE = "https://iipike.ru"
REGISTRY = "data/entity_registry.json"
ALIASES = "data/entity_aliases.json"


def load_registry(root=ROOT):
    return json.loads((Path(root) / REGISTRY).read_text(encoding="utf-8"))


def normalize_entity_name(value):
    """Exact, case-insensitive Unicode match; no guessing or fuzzy inference."""
    if not isinstance(value, str):
        raise ValueError("Entity name must be a string")
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def build_entity_lookup(registry, aliases):
    """Editorial lookup only. Approved metadata still requires canonical keys."""
    if (not isinstance(aliases, dict) or aliases.get("schema_version") != 1
            or set(aliases) != {"schema_version", "note", "companies", "products"}
            or not isinstance(aliases["note"], str) or not aliases["note"].strip()):
        raise ValueError("Invalid entity alias schema")
    lookup = {}
    for kind in ("companies", "products"):
        known = {row["key"] for row in registry[kind]}
        names = {}
        def add(name, target):
            normalized = normalize_entity_name(name)
            if not normalized or target not in known:
                raise ValueError("Invalid entity alias target or name")
            if normalized in names and names[normalized] != target:
                raise ValueError("Ambiguous entity alias: " + name)
            names[normalized] = target
        for row in registry[kind]:
            add(row["key"], row["key"])
            add(row["name"], row["key"])
        if not isinstance(aliases[kind], dict):
            raise ValueError("Invalid entity alias list")
        for name, target in aliases[kind].items():
            if not isinstance(target, str):
                raise ValueError("Invalid entity alias target")
            add(name, target)
        lookup[kind] = names
    return lookup


def load_entity_lookup(root=ROOT, registry=None):
    root = Path(root)
    if registry is None:
        registry = load_registry(root)
    aliases = json.loads((root / ALIASES).read_text(encoding="utf-8"))
    return build_entity_lookup(registry, aliases)


def resolve_entity_name(lookup, kind, value):
    """Return a canonical key or None. Never alter a story or candidate queue."""
    if kind not in ("companies", "products"):
        raise ValueError("Invalid entity kind")
    return lookup[kind].get(normalize_entity_name(value))


def entity_urls(registry):
    """Stable, allowlisted public URLs for sitemap generation."""
    return ([BASE + "/entities/"] +
            [BASE + "/entities/" + kind + "/" + entry["key"] + "/"
             for kind in ("companies", "products") for entry in registry[kind]])


def e(value):
    return escape(str(value), quote=True)


def icon_markup(key, prefix, *, large=False):
    if not isinstance(key, str) or not key.isascii() or not key.replace("-", "").isalnum():
        raise ValueError("Invalid icon key")
    css = " entity-emblem--lg" if large else ""
    return ('<span class="entity-emblem entity-emblem--' + e(key) + css + '">'
            '<img loading="lazy" decoding="async" src="' + prefix +
            'assets/entity-icons/' + e(key) + '.svg" alt=""></span>')


def shell(title, description, prefix, canonical, content):
    current = ' aria-current="page"' if canonical == BASE + "/entities/" else ''
    return f'''<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="theme-color" content="#f6f3eb"><meta name="description" content="{e(description)}"><link rel="canonical" href="{e(canonical)}"><meta property="og:title" content="{e(title)} — ХПИИ"><meta property="og:url" content="{e(canonical)}"><title>{e(title)} — ХПИИ</title><link rel="icon" href="{prefix}assets/icon.svg" type="image/svg+xml"><link rel="stylesheet" href="{prefix}assets/site.css"><link rel="stylesheet" href="{prefix}assets/entities.css"></head><body class="home-v1 rubric-r2 entity-r2"><header class="header"><div class="wrap bar"><a class="logo" href="{prefix}" aria-label="Хроники Пикирующего ИИ — главная"><span class="badge" aria-hidden="true">ХПИ</span><span>ХРОНИКИ<br>ПИКИРУЮЩЕГО ИИ<small>НОВОСТИ БЕЗ ИСТЕРИКИ</small></span></a><nav class="menu home-menu" aria-label="Основное меню"><a href="{prefix}articles/">Все статьи</a><a href="{prefix}briefs/">Коротко</a><a href="{prefix}dossier/">Досье</a><a href="{prefix}entities/"{current}>Компании и продукты</a></nav></div></header><div class="home-v1-rubrics"><div class="wrap"><nav class="rubric-navigation" aria-label="Рубрики">{navigation(prefix)}</nav></div></div><main class="wrap rubric-main">{content}</main><footer class="footer"><div class="wrap home-v1-footer"><span>Хроники Пикирующего ИИ · Новости без истерики</span><nav><a href="{prefix}registry/">Архив Дзена</a><a href="{prefix}drafts/">Лаборатория редакции</a><a href="{prefix}feed.xml">RSS</a></nav></div></footer><script defer src="{prefix}assets/social-footer.js"></script></body></html>
'''


def validate_editor_entities(registry, companies=None, products=None, *, compiled=False):
    """Validate reviewed keys only; never infer entities from freeform text.

    Existing approved stories may omit both arrays. Product ownership is
    structural metadata, so a selected product also selects its parent firm.
    """
    company_keys = {row["key"] for row in registry["companies"]}
    product_owners = {row["key"]: row["company"] for row in registry["products"]}
    normalized = {}
    for kind, raw, known in (("companies", companies, company_keys),
                             ("products", products, set(product_owners))):
        if raw is None:
            raw = []
        if (not isinstance(raw, list) or len(raw) > (6 if compiled and kind == "companies" else 4) or
                any(not isinstance(key, str) or key not in known for key in raw) or
                len(raw) != len(set(raw))):
            raise ValueError("Unknown, repeated or excessive editorial " + kind)
        normalized[kind] = list(raw)
    if compiled:
        owners = {product_owners[key] for key in normalized["products"]}
        if len(set(normalized["companies"]) - owners) > 4:
            raise ValueError("Too many explicit companies in compiled editorial metadata")
    for key in normalized["products"]:
        owner = product_owners[key]
        if owner not in normalized["companies"]:
            normalized["companies"].append(owner)
    if len(normalized["companies"]) > 6:
        raise ValueError("Too many companies including product developers")
    return normalized["companies"], normalized["products"]


def append_editor_entities(registry, slug, companies=None, products=None, *, compiled=False):
    """Return a new validated registry; never mutate published history in place."""
    from copy import deepcopy
    if not isinstance(slug, str) or not ENTITY_KEY.fullmatch(slug):
        raise ValueError("Invalid article ID for entity assignment")
    selected_companies, selected_products = validate_editor_entities(
        registry, companies, products, compiled=compiled)
    updated = deepcopy(registry)
    for kind, keys in (("companies", selected_companies),
                       ("products", selected_products)):
        for item in updated[kind]:
            if slug in item["article_ids"]:
                raise ValueError("Article already assigned in entity registry: " + slug)
            if item["key"] in keys:
                item["article_ids"].append(slug)
    return updated


def render_article_entity_nav(slug, registry):
    """Return links for explicitly curated assignments, never inferred matches.

    Links appear only when the article ID is listed in the manually reviewed
    public registry. No content or editorial Markdown is consulted.
    """
    links = []
    for kind in ("companies", "products"):
        for entry in registry[kind]:
            if slug not in entry["article_ids"]:
                continue
            link = "../../entities/" + kind + "/" + entry["key"] + "/"
            icon = "../../assets/entity-icons/" + entry["key"] + ".svg"
            links.append(
                '<a href="' + e(link) + '">'
                '<img src="' + e(icon) + '" alt="" loading="lazy">'
                + e(entry["name"]) + '</a>'
            )
    if not links:
        return ""
    return (
        '<nav class="article-entity-links" aria-label="Компании и продукты статьи">'
        '<span class="article-entity-links-label">Компании и продукты</span>'
        + "".join(links) + '</nav>'
    )


def inject_article_entity_nav(page, slug, registry):
    """One-time navigation-only upgrade of existing published article HTML.

    The literal HTML from the cover onward is preserved byte-for-byte.
    Only the article-title header and a scoped style link may change.
    """
    nav = render_article_entity_nav(slug, registry)
    if not nav:
        return page
    css = '<link rel="stylesheet" href="../../assets/entities.css">'
    if 'class="article-entity-links"' in page:
        if page.count(nav) != 1 or page.count(css) != 1:
            raise ValueError("Unrecognized pre-existing company/product nav: " + slug)
        return page
    cover = '<figure class="cover">'
    if page.count(cover) != 1:
        raise ValueError("Unexpected article-cover boundary: " + slug)
    start, end = page.split(cover, 1)
    if start.count('<div class="article-title">') != 1:
        raise ValueError("Unexpected article title layout: " + slug)
    close = '</div>'
    if not start.rstrip().endswith(close):
        raise ValueError("Article header does not end at cover: " + slug)
    idx = start.rfind(close)
    start = start[:idx] + nav + start[idx:]
    if css in start:
        raise ValueError("Company/product stylesheet already present: " + slug)
    base_css = '<link rel="stylesheet" href="../../assets/site.css">'
    if start.count(base_css) != 1:
        raise ValueError("Missing article base stylesheet: " + slug)
    start = start.replace(base_css, base_css + '\n' + css, 1)
    return start + cover + end

def catalog_legal_groups(keys):
    """Catalog keys are curated identities, never a substring match."""
    return dict((group, note) for group, note, entity, _, _ in legal_registry()
                if entity in keys)


def catalog_legal_notes(keys):
    try:
        return "".join('<p class="article-legal-note" style="' + NOTE_STYLE + '">* ' +
                       e(note) + '</p>' for note in catalog_legal_groups(keys).values())
    except Exception:
        # Do not interrupt a release over optional catalog decoration.
        return ""


def catalog_marker(key):
    return '<sup aria-hidden="true">*</sup>' if catalog_legal_notes({key}) else ""


def render_index(registry):
    sections = []
    for kind, title, limit in (("companies", "Компании", 12), ("products", "Продукты", 9)):
        items = sorted(registry[kind], key=lambda entry: (entry["name"].casefold(), entry["key"]))
        ranked = sorted(items, key=lambda entry: (-len(entry["article_ids"]), entry["name"].casefold(), entry["key"]))
        featured = ranked[:limit]
        featured_keys = {entry["key"] for entry in featured}
        remaining = [entry for entry in items if entry["key"] not in featured_keys]

        def links(entries):
            return "".join(
                '<a class="topic-index-link entity-tile" href="' +
                kind + '/' + e(entry["key"]) + '/">' +
                icon_markup(entry["key"], "../") +
                '<span class="entity-tile__copy"><strong>' + e(entry["name"]) +
                '</strong>' + catalog_marker(entry["key"]) + '<span>Материалов: ' + str(len(entry["article_ids"])) +
                '</span></span></a>'
                for entry in entries
            )

        extra = ""
        if remaining:
            extra = (
                '<details class="entity-more" data-entity-more>'
                '<summary><span class="entity-more-closed">Показать остальные (' +
                str(len(remaining)) + ')</span><span class="entity-more-open">Свернуть список</span>'
                '<span class="entity-more-arrow" aria-hidden="true">⌄</span></summary>'
                '<nav class="topic-index-grid" aria-label="' + title + ' — остальные">' +
                links(remaining) + '</nav></details>'
            )
        sections.append(
            '<section data-entity-section><h2>' + title + ' — ' + str(len(items)) + '</h2>'
            '<nav class="topic-index-grid" data-entity-featured aria-label="' + title + ' — популярные">' +
            links(featured) + '</nav>' + extra + '</section>'
        )
    total = len(registry["companies"]) + len(registry["products"])
    content = (
        '<div class="rubric-head"><div><span class="rubric-kicker">ХПИИ / Каталог</span>'
        '<h1>Компании и продукты</h1>'
        '<p class="rubric-deck">Новости об участниках индустрии ИИ. '
        'В каталог попадают только материалы с подтверждённой редакцией связью; '
        'сначала показаны лидеры по числу материалов.</p></div><span class="rubric-count">Названий: ' + str(total) + '</span></div>'
        '<div class="entity-search" role="search">'
        '<label for="entity-filter">Найти компанию или продукт</label>'
        '<input id="entity-filter" type="search" autocomplete="off" '
        'placeholder="Например, NVIDIA, Claude, Grok">'
        '<p id="entity-filter-status" aria-live="polite">В справочнике ' +
        str(total) + ' названий · поиск по всему каталогу</p></div>' + "".join(sections)
        + catalog_legal_notes({entry["key"] for kind in ("companies", "products") for entry in registry[kind]})
        + '<script defer src="../assets/entity-search.js"></script>'
    )
    return shell("Компании и продукты",
                 "Новости компаний и продуктов ИИ: Google, OpenAI, Anthropic, Adobe, Disney, Grok и другие.",
                 "../", BASE + "/entities/", content)

def render_company_products(entry, products, prefix):
    """Only registered products belonging to this exact company."""
    owned = sorted((p for p in products if p["company"] == entry["key"]),
                   key=lambda p: (p["name"].casefold(), p["key"]))
    if not owned:
        return ""
    links = "".join(
        '<a class="entity-product-link" href="../../products/' + e(p["key"]) + '/">'
        + icon_markup(p["key"], prefix) + '<span>' + e(p["name"]) + '</span></a>'
        for p in owned)
    return ('<section class="entity-company-products" aria-labelledby="company-products-title">'
            '<h2 id="company-products-title">Продукты компании</h2>'
            '<nav class="entity-product-grid" aria-label="Продукты компании">'
            + links + '</nav></section>')


def render_entity(kind, entry, records, companies, products=()):
    if kind not in ("companies", "products"):
        raise ValueError("Invalid entity type")
    prefix = "../../../"
    rows = sorted((records[article_id] for article_id in entry["article_ids"]),
                  key=publication_sort_key, reverse=True)

    def card(row):
        label = publication_label(row)
        _, _, time = label.partition(" · ")
        rubric = row.get("rubric", "news")
        return (
            f'<a class="archive-card" href="{prefix}{e(row["url"])}">'
            f'<span class="rubric-time" aria-label="{e(label)}">{e(time)}</span>'
            f'<img loading="lazy" src="{prefix}{e(row["cover"])}" alt="Обложка статьи">'
            f'<div class="rubric-copy"><h3>{e(row["title"])}</h3>'
            f'<small class="date"><span class="archive-rubric" data-rubric="{e(rubric)}">{e(RUBRICS[rubric]["name"])}</span></small>'
            f'<p>{e(row["summary"])}</p></div>'
            '<span class="rubric-arrow" aria-hidden="true">↗</span></a>'
        )

    days = []
    for day, group in groupby(rows, key=lambda r: publication_label(r).partition(" · ")[0]):
        days.append('<section class="rubric-day"><h2 class="rubric-day-title">' +
                    e(day) + '</h2><div class="rubric-day-list">' +
                    "\n".join(card(row) for row in group) + '</div></section>')
    cards = "\n".join(days)
    owner = (
        '<p class="entity-owner">Разработчик: <a href="../../companies/' +
        e(entry["company"]) + '/">' + e(companies[entry["company"]]) + '</a></p>'
        if kind == "products" else ""
    )
    owned_products = render_company_products(entry, products, prefix) if kind == "companies" else ""
    category = "Компания" if kind == "companies" else "Продукт"
    legal_keys = {entry["key"], entry.get("company", "")}
    legal_notes = catalog_legal_notes(legal_keys)
    deck = e(entry["description"])
    if legal_notes:
        deck_and_owner, _ = annotate('<p class="rubric-deck">' + deck + '</p>' + owner,
                                      entry["name"], companies.get(entry.get("company"), ""))
    else:
        deck_and_owner = '<p class="rubric-deck">' + deck + '</p>' + owner
    content = (
        '<div class="rubric-head entity-detail-head"><div><a class="entity-back" href="../../">← Компании и продукты</a>'
        '<span class="rubric-kicker">ХПИИ / ' + category + '</span>'
        '<div class="entity-hero">' + icon_markup(entry["key"], prefix, large=True) +
        '<div><h1>' + e(entry["name"]) + '</h1>' + deck_and_owner +
        '</div></div></div><span class="rubric-count">Материалов: ' +
        str(len(rows)) + '</span></div>' + owned_products + cards + legal_notes
    )
    url = BASE + "/entities/" + kind + "/" + entry["key"] + "/"
    return shell(entry["name"], entry["description"], prefix, url, content)


def render_all_entities(records, root=ROOT, registry=None):
    """Build public pages from the exact registry selected for this release."""
    root = Path(root)
    if registry is None:
        registry = load_registry(root)
    known = validate_public_registry(registry, records)
    companies = {x["key"]: x["name"] for x in registry["companies"]}
    outputs = {root / "entities" / "index.html": render_index(registry)}
    for kind in ("companies", "products"):
        for entry in registry[kind]:
            from scripts.site_rubrics import paginate_listing
            outputs.update(paginate_listing(
                root / "entities" / kind / entry["key"] / "index.html",
                render_entity(kind, entry, known, companies, registry["products"])))
    return outputs


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    rows = json.loads((ROOT / "news.json").read_text(encoding="utf-8"))
    for path, content in render_all_entities(rows, ROOT).items():
        if args.check:
            if not path.is_file() or path.read_text(encoding="utf-8") != content:
                parser.exit(1, "Entity page outdated: " + str(path) + "\n")
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
    print("Public entity catalog checked" if args.check else "Public entity catalog updated")


if __name__ == "__main__":
    main()
