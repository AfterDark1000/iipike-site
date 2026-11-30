#!/usr/bin/env python3
"""Conservative retention for RSS-only JPEG copies; never rewrites Git history."""
import argparse
import datetime as dt
import hashlib
import json
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from scripts import build_dzen_rss, build_vk_rss
from scripts.vk_rss_asset_probe import IDS as VK_PROBE_IDS

MANIFEST = Path("data/rss_media_confirmed.json")
DAYS = 30
SLUG = r"[a-z0-9]+(?:-[a-z0-9]+)*"
VK = re.compile(r"assets/vk/(" + SLUG + r")\.jpg\Z")
DZEN = re.compile(r"assets/dzen/(" + SLUG + r")/(cover|inline-[A-Za-z0-9_.-]+)\.jpg\Z")
SHA = re.compile(r"[a-f0-9]{64}\Z")


def stamp(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", value):
        raise ValueError("Expected UTC timestamp")
    return dt.datetime.fromisoformat(value.replace("Z", "+00:00"))


def media_key(path):
    for platform, pattern in (("vk", VK), ("dzen", DZEN)):
        match = pattern.fullmatch(path)
        if match:
            return platform, match[1]
    raise ValueError("Not an RSS-only JPEG path: " + path)


def https_host(url):
    if not isinstance(url, str):
        raise ValueError("Invalid evidence URL")
    parsed = urlsplit(url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.port not in (None, 443):
        raise ValueError("Invalid evidence URL")
    return parsed.hostname.lower()


def host_in(host, domains):
    return any(host == d or host.endswith("." + d) for d in domains)


def confirmations(root, *, external=None):
    seen = read_confirmations(root / MANIFEST, automatic=False)
    if external is not None:
        seen.update(read_confirmations(external, automatic=True))
    return seen


def read_confirmations(path, *, automatic):
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    if type(doc) is not dict or set(doc) != {"schema_version", "items"} or doc["schema_version"] != 1 or type(doc["items"]) is not list:
        raise ValueError("Invalid media confirmation registry")
    seen = {}
    for row in doc["items"]:
        if type(row) is not dict or set(row) != {"path", "sha256", "confirmed_at_utc", "publication_url", "platform_image_url", "evidence"}:
            raise ValueError("Invalid media confirmation fields")
        path = row["path"]
        platform, _ = media_key(path)
        if path in seen or not SHA.fullmatch(row["sha256"]) or row["evidence"] != ("automatic_verified_platform_copy" if automatic else "owner_verified_independent_platform_copy"):
            raise ValueError("Invalid or duplicate media confirmation")
        stamp(row["confirmed_at_utc"])
        post = https_host(row["publication_url"])
        image = https_host(row["platform_image_url"])
        if platform == "vk":
            valid = host_in(post, ("vk.com", "vk.ru")) and host_in(image, ("userapi.com", "vkuseraudio.net", "vk.com", "vk.ru"))
        else:
            valid = host_in(post, ("dzen.ru",)) and host_in(image, ("dzen.ru", "dzeninfra.ru", "yandex.net", "yandex.ru"))
        if automatic:
            image_path = urlsplit(row["platform_image_url"])
            post_path = urlsplit(row["publication_url"]).path
            if platform == "vk":
                valid = (valid and host_in(image, ("userapi.com", "vkuseraudio.net"))
                         and re.fullmatch(r"/wall-242308928_[1-9][0-9]*", post_path))
            else:
                valid = (valid and image in {"avatars.dzeninfra.ru", "avatars.mds.yandex.net", "avatars.mds.yandex.ru"}
                         and re.fullmatch(r"/get-zen_doc/[A-Za-z0-9_./-]+", image_path.path)
                         and not image_path.query and re.fullmatch(r"/a/[A-Za-z0-9_-]{16}", post_path))
        if not valid or row["platform_image_url"] == row["publication_url"]:
            raise ValueError("Evidence must identify an independent platform copy")
        seen[path] = row
    return seen


def original_for(root, row, path):
    platform, slug = media_key(path)
    if not row or row.get("url") != "articles/" + slug + "/" or not (root / row["url"] / "index.html").is_file():
        return None
    if platform == "dzen" and Path(path).name != "cover.jpg":
        name = Path(path).name[len("inline-"):-len(".jpg")]
        source = "assets/editorial/inline/" + slug + "/" + name
    else:
        source = row.get("cover", "")
        if not re.fullmatch(r"assets/editorial/" + re.escape(slug) + r"\.(?:webp|png|jpg|jpeg)", source):
            return None
    p = root / source
    if not p.is_file() or p.is_symlink():
        return None
    return p


def plan(root, *, now=None, external=None):
    root = Path(root)
    now = now or dt.datetime.now(dt.timezone.utc)
    rows = json.loads((root / "news.json").read_text(encoding="utf-8"))
    by_id = {row["id"]: row for row in rows}
    evidence = confirmations(root, external=external)
    # Both committed and freshly generated feeds must agree before deletion.
    # The generators also prove that all active media are present.
    dzen_xml, dzen_images = build_dzen_rss.render_bundle(root, rows)
    vk_xml, vk_images = build_vk_rss.render(root, rows)
    feeds = {"dzen-rss.xml": dzen_xml, "vk-rss.xml": vk_xml}
    for filename, xml in feeds.items():
        if (root / filename).read_text(encoding="utf-8") != xml:
            raise ValueError("Stale RSS, no cleanup: " + filename)
    active = set()
    for path, body in {**dzen_images, **vk_images}.items():
        if not path.is_file() or path.is_symlink() or path.read_bytes() != body:
            raise ValueError("Active RSS image missing or stale: " + str(path))
        active.add(path.relative_to(root).as_posix())
    pinned = {"assets/vk/" + slug + ".jpg" for slug in VK_PROBE_IDS}
    files = sorted([*(root / "assets/vk").glob("*.jpg"), *(root / "assets/dzen").glob("*/*.jpg")])
    report = {"active_or_pinned": 0, "unconfirmed": 0, "retained": 0, "eligible": []}
    for path in files:
        rel = path.relative_to(root).as_posix()
        try:
            _, slug = media_key(rel)
        except ValueError:
            continue
        if rel in active or rel in pinned or any(rel in xml for xml in feeds.values()):
            report["active_or_pinned"] += 1
            continue
        proof = evidence.get(rel)
        if not proof:
            report["unconfirmed"] += 1
            continue
        row = by_id.get(slug, {})
        if (proof["evidence"] == "automatic_verified_platform_copy" and rel.startswith("assets/dzen/")
                and (not row.get("site_first_dzen_id") or row.get("site_first_dzen_url") != proof["publication_url"])):
            report["retained"] += 1
            continue
        if (path.is_symlink() or path.parent.is_symlink() or
                now - stamp(proof["confirmed_at_utc"]) < dt.timedelta(days=DAYS) or
                hashlib.sha256(path.read_bytes()).hexdigest() != proof["sha256"] or
                not original_for(root, by_id.get(slug), rel)):
            report["retained"] += 1
            continue
        # Never delete a file referenced in any public HTML, XML, JSON or JS.
        # Exclude only the evidence manifest, which intentionally names it.
        report["eligible"].append(rel)
    candidates = set(report["eligible"])
    if candidates:
        for p in root.rglob("*"):
            if not candidates:
                break
            rel = p.relative_to(root)
            if ".git" in rel.parts or rel == MANIFEST or not p.is_file() or p.is_symlink() or p.suffix.lower() not in {".html", ".xml", ".json", ".js", ".mjs", ".css", ".md", ".txt"}:
                continue
            text = p.read_text(encoding="utf-8")
            candidates.difference_update(x for x in tuple(candidates) if x in text)
    report["retained"] += len(report["eligible"]) - len(candidates)
    report["eligible"] = sorted(candidates)
    report["eligible_bytes"] = sum((root / p).stat().st_size for p in candidates)
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--apply", action="store_true")
    p.add_argument("--external-evidence", type=Path, help="Trusted read-only collector ledger")
    args = p.parse_args()
    report = plan(ROOT, external=args.external_evidence)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if args.apply:
        for rel in report["eligible"]:
            (ROOT / rel).unlink()
        # Never leave a changed/missing active feed asset behind.
        build_vk_rss.export(ROOT, check=True)
        rows = json.loads((ROOT / "news.json").read_text(encoding="utf-8"))
        if build_dzen_rss.render(ROOT, rows) != (ROOT / "dzen-rss.xml").read_text(encoding="utf-8"):
            raise ValueError("Dzen feed changed during cleanup")


if __name__ == "__main__":
    main()
