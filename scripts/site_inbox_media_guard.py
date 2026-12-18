"""Read-only CI gate for deleting already published editorial image copies."""
import json
import re
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import quote

COVER = re.compile(r"editorial_inbox/covers/([a-z0-9-]+)\.(webp|png|jpg|jpeg)")
INLINE = re.compile(r"editorial_inbox/illustrations/([a-z0-9-]+)/([a-z0-9_-]+\.(?:webp|png|jpg|jpeg))")
BINARY = tuple(":(glob,exclude)**/*." + ext for ext in
               ("webp", "png", "jpg", "jpeg", "gif", "ico", "avif", "zip"))


def git(*args):
    return subprocess.check_output(["git", *args], text=True)


def tree(ref):
    result = {}
    for entry in git("ls-tree", "-r", "-z", ref).split("\0"):
        if entry:
            meta, path = entry.split("\t", 1)
            mode, kind, sha = meta.split()
            result[path] = (mode, kind, sha)
    return result


def published_ids(ref):
    return {row["id"] for row in json.loads(git("show", ref + ":news.json"))}


def references(ref, paths, scope):
    """Search committed text, not untracked or generated working-tree files."""
    if not paths:
        return
    patterns = set(paths)
    patterns.update(quote(p, safe="") for p in paths)
    patterns.update(p.replace("/", r"\/") for p in paths)
    with tempfile.TemporaryDirectory() as folder:
        pattern_file = Path(folder) / "paths.txt"
        pattern_file.write_text("\n".join(sorted(patterns)) + "\n", encoding="utf-8")
        result = subprocess.run(
            ["git", "grep", "-I", "-F", "-l", "-f", str(pattern_file),
             ref, "--", *scope, *BINARY],
            text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if result.returncode == 0:
        raise ValueError("Deleted inbox media still referenced by: " + result.stdout.strip())
    if result.returncode != 1:
        raise RuntimeError("Cannot verify media references: " + result.stderr.strip())


def confirmed_inbox_deletions(base, head, intake, changed):
    """Return only verified removals; refuse modifications, additions and ambiguity."""
    candidates = {p for p in changed if COVER.fullmatch(p) or INLINE.fullmatch(p)}
    if not candidates:
        return set()
    before, after, archive = tree(base), tree(head), tree(intake)
    published = published_ids(base) & published_ids(head)
    for path in sorted(candidates):
        cover, inline = COVER.fullmatch(path), INLINE.fullmatch(path)
        sid = (cover or inline)[1]
        public = ("assets/editorial/" + Path(path).name if cover else
                  "assets/editorial/inline/" + sid + "/" + inline[2])
        source = before.get(path)
        if (not source or source[:2] != ("100644", "blob") or path in after):
            raise ValueError("Inbox media change is not a regular-file deletion: " + path)
        if (sid not in published or not all(
                name in before and name in after for name in
                ("articles/" + sid + "/index.html", "content/approved/" + sid + ".json"))):
            raise ValueError("Inbox media does not belong to a published article: " + path)
        if before.get(public) != source or after.get(public) != source:
            raise ValueError("Public media is missing, changed or not byte-identical: " + path)
        if archive.get(path) != source:
            raise ValueError("Editorial intake copy is missing or changed: " + path)

    # Explicit repository paths may appear in generated HTML, feeds, JSON,
    # dashboards, code or documentation. Check committed HEAD, not the old tree.
    references(head, candidates, (".",))
    # Relative links from the inbox must also be preserved; logical illustration
    # tokens in approved story JSON are not file links (the renderer maps them
    # to assets/editorial/inline/). Explicit inbox paths were checked above.
    covers = {p.removeprefix("editorial_inbox/") for p in candidates if COVER.fullmatch(p)}
    inline = {p.removeprefix("editorial_inbox/") for p in candidates if INLINE.fullmatch(p)}
    references(head, covers, ("editorial_inbox",))
    references(head, inline, ("editorial_inbox", ":(exclude)editorial_inbox/stories/*.json"))
    references(head, {"../" + path for path in inline}, ("editorial_inbox/stories",))
    return candidates
