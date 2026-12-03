"""Validate and apply an owner correction without publishing a new article."""
import hashlib
import json
import re
import sys
import os
import subprocess
import tempfile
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
            and ("target" not in req or req["target"] == "inbox")
            and set(req)-{"target"} in ({"schema_version","article_id","request_id","base_sha","article_markdown"},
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


def inbox_edit_plan(root, slug, req, source):
    """Pure validation of one existing approved inbox article; no route/approval changes."""
    if not request_valid(req, slug) or req.get("target") != "inbox":
        raise ValueError("Invalid inbox edit request")
    doc = json.loads(source)
    if (doc.get("id") != slug or doc.get("status") != "editor_approved"
            or doc.get("approved_by") != "human_editor"
            or not isinstance(doc.get("article_markdown"), str)):
        raise ValueError("Only approved inbox Markdown articles are supported")
    path = Path("editorial_inbox/stories") / (slug + ".json")
    before = markdown_to_blocks(doc["article_markdown"])
    body = req["article_markdown"].strip()
    after = markdown_to_blocks(body)
    validate_blocks(after)
    upload = req.get("illustration")
    asset = None
    raw = None
    if upload:
        asset = Path("editorial_inbox/illustrations") / slug / upload["name"]
        staged = root / DIR / "uploads" / slug / upload["name"]
        if not staged.is_file() or staged.is_symlink() or git_blob(staged) != upload["sha"]:
            raise ValueError("Illustration upload hash or size mismatch")
        raw = staged.read_bytes()
        from PIL import Image
        if not 5000 <= len(raw) <= MAX_UPLOAD:
            raise ValueError("Inbox illustration must be 5 KB to 450 KB")
        try:
            with Image.open(io.BytesIO(raw)) as pic:
                if (pic.format != "WEBP" or pic.width < 700 or pic.height < 320
                        or max(pic.size) > 2000 or pic.width * pic.height > 4000000
                        or getattr(pic, "is_animated", False)):
                    raise ValueError("Invalid inbox illustration format or dimensions")
                pic.verify()
            with Image.open(io.BytesIO(raw)) as pic:
                pic.load()
        except (OSError, Image.DecompressionBombError) as exc:
            raise ValueError("Invalid inbox illustration") from exc
        if sum(b["src"] == "illustrations/" + slug + "/" + upload["name"]
               for b in images(after)) != 1:
            raise ValueError("New illustration must appear exactly once")
    # An already applied request can be replayed after a receipt push conflict.
    # The caller must additionally verify the exact uploaded asset in Git.
    if doc["article_markdown"] == body:
        return {}, asset, raw
    actual = hashlib.sha1(b"blob " + str(len(source)).encode() + b"\\0" + source).hexdigest()
    if actual != req["base_sha"]:
        raise ValueError("Inbox article changed since opening; reload and reapply edits")
    extra = added_images(images(before), images(after))
    if upload:
        if len(extra) != 1 or extra[0]["src"] != "illustrations/" + slug + "/" + upload["name"]:
            raise ValueError("Only the new uploaded illustration can be added")
    elif extra:
        raise ValueError("Upload each new illustration with its text reference")
    if len({b["src"] for b in images(after)}) != len(images(after)):
        raise ValueError("Duplicate illustration reference")
    updated = dict(doc, article_markdown=body)
    return {path:json_text(updated).encode("utf-8"), **({asset:raw} if asset else {})}, asset, raw


def apply_inbox_request(root, slug, req):
    """Same serialized workflow as publication; atomic non-force intake commit.
    If the article was published while the request waited, apply to the public
    source only when the exact inbox snapshot transferred at release matches.
    """
    from scripts.site_first_inbox import validate_story, illustrations_info
    records = read(root / "news.json")
    published = any(r.get("id") == slug for r in records)
    page = root / "articles" / slug / "index.html"
    approved = root / "content/approved" / (slug + ".json")
    story = Path("editorial_inbox/stories") / (slug + ".json")
    if published or page.exists() or approved.exists():
        if not (published and page.is_file() and approved.is_file()):
            raise ValueError("Inconsistent published article; no inbox write")
        live = read(approved)
        body = req["article_markdown"].strip()
        # Recovery after the intake commit succeeded but its receipt was delayed
        # until after the article was published.
        if live.get("article_markdown") == body:
            if req.get("illustration"):
                asset = root / "assets/editorial/inline" / slug / req["illustration"]["name"]
                if not asset.is_file() or asset.is_symlink() or git_blob(asset) != req["illustration"]["sha"]:
                    raise ValueError("Published illustration differs from request")
            return {}, True
        snapshot = root / story
        if (not snapshot.is_file() or git_blob(snapshot) != req["base_sha"]
                or read(snapshot).get("article_markdown") != live.get("article_markdown")):
            raise ValueError("Article published or changed since opening; reload and reapply")
        converted = dict(req, base_sha=git_blob(approved))
        return apply_request(root, slug, converted), True

    def git(*args, data=None, env=None, check=True):
        return subprocess.run(["git", *args], cwd=root, input=data,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              env=env, check=check)
    git("fetch","origin","editorial-intake")
    ref = git("rev-parse","origin/editorial-intake").stdout.decode().strip()
    def get(path, optional=False):
        r = git("show",ref + ":" + path.as_posix(),check=False)
        if r.returncode:
            if optional:
                return None
            raise ValueError("Missing inbox source or illustration: "+path.as_posix())
        return r.stdout
    source = get(story)
    changes, asset, raw = inbox_edit_plan(root, slug, req, source)
    if asset:
        existing = get(asset, optional=True)
        if not changes:
            if existing != raw:
                raise ValueError("Previously applied illustration does not match request")
        elif existing is not None:
            raise ValueError("Illustration path already exists")
    if not changes:
        return {}, True
    # Validate against live publication catalog, including all referenced
    # existing images. Never stage incomplete artwork or change other fields.
    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp)
        (stage/"news.json").write_bytes((root/"news.json").read_bytes())
        for path, value in changes.items():
            p=stage/path;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(value)
        blocks = markdown_to_blocks(req["article_markdown"].strip())
        for block in images(blocks):
            p = Path("editorial_inbox") / block["src"]
            image_asset(block["src"])
            if not block["src"].startswith("illustrations/"+slug+"/"):
                raise ValueError("Illustration belongs to another article")
            if p not in changes:
                target=stage/p;target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(get(p))
        validate_story(stage,slug)
        _, missing = illustrations_info(stage,slug,blocks)
        if missing:
            raise ValueError("Missing inbox illustrations")
        # A temporary Git index avoids touching the main checkout. One commit
        # contains both the approved text and its artwork. No forced updates.
        index = stage/"git-index"
        env = dict(os.environ,GIT_INDEX_FILE=str(index))
        git("read-tree",ref,env=env)
        for path,value in changes.items():
            blob=git("hash-object","-w","--stdin",data=value,env=env).stdout.decode().strip()
            git("update-index","--add","--cacheinfo","100644,"+blob+","+path.as_posix(),env=env)
        tree=git("write-tree",env=env).stdout.decode().strip()
        commit=git("-c","user.name=github-actions[bot]","-c","user.email=41898282+github-actions[bot]@users.noreply.github.com",
                   "commit-tree",tree,"-p",ref,"-m","editorial: apply owner queued article edit "+slug,env=env).stdout.decode().strip()
        git("push","origin",commit+":refs/heads/editorial-intake")
    return {}, True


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
            if req.get("target") == "inbox":
                outputs, applied = apply_inbox_request(root, slug, req)
            else:
                outputs = apply_request(root, slug, req)
                applied = bool(outputs)
            result = {"request_id":req["request_id"],"status":"applied" if applied else "unchanged"}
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
                if req.get("target") == "inbox" and result["status"] == "rejected":
                    result["retained_illustration"] = req["illustration"]["name"]
                else:
                    staged.unlink()
        receipt.parent.mkdir(parents=True, exist_ok=True)
        receipt.write_text(json_text(result), encoding="utf-8")
        print("ARTICLE_EDIT", slug, result["status"], flush=True)
        return
    print("ARTICLE_EDIT idle", flush=True)


if __name__ == "__main__":
    process()
