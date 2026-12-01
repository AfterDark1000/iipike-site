"""Validate and apply an owner correction without publishing a new article."""
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from scripts.site_rich_text import markdown_to_blocks, validate_blocks, image_asset
import io

ID = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\Z")
SHA = re.compile(r"[a-f0-9]{40}\Z")
RID = re.compile(r"[a-f0-9]{32}\Z")
DIR = Path("data/article_edits")
UPLOAD_NAME = re.compile(r"owner-[a-f0-9]{32}\.webp\Z")
MAX_UPLOAD = 450000


def json_text(data):
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def git_blob(path):
    raw = path.read_bytes()
    return hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()


def text_hash(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def images(blocks):
    return [b for b in blocks if b["type"] == "image"]


def added_images(before, after):
    """Keep every existing image block, in the same relative order."""
    rest = iter(before)
    wanted = next(rest, None)
    added = []
    for block in after:
        if block == wanted:
            wanted = next(rest, None)
        else:
            added.append(block)
    if wanted is not None:
        raise ValueError("Existing images and their order must remain unchanged")
    return added


def upload_valid(value):
    return (isinstance(value, dict) and set(value) == {"name", "sha"}
            and isinstance(value["name"], str) and UPLOAD_NAME.fullmatch(value["name"])
            and isinstance(value["sha"], str) and SHA.fullmatch(value["sha"]))


def original_markdown(root, data):
    if "original_article_markdown" not in data:
        if "article_edit_id" in data:
            raise ValueError("Incomplete article revision provenance")
        return data.get("article_markdown")
    slug = data["slug"]
    original = data["original_article_markdown"]
    current = data["article_markdown"]
    marker = read(root / DIR / "applied" / (slug + ".json"))
    expected = {"schema_version": 1, "article_id": slug,
                "request_id": data.get("article_edit_id"),
                "original_sha256": text_hash(original),
                "edited_sha256": text_hash(current)}
    if marker != expected or not RID.fullmatch(str(expected["request_id"])):
        raise ValueError("Invalid article revision provenance")
    before, after = images(markdown_to_blocks(original)), images(markdown_to_blocks(current))
    additions = added_images(before, after)
    for block in additions:
        prefix = "illustrations/" + slug + "/"
        src = block["src"]
        if not src.startswith(prefix) or not UPLOAD_NAME.fullmatch(src[len(prefix):]):
            raise ValueError("Unverified additional illustration")
        asset = root / image_asset(src)
        if not asset.is_file() or asset.is_symlink():
            raise ValueError("Missing additional illustration")
    if additions and len({b["src"] for b in after}) != len(after):
        raise ValueError("Duplicate additional illustration")
    return original


def request_valid(req, slug):
    return (isinstance(req, dict)
            and set(req) in ({"schema_version","article_id","request_id","base_sha","article_markdown"},
                             {"schema_version","article_id","request_id","base_sha","article_markdown","illustration"})
            and ("illustration" not in req or upload_valid(req["illustration"]))
            and req["schema_version"] == 1 and req["article_id"] == slug
            and isinstance(req["request_id"], str) and RID.fullmatch(req["request_id"])
            and isinstance(req["base_sha"], str) and SHA.fullmatch(req["base_sha"])
            and isinstance(req["article_markdown"], str)
            and 1 <= len(req["article_markdown"].encode("utf-8")) <= 120000)


def apply_request(root, slug, req):
    from scripts.publish_approved_article import approved_article, render_article
    from scripts.site_related import catalog_entries
    from scripts.site_entities import load_registry
    from scripts.site_dossier import load_ids
    from scripts.build_dzen_rss import render_bundle
    from scripts.dzen_table_images import TABLE_NAME
    if not ID.fullmatch(slug) or len(slug) > 72 or not request_valid(req, slug):
        raise ValueError("Invalid article edit request")
    path = root / "content/approved" / (slug + ".json")
    page = root / "articles" / slug / "index.html"
    records = read(root / "news.json")
    row = next((r for r in records if r.get("id") == slug), None)
    if not row or not page.is_file() or not path.is_file():
        raise ValueError("Only an existing published article may be edited")
    if git_blob(path) != req["base_sha"]:
        raise ValueError("Article changed since opening; reload and reapply edits")
    data = approved_article(root, slug)
    if not isinstance(data.get("article_markdown"), str) or data.get("dzen_id"):
        raise ValueError("Only native site-first Markdown articles are supported")
    original = original_markdown(root, data)
    body = req["article_markdown"].strip()
    blocks = markdown_to_blocks(body)
    validate_blocks(blocks)
    existing = images(data["paragraphs"])
    new = images(blocks)
    upload = req.get("illustration")
    extra = added_images(existing, new)
    asset, raw = None, None
    if upload:
        src = "illustrations/" + slug + "/" + upload["name"]
        if len(extra) != 1 or extra[0]["src"] != src or any(b["src"] == src for b in existing):
            raise ValueError("New illustration must appear exactly once in this article")
        staged = root / DIR / "uploads" / slug / upload["name"]
        asset = root / image_asset(src)
        if asset.exists() or asset.is_symlink() or not staged.is_file() or staged.is_symlink():
            raise ValueError("Illustration missing or would overwrite an existing asset")
        if not 1 <= staged.stat().st_size <= MAX_UPLOAD or git_blob(staged) != upload["sha"]:
            raise ValueError("Illustration upload hash or size mismatch")
        raw = staged.read_bytes()
        from PIL import Image
        try:
            with Image.open(io.BytesIO(raw)) as pic:
                if (pic.format != "WEBP" or pic.width < 700 or pic.height < 100
                        or max(pic.size) > 2000 or pic.width * pic.height > 4000000
                        or getattr(pic, "is_animated", False)):
                    raise ValueError("Invalid illustration format or dimensions")
                pic.verify()
            with Image.open(io.BytesIO(raw)) as pic:
                pic.load()
        except (OSError, Image.DecompressionBombError) as error:
            raise ValueError("Invalid illustration image") from error
    elif extra:
        raise ValueError("Existing images and their order must remain unchanged; upload a new illustration")
    if body == data["article_markdown"]:
        return {}
    updated = dict(data, article_markdown=body, paragraphs=blocks,
                   original_article_markdown=original, article_edit_id=req["request_id"])
    marker = {"schema_version":1,"article_id":slug,"request_id":req["request_id"],
              "original_sha256":text_hash(original),"edited_sha256":text_hash(body)}
    catalog = catalog_entries(root) if data.get("related_dzen_ids") else {}
    html = render_article(updated, records, catalog, registry=load_registry(root),
                          dossier_ids=load_ids(root))
    outputs = {}
    if asset is not None:
        asset.parent.mkdir(parents=True, exist_ok=True)
        with asset.open("xb") as stream:
            stream.write(raw)
    try:
        rss, derivatives = render_bundle(root, records, staged=updated)
        expected = (root / "assets/dzen" / slug / ("inline-" + upload["name"] + ".jpg")
                    if upload else None)
        for dest, value in derivatives.items():
            if dest.is_symlink():
                raise ValueError("Unexpected Dzen image symlink")
            if dest.is_file():
                if dest == expected or dest.read_bytes() != value:
                    raise ValueError("Dzen derivative would overwrite an asset")
            elif dest == expected or (dest.parent == root/"assets/dzen"/slug
                                     and TABLE_NAME.fullmatch(dest.name)):
                outputs[dest] = value
            else:
                raise ValueError("Unrelated Dzen JPEG missing or stale")
        if asset is not None:
            outputs[asset] = raw
    finally:
        if asset is not None:
            asset.unlink()
    outputs.update({path:json_text(updated), page:html, root/"dzen-rss.xml":rss,
                    root/DIR/"applied"/(slug+".json"):json_text(marker)})
    return outputs


def process(root=ROOT):
    for path in sorted((root / DIR / "requests").glob("*.json")):
        slug = path.stem
        if not ID.fullmatch(slug) or len(slug) > 72:
            continue
        req = read(path)
        receipt = root / DIR / "receipts" / path.name
        if receipt.exists() and read(receipt).get("request_id") == req.get("request_id"):
            continue
        if not request_valid(req, slug):
            raise ValueError("Malformed request: "+slug)
        try:
            outputs = apply_request(root, slug, req)
            result = {"request_id":req["request_id"],"status":"applied" if outputs else "unchanged"}
        except ValueError as error:
            outputs = {}
            result = {"request_id":req["request_id"],"status":"rejected","error":str(error)[:700]}
        for dest, value in outputs.items():
            dest.parent.mkdir(parents=True, exist_ok=True)
            if isinstance(value, bytes):
                dest.write_bytes(value)
            else:
                dest.write_text(value, encoding="utf-8")
        if req.get("illustration"):
            staged = root / DIR / "uploads" / slug / req["illustration"]["name"]
            if staged.is_file() and not staged.is_symlink():
                staged.unlink()
        receipt.parent.mkdir(parents=True, exist_ok=True)
        receipt.write_text(json_text(result), encoding="utf-8")
        print("ARTICLE_EDIT", slug, result["status"], flush=True)
        return
    print("ARTICLE_EDIT idle", flush=True)


if __name__ == "__main__":
    process()
