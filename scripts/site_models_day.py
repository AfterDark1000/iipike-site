"""Static production edition of the N1 models-of-the-day design."""
from html import escape
from pathlib import Path
import re
from scripts.site_rubrics import publication_sort_key, publication_date

START = "<!-- HPII_MODELS_DAY_START -->"
END = "<!-- HPII_MODELS_DAY_END -->"
ARCHIVE = Path("models-of-day/index.html")
ID = re.compile(r"ai-models-(?:of-)?day-[a-z0-9]+(?:-[a-z0-9]+)*\Z")
COVER = re.compile(r"assets/editorial/[a-zA-Z0-9_-]+\.(?:webp|png|jpg|jpeg)\Z")
SERIES_TITLE = re.compile(r"^Нейросети (?:дня|недели)(?:[,: —–]|$)", re.I)
TITLE = re.compile(r"^Нейросети (?:дня|недели),\s*(.+?)\s+г\.\s*:\s*(.+)$", re.I)


def model_rows(records):
    return sorted((r for r in records if ID.fullmatch(r.get("id", ""))
                   and r.get("url") == "articles/" + r["id"] + "/"
                   and COVER.fullmatch(r.get("cover", ""))
                   and SERIES_TITLE.match(r.get("title", ""))),
                  key=publication_sort_key, reverse=True)


def cards(rows, archive=False):
    parts = []
    for row in rows:
        match = TITLE.fullmatch(row["title"])
        period, title = match.groups() if match else (publication_date(row["published"]), row["title"])
        prefix = "/" if archive else ""
        summary = "<p>" + escape(row["summary"]) + "</p>" if archive else ""
        parts.append('<a class="models-day-card" href="' + prefix + escape(row["url"], quote=True)
                     + '"><img src="' + prefix + escape(row["cover"], quote=True)
                     + '" alt="Обложка: ' + escape(row["title"], quote=True)
                     + '" width="1600" height="900" loading="lazy" decoding="async"><div>'
                     + '<span class="models-day-period">' + escape(period) + '</span><h3>'
                     + escape(title) + '</h3>' + summary + '</div></a>')
    return "\n".join(parts)


def home_section(records, pinned=()):
    rows = [r for r in model_rows(records) if r["id"] not in pinned][:3]
    if not rows:
        return ""
    return ('<section class="wrap models-day" id="models-day" aria-labelledby="models-day-heading">'
            '<div class="home-section-head"><h2 id="models-day-heading">Нейросети дня</h2>'
            '<a class="home-text-link" href="models-of-day/">Все выпуски ↗</a></div>'
            '<p class="models-day-intro">Новые модели, инструменты и необычные возможности нейросетей — в регулярных выпусках ХПИИ.</p>'
            '<div class="models-day-grid">' + cards(rows) + '</div></section>')


def render_archive(records):
    return ('''<!doctype html>
<html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Нейросети дня — все выпуски ХПИИ</title><meta name="description" content="Все выпуски редакционной серии ХПИИ: новые модели, инструменты, исследования и релизы нейросетей.">
<link rel="canonical" href="https://iipike.ru/models-of-day/"><link rel="stylesheet" href="/assets/site.css"><link rel="stylesheet" href="/assets/models-day.css">
<link rel="icon" href="/assets/icon.svg" type="image/svg+xml"></head>
<body class="home-page home-v1"><header class="header"><div class="wrap bar"><a class="logo" href="/"><span class="badge">ХПИ</span><span>ХРОНИКИ<br>ПИКИРУЮЩЕГО ИИ<small>НОВОСТИ БЕЗ ИСТЕРИКИ</small></span></a>
<nav class="menu"><a href="/">Главная</a><a href="/articles/">Все статьи</a></nav></div></header>
<main id="content"><section class="wrap models-day models-day-archive"><a href="/">← Главная</a><h1>Нейросети дня</h1><p class="models-day-intro">Все выпуски редакционной серии. Свежие модели, инструменты, исследования и релизы — от новых возможностей до практических применений.</p><div class="models-day-grid">'''
            + cards(model_rows(records), archive=True)
            + '''</div></section></main>
<footer class="footer"><div class="wrap"><strong>Хроники Пикирующего ИИ</strong><p>Проверяем факты и указываем первоисточники.</p></div></footer>
<script defer src="../assets/social-footer.js"></script></body></html>
''')


def archive_outputs(root, records):
    path = root / ARCHIVE
    return {path: render_archive(records)} if path.is_file() else {}
