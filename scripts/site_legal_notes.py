"""Render-only, nonblocking HPII legal footnotes and an offline archive audit."""
from functools import lru_cache
from html import escape, unescape
from html.parser import HTMLParser
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
NOTE_STYLE = ("font:14px/1.6 system-ui,-apple-system,Segoe UI,Arial,sans-serif;"
              "color:var(--muted);margin:28px 0 0;padding-top:12px;"
              "border-top:1px solid var(--line)")
NOTE_CLASS = "article-legal-note"
VOID = frozenset("area base br col embed hr img input link meta param source track wbr".split())
SKIP = frozenset("script style code pre figure figcaption nav aside footer button".split())
SKIP_CLASSES = frozenset({"editorial-related-card", "related-stories", "editorial-carousel",
                          "article-legal-note", "editorial-inline-figure", "related-links"})
URL = re.compile(r"(?:https?://|www\.)[^\s<>]+", re.I)
ARTICLE = re.compile(r'(<article class="article-text">)(.*?)(</article>)', re.S)
BRIEF = re.compile(r'(<p class="brief-full-text">)(.*?)(</p>)', re.S)
HEADLINE = re.compile(r"<h1(?:\s[^>]*)?>(.*?)</h1>", re.S | re.I)


@lru_cache(maxsize=1)
def registry():
    data = json.loads((ROOT / "data/legal_notices.json").read_text(encoding="utf-8"))
    if data["schema_version"] != 1:
        raise ValueError("Unsupported legal registry")
    groups, seen = [], set()
    for group in data["groups"]:
        if group["id"] in seen or not group["note"] or not group["source_url"].startswith("https://"):
            raise ValueError("Invalid legal registry group")
        seen.add(group["id"])
        for entity in group["entities"]:
            groups.append((group["id"], group["note"], entity["id"],
                           re.compile(entity["pattern"]),
                           re.compile(entity["context_pattern"]) if entity.get("context_pattern") else None))
    return tuple(groups)


class TextRuns(HTMLParser):
    """Collect visible prose with source offsets; preserve all other HTML verbatim."""
    def __init__(self, fragment, *, table_note_only=False):
        super().__init__(convert_charrefs=False)
        self.table_note_only = table_note_only
        self.runs = []
        self.stack = []
        self.offsets = [0]
        for m in re.finditer("\n", fragment):
            self.offsets.append(m.end())
        self.feed(fragment)
        self.close()

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        skip = tag in SKIP or bool(SKIP_CLASSES & set((attrs.get("class") or "").split()))
        if tag not in VOID:
            self.stack.append((tag, skip))

    def handle_startendtag(self, tag, attrs):
        pass

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                break

    def handle_data(self, data):
        if any(skip for _, skip in self.stack):
            return
        line, col = self.getpos()
        heading = any(tag in ("h1", "h2", "h3", "h4", "h5", "h6") for tag, _ in self.stack)
        if self.table_note_only and any(tag == "table" for tag, _ in self.stack):
            heading = True
        self.runs.append((self.offsets[line - 1] + col, data, heading))


def _matches(text, pattern):
    urls = [m.span() for m in URL.finditer(text)]
    return [m for m in pattern.finditer(text)
            if not any(m.start() < end and start < m.end() for start, end in urls)]


def _annotate(fragment, title="", extra="", *, plain=False):
    if NOTE_CLASS in fragment or 'data-hpii-legal="1"' in fragment:
        return fragment, ""
    runs = TextRuns(fragment, table_note_only=plain).runs
    context = "\n".join((title, extra, *(text for _, text, _ in runs)))
    rules = registry()
    marked, notes, insertions = set(), {}, []
    for group, note, entity, pattern, required in rules:
        if required is not None and not required.search(context):
            continue
        if _matches(title, pattern) or _matches(extra, pattern):
            notes[group] = note
        for pos, text, heading in runs:
            hits = _matches(text, pattern)
            if not hits:
                continue
            notes[group] = note
            if heading or entity in marked:
                continue
            match = hits[0]
            end = pos + match.end()
            marked.add(entity)
            # Respect an existing editorial asterisk, and keep emphasis intact.
            if fragment[end:].startswith(("*", "<sup>*</sup>", "&#42;")):
                continue
            if end == pos + len(text):
                closing = re.match(r"(?:</(?:strong|b|em|i)>)+", fragment[end:], re.I)
                if closing:
                    end += closing.end()
            if fragment[end:].startswith(("*", "<sup>*</sup>", "&#42;")):
                continue
            insertions.append(end)
    marker = "*" if plain else '<sup data-hpii-legal="1">*</sup>'
    for pos in sorted(set(insertions), reverse=True):
        fragment = fragment[:pos] + marker + fragment[pos:]
    if not notes:
        return fragment, ""
    if plain:
        return fragment, "\n".join("<p>* " + escape(note) + "</p>" for note in notes.values())
    return fragment, "\n".join(
        '<p class="' + NOTE_CLASS + '" style="' + NOTE_STYLE + '">* ' + escape(note) + "</p>"
        for note in notes.values())


def annotate(fragment, title="", extra="", *, plain=False):
    """Never interrupt an otherwise valid publication over this optional renderer."""
    try:
        return _annotate(fragment, title, extra, plain=plain)
    except Exception as error:
        print("::warning::HPII_LEGAL_NOTES_FAILED " + str(error), file=sys.stderr)
        return fragment, ""


def dzen_body(fragment, title="", extra=""):
    """Plain stars/paragraphs survive RSS import and clipboard sanitization.

    Keep already appended exact registry notes, without treating them as mentions.
    No changes to the approved source; failures leave the original export intact.
    """
    try:
        known = dict((group, "<p>* " + escape(note) + "</p>")
                     for group, note, _, _, _ in registry())
        original = fragment
        previous = []
        while True:
            end = fragment.rstrip()
            hit = next((p for p in known.values() if end.endswith(p)), None)
            if hit is None:
                break
            previous.insert(0, hit)
            fragment = end[:-len(hit)].rstrip("\\n")
        body, notes = _annotate(fragment, title, extra, plain=True)
        paragraphs = list(dict.fromkeys(([p for p in notes.split("\\n") if p] + previous)))
        return body + ("\\n" + "\\n".join(paragraphs) if paragraphs else "")
    except Exception as error:
        print("::warning::HPII_DZEN_LEGAL_NOTES_FAILED " + str(error), file=sys.stderr)
        return original if "original" in locals() else fragment


def article_body(fragment, title="", extra=""):
    body, notes = annotate(fragment, title, extra)
    return body + ("\n" + notes if notes else "")


def page_title(page):
    found = HEADLINE.search(page)
    return unescape(re.sub(r"<[^>]+>", "", found[1])) if found else ""


def patch_page(page, *, brief=False):
    """Patch only the existing article prose; never regenerate unrelated HTML."""
    if NOTE_CLASS in page:
        return page
    pattern = BRIEF if brief else ARTICLE
    found = pattern.search(page)
    if not found:
        return page
    fragment = found[2]
    body, notes = annotate(fragment, page_title(page))
    if not notes:
        return page
    replacement = found[1] + body + (found[3] + "\n" + notes if brief
                                     else "\n" + notes + found[3])
    return page[:found.start()] + replacement + page[found.end():]


OWN_INSERTION = re.compile(r'<sup data-hpii-legal="1">\*</sup>|\n<p class="article-legal-note"[^>]*>[^<]*</p>')


def insertion_manifest(old, new):
    """Compact exact insertions, indexed by Unicode code points, for review."""
    edits, parts, last, shift = [], [], 0, 0
    for match in OWN_INSERTION.finditer(new):
        parts.append(new[last:match.start()])
        edits.append([match.start() - shift, match.group()])
        shift += len(match.group())
        last = match.end()
    parts.append(new[last:])
    if "".join(parts) != old:
        raise ValueError("Archive patch is not insertion-only")
    raw = old.encode("utf-8")
    blob = hashlib.sha1(b"blob " + str(len(raw)).encode("ascii") + b"\0" + raw).hexdigest()
    return {"blob": blob, "edits": edits}


def audit(root, apply=False, emit_patches=False):
    counts = {"articles": 0, "briefs": 0, "already_marked": 0, "unsupported": []}
    changes = []
    for area in ("articles", "briefs"):
        for path in sorted((root / area).glob("*/index.html")):
            counts[area] += 1
            old = path.read_bytes().decode("utf-8")
            pattern = BRIEF if area == "briefs" else ARTICLE
            rel = path.relative_to(root).as_posix()
            if not pattern.search(old):
                counts["unsupported"].append(rel)
                continue
            if NOTE_CLASS in old:
                counts["already_marked"] += 1
                continue
            new = patch_page(old, brief=area == "briefs")
            if new != old:
                changes.append(rel)
                patch = insertion_manifest(old, new)
                if emit_patches:
                    print("HPII_LEGAL_PATCH " + json.dumps({"path": rel, **patch}, ensure_ascii=False))
                if apply:
                    path.write_text(new, encoding="utf-8")
    return {**counts, "changes": changes, "changed_count": len(changes), "applied": apply}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--audit", action="store_true")
    mode.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    registry()  # Invalid data must fail the audit, not silently certify it.
    print("HPII_LEGAL_AUDIT " + json.dumps(audit(ROOT, args.apply, emit_patches=args.audit), ensure_ascii=False))


if __name__ == "__main__":
    main()
