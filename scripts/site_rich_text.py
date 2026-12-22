"""Safe, dependency-free rendering of the ChatGPT editor's article formatting.

The editor sends structured blocks. Inline emphasis/links are a small, explicit
Markdown subset; raw HTML is ALWAYS escaped and javascript:/data:/file: links
are never clickable. No full Markdown or browser script execution.
"""
import html
import re
from urllib.parse import unquote_plus, urlsplit

TEXT_TYPES = frozenset({"lead", "p", "h2", "h3", "quote"})
LIST_TYPES = frozenset({"ul", "ol"})
BLOCK_TYPES = TEXT_TYPES | LIST_TYPES | {"image", "table"}
TABLE_ALIGN = frozenset({"left", "center", "right"})
TABLE_SEPARATOR = re.compile(r":?-{3,}:?\Z")
MAX_TABLE_COLUMNS = 12
MAX_TABLE_ROWS = 100
# Standalone Markdown illustrations are immutable, local, story-scoped assets.
# No remote URLs, traversal, SVG, HTML, data: URLs, or user-chosen paths.
IMAGE_SOURCE = re.compile(
    r"illustrations/(?P<story>[a-z0-9]+(?:-[a-z0-9]+)*)/"
    r"(?P<name>[a-z0-9][a-z0-9_-]{0,79}\.(?:webp|png|jpg|jpeg))\Z"
)
IMAGE_LINE = re.compile(r"!\[(?P<alt>[^\]\n]{0,240})\]\((?P<src>[^()\n]{1,240})\)\Z")


def image_asset(src):
    """Map a validated editorial illustration to one local, published asset."""
    if not isinstance(src, str) or not IMAGE_SOURCE.fullmatch(src):
        raise ValueError("Image must use illustrations/<story-id>/<name>.webp|png|jpg|jpeg")
    return "assets/editorial/inline/" + src[len("illustrations/"):]
# Only editor-used inline forms: **bold**, *italic*, ~~strike~~, [label](https://url).
# Keep the format deliberately small, auditable, and safe.
_INLINE = re.compile(
    r"\[(?P<label>[^\]\n]{1,200})\]\((?P<href>[^)\n]{1,2000})\)"
    r"|\*\*(?P<strong>[^*\n]{1,3000})\*\*"
    r"|\*(?P<em>[^*\n]{1,3000})\*"
    r"|(?<!~)~~(?P<strike>[^~\n]{1,3000})~~(?!~)"
)


def safe_href(value):
    """Check the actual URL; never trust a link destination in editorial text."""
    if not isinstance(value, str) or len(value) > 2000:
        raise ValueError("Invalid inline link URL")
    if any(ord(c) < 33 or c == "\\" or c in '<>"' for c in value):
        raise ValueError("Unsafe character in inline link URL")
    try:
        url = urlsplit(value)
        valid = (url.scheme == "https" and bool(url.hostname)
                 and not url.username and not url.password
                 and url.port in (None, 443))
    except ValueError as exc:
        raise ValueError("Invalid inline link URL") from exc
    if not valid:
        raise ValueError("Inline links must use safe HTTPS URLs")
    return value


def strip_chatgpt_utm(value):
    """Remove only ChatGPT's source marker from external editorial URLs.

    Leave first-party URLs and all other query components byte-for-byte intact.
    This is a render-only safeguard, not a change to approved source or validation.
    """
    try:
        parsed = urlsplit(value)
        host = parsed.hostname
        if parsed.scheme != "https" or not host:
            return value
        host = host.lower().rstrip(".")
        if host == "iipike.ru" or host.endswith(".iipike.ru"):
            return value
        before_fragment, hash_mark, fragment = value.partition("#")
        prefix, query_mark, query = before_fragment.partition("?")
        if not query_mark:
            return value
        parts = query.split("&")
        kept = []
        for part in parts:
            key, equals, val = part.partition("=")
            if (equals and unquote_plus(key).lower() == "utm_source"
                    and unquote_plus(val).lower() == "chatgpt.com"):
                continue
            kept.append(part)
        if len(kept) == len(parts):
            return value
        return prefix + ("?" + "&".join(kept) if kept else "") + hash_mark + fragment
    except (ValueError, TypeError, AttributeError, UnicodeError):
        return value


def inline_html(text, site_links=None, *, _links=True, _depth=0):
    """Escape ALL source HTML; selectively render a small Markdown subset."""
    if not isinstance(text, str):
        raise ValueError("Rich article fragment must be text")
    if _depth >= 3:
        return html.escape(text, quote=True)
    fragments = []
    pos = 0
    for match in _INLINE.finditer(text):
        fragments.append(html.escape(text[pos:match.start()], quote=True))
        if match.group("href") is not None:
            link = safe_href(match.group("href"))
            if not _links:
                fragments.append(html.escape(match.group(0), quote=True))
                pos = match.end()
                continue
            if site_links:
                # Only canonical Dzen article paths can be mapped. Tracking
                # parameters or fragments do not change article identity.
                parsed = urlsplit(link)
                if parsed.hostname == "dzen.ru":
                    canonical = "https://dzen.ru" + parsed.path.rstrip("/")
                    link = safe_href(site_links.get(canonical, link))
            link = strip_chatgpt_utm(link)
            # External sources stay in a new tab; site crosslinks navigate locally.
            attrs = (' target="_blank" rel="noopener noreferrer"'
                     if urlsplit(link).hostname != "iipike.ru" else "")
            fragments.append(
                '<a class="editorial-inline-link" href="' + html.escape(link, quote=True)
                + '"' + attrs + '>'
                + inline_html(match.group("label"), site_links, _links=False, _depth=_depth+1) + '</a>'
            )
        elif match.group("strong") is not None:
            fragments.append("<strong>" + inline_html(match.group("strong"), site_links, _links=_links, _depth=_depth+1) + "</strong>")
        elif match.group("em") is not None:
            fragments.append("<em>" + inline_html(match.group("em"), site_links, _links=_links, _depth=_depth+1) + "</em>")
        else:
            fragments.append("<del>" + inline_html(match.group("strike"), site_links, _links=_links, _depth=_depth+1) + "</del>")
        pos = match.end()
    fragments.append(html.escape(text[pos:], quote=True))
    return "".join(fragments)


# Opt-in Dzen-only projection. Do not mutate approved article text or media.
_DZEN_ARTICLE_LINK = re.compile(r"https://dzen\.ru/a/[A-Za-z0-9_-]{16}\Z")
_DZEN_LINK_OR_URL = re.compile(
    r"(?<!!)\[(?P<label>[^\]\n]{1,200})\]\((?P<href>[^)\n]{1,2000})\)"
    r"|(?P<bare>https?://[^\s<>\[\]()|*]+)"
)


def dzen_cta(data):
    """Optional plain-text Dzen-only subscription paragraph, never site body."""
    if "dzen_cta" not in data:
        return None
    value = data["dzen_cta"]
    if (not isinstance(value, str) or not value.strip() or value != value.strip()
            or len(value) > 300 or re.search(r"[\x00-\x1f\x7f*_< >\[\]`\\|]", value.replace(" ", ""))
            or re.search(r"https?://|www\.", value, re.I)):
        raise ValueError("dzen_cta must be a single plain-text paragraph (1–300 characters)")
    return value


def dzen_external_links(data):
    value = data.get("dzen_external_links", True)
    if type(value) is not bool:
        raise ValueError("dzen_external_links must be a boolean")
    return value


def dzen_link_text(text):
    """Unlink external targets; keep labels and canonical Dzen article links."""
    def replace(match):
        if match.group("href") is not None:
            if _DZEN_ARTICLE_LINK.fullmatch(match.group("href")):
                return match.group(0)
            return dzen_link_text(match.group("label"))
        raw = match.group("bare")
        url = raw.rstrip(".,;:!?")
        if _DZEN_ARTICLE_LINK.fullmatch(url):
            return raw
        return "ссылка" + raw[len(url):]
    return _DZEN_LINK_OR_URL.sub(replace, text)


def dzen_external_link_paragraph(text):
    """True for a paragraph made only of external URLs/links and separators.

    Do not discard prose, headings, list items, table cells, or image captions.
    A canonical Dzen link protects the entire paragraph from deletion.
    """
    if "\n" in text or "\r" in text:
        return False
    matches = list(_DZEN_LINK_OR_URL.finditer(text))
    if not matches:
        return False
    for match in matches:
        href = match.group("href")
        url = href if href is not None else match.group("bare").rstrip(".,;:!?")
        if not url.startswith(("http://", "https://")) or _DZEN_ARTICLE_LINK.fullmatch(url):
            return False
    residue = _DZEN_LINK_OR_URL.sub("", text)
    return re.fullmatch(r"[\s·,;.!?*]*", residue) is not None


def dzen_link_blocks(blocks):
    result = []
    for block in blocks:
        if block["type"] == "p" and dzen_external_link_paragraph(block["text"]):
            continue
        copy = dict(block)
        for key in ("text", "attribution"):
            if key in copy:
                copy[key] = dzen_link_text(copy[key])
        if "items" in copy:
            copy["items"] = [dzen_link_text(value) for value in copy["items"]]
        if copy["type"] == "table":
            copy["headers"] = [dzen_link_text(value) for value in copy["headers"]]
            copy["rows"] = [[dzen_link_text(value) for value in row] for row in copy["rows"]]
        if copy["type"] == "image":
            copy["alt"] = dzen_link_text(copy["alt"])
        result.append(copy)
    return result


def _text(value, label, limit=12000):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError(f"Missing/invalid {label}")
    inline_html(value)  # Fail preflight for unsafe Markdown links.
    return value


def _table_cells(line):
    """Split unescaped pipes, with optional outer pipes and literal escaped pipes."""
    cells, cell = [], []
    separators = 0
    line = line.strip()
    i = 0
    while i < len(line):
        char = line[i]
        if char == "\\" and i + 1 < len(line) and line[i + 1] in ("|", "\\"):
            cell.append(line[i + 1])
            i += 2
            continue
        if char == "|":
            cells.append("".join(cell).strip())
            cell = []
            separators += 1
        else:
            cell.append(char)
        i += 1
    cells.append("".join(cell).strip())
    if not separators:
        return None
    if line.startswith("|"):
        cells.pop(0)
    if not cells[-1] and not cell:
        cells.pop()
    return cells


def _validate_table(block):
    if set(block) != {"type", "headers", "align", "rows"}:
        raise ValueError("Table requires headers, align and rows")
    headers, align, rows = block["headers"], block["align"], block["rows"]
    if not isinstance(headers, list) or not 1 <= len(headers) <= MAX_TABLE_COLUMNS:
        raise ValueError("Table must have 1–12 columns")
    n = len(headers)
    if (not isinstance(align, list) or len(align) != n
            or not all(isinstance(x, str) and x in TABLE_ALIGN for x in align)):
        raise ValueError("Invalid table column alignment")
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_TABLE_ROWS:
        raise ValueError("Table must have 1–100 data rows")
    total = 0
    for row in [headers, *rows]:
        if not isinstance(row, list) or len(row) != n:
            raise ValueError("Table row column count does not match header")
        for cell in row:
            if (not isinstance(cell, str) or len(cell) > 2000
                    or any(ord(ch) < 32 for ch in cell)):
                raise ValueError("Invalid table cell")
            inline_html(cell)
            total += len(cell)
    if not any(x.strip() for x in headers):
        raise ValueError("Table needs a nonempty header")
    return total


def validate_blocks(blocks, *, max_blocks=None, min_chars=0):
    """Validate equally at ChatGPT inbox and approved-article publication."""
    if not isinstance(blocks, list) or len(blocks) < 2:
        raise ValueError("Article requires a lead and at least two blocks")
    if max_blocks is not None and len(blocks) > max_blocks:
        raise ValueError("Article has too many blocks")
    if not isinstance(blocks[0], dict) or blocks[0].get("type") != "lead":
        raise ValueError("First article paragraph must be a lead")
    total_chars = 0
    for idx, block in enumerate(blocks):
        if not isinstance(block, dict) or block.get("type") not in BLOCK_TYPES:
            raise ValueError("Unsupported paragraph type")
        kind = block["type"]
        if idx and kind == "lead":
            raise ValueError("Article may only have one lead, as its first block")
        if kind in TEXT_TYPES:
            body = _text(block.get("text"), f"{kind} text", 3500 if kind == "quote" else 12000)
            total_chars += len(body)
            if kind == "quote" and "attribution" in block:
                _text(block["attribution"], "quote attribution", 240)
            elif kind != "quote" and "attribution" in block:
                raise ValueError("Attribution is supported only in quote blocks")
            if "items" in block:
                raise ValueError("Text blocks must not contain list items")
        elif kind == "table":
            total_chars += _validate_table(block)
        elif kind == "image":
            if set(block) != {"type", "src", "alt"}:
                raise ValueError("Image block requires only src and alt")
            image_asset(block["src"])
            alt = block["alt"]
            if not isinstance(alt, str) or len(alt) > 240 or "\r" in alt or "\n" in alt or "\\n" in alt:
                raise ValueError("Image alt text must fit one line")
            if alt.strip():
                _text(alt, "image alt text", 240)
        else:
            if "text" in block or "attribution" in block:
                raise ValueError("List blocks require items, not text")
            items = block.get("items")
            if not isinstance(items, list) or not 1 <= len(items) <= 24:
                raise ValueError("List must contain 1–24 items")
            for item in items:
                total_chars += len(_text(item, "list item", 2000))
    if total_chars < min_chars:
        raise ValueError("Cannot publish incomplete article text")
    return blocks


def _image_html(block):
    src = "../../" + image_asset(block["src"])
    return ('<img loading="lazy" decoding="async" src="' +
            html.escape(src, quote=True) + '" alt="' +
            html.escape(block["alt"], quote=True) + '">')


def _carousel_html(images):
    slides = []
    for i, block in enumerate(images, 1):
        src = "../../" + image_asset(block["src"])
        slides.append(
            '<figure class="editorial-carousel-slide" role="group" aria-label="' +
            str(i) + ' из ' + str(len(images)) + '">' +
            '<a href="' + html.escape(src, quote=True) +
            '" target="_blank" rel="noopener noreferrer" aria-label="Открыть оригинал: ' +
            html.escape(block["alt"] or ("Иллюстрация " + str(i)), quote=True) + '">' + _image_html(block) +
            '</a>' + ('<figcaption>' + html.escape(block["alt"], quote=True) +
                      '</figcaption>' if block["alt"].strip() else '') + '</figure>'
        )
    return (
        '<section class="editorial-carousel" aria-label="Галерея иллюстраций">' +
        '<div class="editorial-carousel-track" tabindex="0" aria-label="Листайте изображения">' +
        "".join(slides) + '</div>' +
        '<div class="editorial-carousel-controls" hidden>' +
        '<button type="button" data-carousel-prev aria-label="Предыдущая иллюстрация">←</button>' +
        '<span class="editorial-carousel-count" aria-live="polite">1 / ' + str(len(images)) +
        '</span><button type="button" data-carousel-next aria-label="Следующая иллюстрация">→</button>' +
        '</div></section>'
    )


def render_blocks(blocks, site_links=None, after_blocks=None, *, carousels=False):
    """Render the exact approved block sequence into semantic safe HTML."""
    validate_blocks(blocks)
    rendered = []
    skip_until = 0
    for index, block in enumerate(blocks):
        if index < skip_until:
            continue
        kind = block["type"]
        # Site-only presentation: contiguous image blocks share one gallery.
        # Preserve individual approved image records, assets, and order. Never
        # group across intervening prose or internally inserted related cards.
        if carousels and kind == "image":
            end = index + 1
            while (end < len(blocks) and blocks[end]["type"] == "image"
                   and not (after_blocks and end - 1 in after_blocks)):
                end += 1
            if end - index > 1:
                rendered.append(_carousel_html(blocks[index:end]))
                if after_blocks and end - 1 in after_blocks:
                    rendered.append(after_blocks[end - 1])
                skip_until = end
                continue
        if kind == "lead":
            rendered.append('<p class="lead">' + inline_html(block["text"], site_links) + "</p>")
        elif kind == "p":
            rendered.append("<p>" + inline_html(block["text"], site_links) + "</p>")
        elif kind in ("h2", "h3"):
            rendered.append(f"<{kind}>" + inline_html(block["text"], site_links) + f"</{kind}>")
        elif kind in LIST_TYPES:
            body = "".join("<li>" + inline_html(item, site_links) + "</li>" for item in block["items"])
            rendered.append(f'<{kind} class="editorial-list">' + body + f"</{kind}>")
        elif kind == "table":
            def row_html(row, tag):
                return "<tr>" + "".join(
                    f'<{tag} class="table-align-{alignment}"' +
                    (' scope="col"' if tag == "th" else "") + ">" +
                    inline_html(cell, site_links) + f"</{tag}>"
                    for cell, alignment in zip(row, block["align"])
                ) + "</tr>"
            rendered.append('<div class="editorial-table-scroll" role="region" '
                            'aria-label="Таблица в статье" tabindex="0">'
                            '<table class="editorial-table"><thead>' +
                            row_html(block["headers"], "th") + '</thead><tbody>' +
                            "".join(row_html(row, "td") for row in block["rows"]) +
                            '</tbody></table></div>')
        elif kind == "image":
            rendered.append('<figure class="editorial-inline-figure">' +
                            _image_html(block) + '</figure>')
        else:
            quote_body = '<blockquote class="editorial-quote"><p>' + inline_html(block["text"], site_links) + "</p>"
            if block.get("attribution"):
                quote_body += "<footer><cite>" + inline_html(block["attribution"], site_links) + "</cite></footer>"
            rendered.append(quote_body + "</blockquote>")
        if after_blocks and index in after_blocks:
            # Insertion is generated internally by the site publisher, never from Markdown.
            rendered.append(after_blocks[index])
    return "\n".join(rendered)


def markdown_to_blocks(source, *, tables=True):
    """Parse the VERBATIM human-approved Dzen body, without a second rewrite.

    One Markdown source is authoritative. It is saved intact in the inbox and
    approved source; HTML is derived from it, preserving its paragraph/headings/
    lists/quote structure. Unsupported block syntax fails closed rather than
    silently disappearing. The standalone title lives in the JSON title fields.
    """
    if not isinstance(source, str) or not 400 <= len(source) <= 110_000:
        raise ValueError("article_markdown must be complete approved article text")
    if "\r" in source or "\x00" in source:
        raise ValueError("article_markdown has invalid newline/control encoding")
    blocks = []
    paragraph = []
    items = []
    list_kind = None
    quotation = []
    heading = re.compile(r"^(#{1,6})[ \t]+(.+)$")
    unordered = re.compile(r"^[-*][ \t]+(.+)$")
    numbered = re.compile(r"^[0-9]{1,2}[.)][ \t]+(.+)$")

    def flush_paragraph():
        if paragraph:
            blocks.append({"type": "p", "text": " ".join(paragraph)})
            paragraph.clear()

    def flush_list():
        nonlocal list_kind
        if items:
            blocks.append({"type": list_kind, "items": list(items)})
            items.clear()
        list_kind = None

    def flush_quote():
        if quotation:
            lines = list(quotation)
            quotation.clear()
            block = {"type": "quote"}
            if len(lines) > 1 and lines[-1].startswith("— "):
                block["attribution"] = lines.pop()[2:].strip()
            block["text"] = " ".join(lines)
            blocks.append(block)

    def flush_all():
        flush_paragraph()
        flush_list()
        flush_quote()

    lines = source.split("\n")
    table_end = 0
    for number, line in enumerate(lines, 1):
        if number <= table_end:
            continue
        clean = line.strip()
        if tables and number < len(lines):
            header = _table_cells(clean)
            separator = _table_cells(lines[number]) if header else None
            if separator and all(TABLE_SEPARATOR.fullmatch(x) for x in separator):
                if len(header) != len(separator):
                    raise ValueError(f"Table header/separator column mismatch at line {number}")
                flush_all()
                align = ["center" if x.startswith(":") and x.endswith(":")
                         else "right" if x.endswith(":") else "left" for x in separator]
                rows = []
                j = number + 1
                while j < len(lines) and lines[j].strip():
                    cells = _table_cells(lines[j])
                    if cells is None:
                        break
                    if len(cells) != len(header):
                        raise ValueError(f"Table row column mismatch at line {j+1}")
                    rows.append(cells)
                    j += 1
                blocks.append({"type": "table", "headers": header, "align": align, "rows": rows})
                table_end = j
                continue
        if not clean:
            flush_all()
            continue
        if clean.startswith(chr(96) * 3) or clean.startswith("~~~") or clean == "---":
            raise ValueError(f"Unsupported Markdown block at line {number}")
        heading_match = heading.fullmatch(clean)
        if heading_match:
            flush_all()
            hashes, body = heading_match.groups()
            if len(hashes) not in (2, 3):
                raise ValueError("Article title is separate; use ## and ### headings in body")
            blocks.append({"type": "h2" if len(hashes) == 2 else "h3", "text": body})
            continue
        if clean.startswith("!["):
            match = IMAGE_LINE.fullmatch(clean)
            if not match:
                raise ValueError(f"Malformed or unsupported image at line {number}")
            flush_all()
            image_asset(match.group("src"))
            blocks.append({"type": "image", "src": match.group("src"),
                           "alt": match.group("alt")})
            continue
        ul = unordered.fullmatch(clean)
        ol = numbered.fullmatch(clean)
        if ul or ol:
            kind = "ul" if ul else "ol"
            flush_paragraph()
            flush_quote()
            if list_kind not in (None, kind):
                flush_list()
            list_kind = kind
            items.append((ul or ol).group(1))
            continue
        if clean.startswith(">"):
            if not clean.startswith("> "):
                raise ValueError(f"Quote needs '> ' prefix on line {number}")
            flush_paragraph()
            flush_list()
            quote_line = clean[2:].strip()
            if not quote_line:
                raise ValueError("Empty quotation line")
            quotation.append(quote_line)
            continue
        # A new ordinary paragraph must terminate an adjacent quote/list.
        flush_list()
        flush_quote()
        paragraph.append(clean)
    flush_all()
    if blocks and blocks[0]["type"] == "p":
        blocks[0]["type"] = "lead"
    return validate_blocks(blocks, max_blocks=160, min_chars=400)
