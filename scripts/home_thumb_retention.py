"""Conservative retention for generated homepage WebP thumbnails, never originals."""
import argparse
import datetime as dt
import json
from pathlib import Path
import re
import subprocess

from scripts.home_images import FOLDER, NAME, is_home_derivative, safe_path

GRACE_HOURS = 72
NAME_PATTERN = r"[a-f0-9]{64}-[1-9][0-9]{0,3}x[1-9][0-9]{0,4}\.webp"
NAMES = re.compile(NAME_PATTERN)
EXCLUDED = tuple(":(glob,exclude)**/*." + ext for ext in
                 ("webp", "png", "jpg", "jpeg", "gif", "ico", "avif", "zip"))


def git(*args):
    return subprocess.check_output(["git", *args], text=True)


def thumbnails(ref):
    blobs = {}
    for entry in git("ls-tree", "-r", "-z", ref, "--", FOLDER.as_posix()).split("\0"):
        if entry:
            meta, path = entry.split("\t", 1)
            mode, kind, sha = meta.split()
            if mode == "100644" and kind == "blob" and is_home_derivative(path):
                blobs[path] = sha
    return blobs


def references(ref):
    # Scan tracked text throughout the whole site, including srcset, relative
    # paths, JS, feeds and JSON. Bare names also protect relative/absolute links.
    result = subprocess.run(
        ["git", "grep", "-I", "-h", "-o", "-E", NAME_PATTERN,
         ref, "--", ".", *EXCLUDED], text=True, capture_output=True)
    if result.returncode not in (0, 1):
        raise RuntimeError("Thumbnail reference scan failed: " + result.stderr)
    return set(result.stdout.splitlines())


def plan(ref, published_ref, *, now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    if now.tzinfo is None:
        raise ValueError("Retention time must include timezone")
    cutoff = (now - dt.timedelta(hours=GRACE_HOURS)).isoformat()
    # Require the actual deployed commit; a stale or broken deployment is not
    # proof that its currently served homepage is no longer needed.
    published_ref = git("rev-parse", "--verify", published_ref + "^{commit}").strip()
    boundary = git("rev-list", "--first-parent", "-1", "--before=" + cutoff, ref).strip()
    if not boundary:
        raise ValueError("Insufficient Git history for thumbnail retention")
    current = thumbnails(ref)
    old = thumbnails(boundary)
    protected = references(ref) | references(published_ref)
    # Include the homepage at the beginning of the grace window and every
    # changed homepage on main since then, including cached srcset variants.
    commits = git("log", "--first-parent", "--format=%H", boundary + ".." + ref,
                  "--", "index.html").splitlines()
    for revision in [boundary, *commits]:
        protected.update(NAMES.findall(git("show", revision + ":index.html")))
    return sorted(path for path, sha in current.items()
                  if old.get(path) == sha and Path(path).name not in protected)


def verify_deletions(base, head, published_ref, *, now=None):
    allowed = set(plan(base, published_ref, now=now))
    before, after = thumbnails(base), thumbnails(head)
    changes = set(git("diff", "--no-renames", "--name-only", base, head,
                      "--", "assets/thumbs/").splitlines())
    protected = references(head)
    for path in changes:
        if (path not in allowed or path not in before or path in after
                or Path(path).name in protected
                or git("ls-tree", head, "--", path).strip()):
            raise ValueError("Unsafe thumbnail change: " + path)
    return changes


def apply(paths):
    # No overwrite, and no unlink if any candidate changed since HEAD.
    subprocess.run(["git", "diff", "--quiet", "HEAD", "--", "assets/thumbs/"], check=True)
    root = Path(".")
    targets = [safe_path(root, p) for p in paths if is_home_derivative(p)]
    if len(targets) != len(paths) or not all(p.is_file() for p in targets):
        raise ValueError("Unsafe or missing thumbnail")
    for target in targets:
        target.unlink()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--published-ref", required=True)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--verify-base")
    args = parser.parse_args()
    if args.verify_base:
        if args.apply:
            parser.error("--verify-base is read only")
        paths = sorted(verify_deletions(args.verify_base, "HEAD", args.published_ref))
        print("Verified thumbnail deletions:", len(paths))
    else:
        paths = plan("HEAD", args.published_ref)
        print(json.dumps({"count": len(paths), "eligible": paths}, indent=2))
        if args.apply:
            apply(paths)


if __name__ == "__main__":
    main()
