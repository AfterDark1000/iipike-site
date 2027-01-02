#!/usr/bin/env python3
"""Read-only homepage image experiment; all generated files live outside checkout."""
import argparse
import hashlib
import html
import json
import re
from pathlib import Path
from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parents[2]
ROLES = {
    "feature": ((480, 768, 1200), "(max-width: 700px) calc(100vw - 32px), (max-width: 1000px) calc((100vw - 66px)*0.615), (max-width: 1320px) calc((100vw - 98px)*0.39), 470px"),
    "small": ((160, 320, 640), "(max-width: 700px) 110px, (max-width: 1000px) calc((100vw - 66px)*0.307 - 7px), (max-width: 1320px) calc((100vw - 98px)*0.175 - 11px), 205px"),
    "focus": ((240, 480, 640), "(max-width: 700px) calc((100vw - 44px)/2), (max-width: 1000px) calc((100vw - 62px)/2), (max-width: 1320px) calc((100vw - 118px)/4), 301px"),
    "dossier": ((480, 768, 1200), "(max-width: 760px) calc(100vw - 76px), 360px"),
    "switch": ((160, 240), "(max-width: 760px) 70px, 86px"),
}
IMAGE = re.compile(r'<img\b[^>]*>')
SOURCE = re.compile(r'\bsrc="([^"]+)"')
ATTR = re.compile(r'\s(?:src|srcset|sizes|width|height|loading|fetchpriority|decoding)="[^"]*"')
COVER = re.compile(r'assets/editorial/[a-z0-9-]+\.(?:webp|png|jpg|jpeg)\Z')
ROLE = re.compile(r'class="(home-feature-image|home-site-post|home-focus-image|dossier-card-art|dossier-thumb)(?:\s|")')
ROLE_MAP = dict(zip(("home-feature-image","home-site-post","home-focus-image","dossier-card-art","dossier-thumb"), ("feature","small","focus","dossier","switch")))

def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def run(out):
    out = out.resolve()
    if out == ROOT or ROOT in out.parents:
        raise ValueError("Output must be outside repository")
    out.mkdir(parents=True, exist_ok=False)
    for name in ("baseline", "optimized"):
        dest = out / name
        (dest / "assets").mkdir(parents=True)
        for path in (ROOT / "assets").iterdir():
            (dest / "assets" / path.name).symlink_to(path, target_is_directory=path.is_dir())
        for path in ("articles", "briefs", "dossier", "rubrics", "entities", "topics", "privacy", "dzen", "threads", "x"):
            if (ROOT / path).exists():
                (dest / path).symlink_to(ROOT / path, target_is_directory=True)
    original = (ROOT / "index.html").read_text(encoding="utf-8")
    (out / "baseline/index.html").write_text(original, encoding="utf-8")
    target = out / "optimized/assets/home-pilot-thumbs"
    target.mkdir()
    images, originals = [], {}
    def replace(m):
        tag = m.group(0)
        src = SOURCE.search(tag)
        if not src or not COVER.fullmatch(src[1]):
            return tag
        src = src[1]
        role_matches = list(ROLE.finditer(original[:m.start()]))
        role = ROLE_MAP[role_matches[-1][1]]
        path = ROOT / src
        old_sha = originals.setdefault(src, digest(path))
        widths, sizes = ROLES[role]
        variants = []
        with Image.open(path) as opened:
            im = ImageOps.exif_transpose(opened).convert("RGB")
            for w in sorted(set(min(im.width, w) for w in widths)):
                h = round(im.height * w / im.width)
                filename = path.stem + "-" + old_sha[:12] + "-q78-" + str(w) + ".webp"
                dst = target / filename
                if not dst.exists():
                    im.resize((w, h), Image.Resampling.LANCZOS).save(dst, "WEBP", quality=78, method=6)
                variants.append({"width":w,"height":h,"bytes":dst.stat().st_size,"url":"assets/home-pilot-thumbs/"+filename})
        default = variants[0]
        attrs = [
            'src="'+default["url"]+'"',
            'srcset="'+", ".join(v["url"]+" "+str(v["width"])+"w" for v in variants)+'"',
            'sizes="'+html.escape(sizes,quote=True)+'"',
            'width="'+str(default["width"])+'"', 'height="'+str(default["height"])+'"',
            'loading="'+("eager" if role=="feature" else "lazy")+'"',
        ]
        if role=="feature":
            attrs.append('fetchpriority="high"')
        else:
            attrs.append('decoding="async"')
        images.append({"source":src,"role":role,"original_bytes":path.stat().st_size,"variants":variants})
        return ATTR.sub("",tag)[:-1]+" "+" ".join(attrs)+">"
    result = IMAGE.sub(replace, original)
    assert len(images) >= 5 and sum(i["role"]=="feature" for i in images)==1
    assert all(digest(ROOT / p)==sha for p,sha in originals.items())
    (out / "optimized/index.html").write_text(result, encoding="utf-8")
    report={"original_unique_bytes":sum((ROOT / p).stat().st_size for p in originals),
            "variant_total_bytes":sum(p.stat().st_size for p in target.glob("*.webp")),
            "images":images}
    (out / "images.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    print("PILOT_IMAGE_SUMMARY "+json.dumps(report,ensure_ascii=False))
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("out",type=Path)
    run(p.parse_args().out)
