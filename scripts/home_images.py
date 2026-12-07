"""Homepage-only responsive WebP derivatives. Pure planning; never writes files."""
import hashlib
import html
import io
import json
from pathlib import Path
import re
import sys

CONFIG = Path("data/home_images.json")
FOLDER = Path("assets/thumbs/home-v1")
QUALITY = 78
ROLES = {
    "feature": ((480, 768, 1200), "(max-width: 700px) calc(100vw - 32px), (max-width: 1000px) calc((100vw - 66px)*0.615), (max-width: 1320px) calc((100vw - 98px)*0.39), 470px"),
    "small": ((160, 320, 640), "(max-width: 700px) 110px, (max-width: 1000px) calc((100vw - 66px)*0.307 - 7px), (max-width: 1320px) calc((100vw - 98px)*0.175 - 11px), 205px"),
    "focus": ((240, 480, 640), "(max-width: 700px) calc((100vw - 44px)/2), (max-width: 1000px) calc((100vw - 62px)/2), (max-width: 1320px) calc((100vw - 118px)/4), 301px"),
    "dossier": ((480, 768, 1200), "(max-width: 760px) calc(100vw - 76px), 360px"),
    "switch": ((160, 240), "(max-width: 760px) 70px, 86px"),
}

COVER = re.compile(r"assets/(?:editorial|imported)/[a-zA-Z0-9/_-]+\.(?:webp|png|jpg|jpeg)\Z")
NAME = re.compile(r"[a-f0-9]{64}-[1-9][0-9]{0,3}x[1-9][0-9]{0,4}\.webp\Z")
IMAGE = re.compile(r'<img\b[^>]*>')
SRC = re.compile(r'\bsrc="([^"]+)"')
ATTR = re.compile(r'\s(?:src|srcset|sizes|width|height|loading|fetchpriority|decoding)="[^"]*"')
ROLE = re.compile(r'class="(home-feature-image|home-site-post|home-focus-image|dossier-card-art|dossier-thumb)(?:\s|")')
ROLE_MAP = dict(zip(("home-feature-image","home-site-post","home-focus-image","dossier-card-art","dossier-thumb"),
                    ("feature","small","focus","dossier","switch")))

def enabled(root):
    """Missing config means OFF; malformed config fails safe, never blocks release."""
    try:
        path = Path(root) / CONFIG
        if not path.is_file():
            return False
        value = json.loads(path.read_text(encoding="utf-8"))
        if (not isinstance(value, dict) or set(value) != {"schema_version","enabled"}
                or value["schema_version"] != 1 or type(value["enabled"]) is not bool):
            raise ValueError("Invalid homepage image configuration")
        return value["enabled"]
    except (OSError, ValueError, TypeError) as error:
        warn("configuration", error)
        return False

def warn(source, error):
    print("::warning::HOME_THUMB_FALLBACK " + source + ": " + str(error), file=sys.stderr)

def safe_path(root, rel):
    path = root / rel
    if not path.resolve().is_relative_to(root.resolve()):
        raise ValueError("Path escapes repository")
    if any(p.is_symlink() for p in [path, *path.parents] if p != root and p.is_relative_to(root)):
        raise ValueError("Symlink not allowed for homepage derivative")
    return path

def variants_for(root, src, role, *, generate):
    from PIL import Image, ImageOps
    path = safe_path(root, src)
    original = path.read_bytes()
    fingerprint = hashlib.sha256(original).hexdigest()
    result, outputs = [], {}
    widths, _ = ROLES[role]
    with Image.open(io.BytesIO(original)) as opened:
        im = ImageOps.exif_transpose(opened)
        # Do not flatten alpha or animate a still cover unexpectedly.
        if getattr(opened, "is_animated", False):
            raise ValueError("Animated cover not supported")
        im = im.convert("RGBA" if "A" in im.getbands() else "RGB")
        for w in sorted(set(min(im.width, w) for w in widths)):
            h = max(1, round(im.height * w / im.width))
            rel = FOLDER / f"{fingerprint}-{w}x{h}.webp"
            dest = safe_path(root, rel)
            if dest.is_file():
                with Image.open(dest) as existing:
                    if existing.format != "WEBP" or existing.size != (w,h):
                        raise ValueError("Invalid cached derivative")
                    existing.verify()
            elif generate:
                buf = io.BytesIO()
                im.resize((w,h), Image.Resampling.LANCZOS).save(buf,"WEBP",quality=QUALITY,method=6)
                outputs[dest] = buf.getvalue()
            else:
                raise FileNotFoundError("Missing cached derivative: " + str(rel))
            result.append((rel.as_posix(),w,h))
    return result, outputs

def plan_home_images(root, markup, records, *, generate=False, force=None):
    """Return (HTML, new derivative bytes). Only known published covers, no writes.

    Each card is independent: on failure leave the original tag completely intact.
    No new image URL is emitted without existing or staged bytes.
    """
    root = Path(root)
    if not (enabled(root) if force is None else force):
        return markup, {}
    allowed = {r.get("cover") for r in records if isinstance(r,dict) and isinstance(r.get("cover"),str)}
    outputs, cache = {}, {}
    def replace(m):
        tag = m.group()
        match = SRC.search(tag)
        if not match or match[1] not in allowed or not COVER.fullmatch(match[1]):
            return tag
        src = match[1]
        roles = list(ROLE.finditer(markup[:m.start()]))
        if not roles:
            return tag
        role = ROLE_MAP[roles[-1][1]]
        try:
            key = (src,role)
            if key not in cache:
                cache[key] = variants_for(root,src,role,generate=generate)
            variants, new = cache[key]
            outputs.update(new)
            default,w,h = variants[0]
            attrs = [
                'src="'+default+'"',
                'srcset="'+", ".join(url+" "+str(width)+"w" for url,width,_ in variants)+'"',
                'sizes="'+html.escape(ROLES[role][1],quote=True)+'"',
                'width="'+str(w)+'"', 'height="'+str(h)+'"',
                'loading="'+("eager" if role=="feature" else "lazy")+'"',
                'fetchpriority="high"' if role=="feature" else 'decoding="async"',
            ]
            return ATTR.sub("",tag)[:-1]+" "+" ".join(attrs)+">"
        except (OSError, ValueError, ImportError, RuntimeError) as error:
            warn(src,error)
            return tag
    return IMAGE.sub(replace,markup), outputs

def is_home_derivative(path):
    p = Path(path)
    return p.parent == FOLDER and NAME.fullmatch(p.name) is not None
