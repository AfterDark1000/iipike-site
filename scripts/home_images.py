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
    "models": ((320, 480, 800), "(max-width: 700px) calc((100vw - 32px)*0.4), (max-width: 1320px) calc((100vw - 100px)/3), 407px"),
    "focus": ((240, 480, 640), "(max-width: 700px) calc((100vw - 44px)/2), (max-width: 1000px) calc((100vw - 62px)/2), (max-width: 1320px) calc((100vw - 118px)/4), 301px"),
    "dossier": ((480, 768, 1200), "(max-width: 760px) calc(100vw - 76px), 360px"),
    "home2_focus": ((160, 320, 640), "(max-width: 700px) 104px, (max-width: 1000px) calc((100vw - 72px)/2), 207px"),
    "home2_lead": ((480, 768, 1200), "(max-width: 700px) calc(100vw - 56px), (max-width: 1160px) calc((100vw - 84px)/2), 538px"),
    "home2_story": ((160, 320, 640), "(max-width: 700px) 104px, (max-width: 1300px) 12vw, 156px"),
    "home2_dossier": ((160, 320), "110px"),
    "switch": ((160, 240), "(max-width: 760px) 70px, 86px"),
}

COVER = re.compile(r"assets/(?:editorial|imported)/[a-zA-Z0-9/_-]+\.(?:webp|png|jpg|jpeg)\Z")
NAME = re.compile(r"[a-f0-9]{64}-[1-9][0-9]{0,3}x[1-9][0-9]{0,4}\.webp\Z")
IMAGE = re.compile(r'<img\b[^>]*>')
SRC = re.compile(r'\bsrc="([^"]+)"')
ATTR = re.compile(r'\s(?:src|srcset|sizes|width|height|loading|fetchpriority|decoding)="[^"]*"')
ROLE = re.compile(r'class="(home-feature-image|home-site-post|home-focus-image|models-day-card|dossier-card-art|dossier-thumb|home2-focus-card|home2-lead|home2-story|home2-dossier-item)(?:\s|")')
ROLE_MAP = dict(zip(("home-feature-image","home-site-post","home-focus-image","models-day-card","dossier-card-art","dossier-thumb"),
                    ("feature","small","focus","models","dossier","switch")))
ROLE_MAP.update({"home2-focus-card":"home2_focus", "home2-lead":"home2_lead",
                 "home2-story":"home2_story", "home2-dossier-item":"home2_dossier"})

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

def variants_for(root, src, role, *, generate, regenerate=frozenset()):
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
            if dest.is_file() and rel.as_posix() not in regenerate:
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

def plan_home_images(root, markup, records, *, generate=False, force=None, regenerate=frozenset()):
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
                cache[key] = variants_for(root,src,role,generate=generate,regenerate=regenerate)
            variants, new = cache[key]
            outputs.update(new)
            default,w,h = variants[0]
            eager = role in ("feature", "home2_lead") or (
                role == "home2_focus" and 'fetchpriority="high"' in tag)
            attrs = [
                'src="'+default+'"',
                'srcset="'+", ".join(url+" "+str(width)+"w" for url,width,_ in variants)+'"',
                'sizes="'+html.escape(ROLES[role][1],quote=True)+'"',
                'width="'+str(w)+'"', 'height="'+str(h)+'"',
                'loading="'+("eager" if eager else "lazy")+'"',
                'fetchpriority="high"' if eager else 'decoding="async"',
            ]
            return ATTR.sub("",tag)[:-1]+" "+" ".join(attrs)+">"
        except Exception as error:
            # Isolate decoder/encoder failures (including Pillow-specific errors)
            # to this optional derivative, not the article publication.
            warn(src,error)
            return tag
    return IMAGE.sub(replace,markup), outputs

def is_home_derivative(path):
    p = Path(path)
    return p.parent == FOLDER and NAME.fullmatch(p.name) is not None


def verify_new_derivatives(root, paths):
    """Only exact deterministic new files referenced by the canonical home."""
    root = Path(root)
    paths = set(paths)
    if not paths:
        return
    if not all(is_home_derivative(p) for p in paths):
        raise ValueError("Unexpected homepage derivative path")
    if not enabled(root):
        raise ValueError("Homepage derivatives disabled")
    from scripts.site_home import plan_home
    records = json.loads((root / "news.json").read_text(encoding="utf-8"))
    actual = (root / "index.html").read_text(encoding="utf-8")
    expected, outputs = plan_home(actual, records, root=root, generate=True, regenerate=paths)
    for path in paths:
        dest = root / path
        if (path not in expected or path not in actual or dest not in outputs
                or safe_path(root,path).read_bytes() != outputs[dest]):
            raise ValueError("Unexpected or noncanonical homepage derivative: " + path)


def verify_staged(root):
    """Validate additions only; never permit overwriting/deleting a cache file."""
    import subprocess
    root = Path(root)
    def git(*args):
        return subprocess.check_output(["git",*args],cwd=root,text=True)
    all_paths = set(git("diff","--cached","--name-only","--","assets/thumbs/").splitlines())
    additions = set(git("diff","--cached","--name-only","--diff-filter=A","--","assets/thumbs/").splitlines())
    if all_paths != additions:
        raise ValueError("Homepage derivatives must be new files only")
    if git("diff","--name-only","--","index.html","assets/thumbs/").strip():
        raise ValueError("Unstaged homepage changes during derivative verification")
    verify_new_derivatives(root, additions)
    print("Verified new homepage derivatives:",len(additions))


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify-staged",action="store_true",required=True)
    parser.parse_args()
    verify_staged(Path("."))
