#!/usr/bin/env python3
"""Reconcile only generated full archive and rubric listing pages; never publish."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.publish_approved_article import render_catalog_pages
from scripts.site_rubrics import render_all


def sync(root, *, write=False):
    records = json.loads((root / "news.json").read_text(encoding="utf-8"))
    outputs = render_catalog_pages(records, root)
    outputs.update(render_all(records, root))
    # Validate every destination before modifying anything; never follow symlinks.
    for path in outputs:
        relative = path.relative_to(root)
        parent = root
        for part in relative.parts:
            parent = parent / part
            if parent.is_symlink():
                raise ValueError(f"Unexpected archive symlink: {relative}")
    changed = []
    for path, expected in outputs.items():
        if not path.is_file() or path.read_bytes() != expected.encode("utf-8"):
            changed.append(path)
    if write:
        for path in changed:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(outputs[path].encode("utf-8"))
    return changed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--write", action="store_true")
    args = parser.parse_args()
    changed = sync(ROOT, write=args.write)
    for path in changed:
        print(("Regenerated: " if args.write else "Outdated: ") + str(path.relative_to(ROOT)))
    if changed and args.check:
        parser.exit(1, "Run python3 scripts/sync_archive_pages.py --write and include the diff.\n")
    print(f"Archive pages {'regenerated' if args.write else 'checked'}: {len(changed)} changed")


if __name__ == "__main__":
    main()
