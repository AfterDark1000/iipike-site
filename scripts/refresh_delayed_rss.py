#!/usr/bin/env python3
"""Advance delayed RSS independently from site publication."""
import datetime as dt
import json
from pathlib import Path
import sys
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from scripts.social_release_delay import STATE, load_policy, load_state, advance, load_dzen_requests
from scripts import build_dzen_rss, build_vk_rss

def refresh(root=ROOT, *, now=None):
    policy = load_policy(root)
    if policy is None:
        print("RSS_DELAY disabled")
        return False
    old = load_state(root, policy)
    rows = json.loads((root/"news.json").read_text(encoding="utf-8"))
    new = advance(policy, old, rows, now or dt.datetime.now(dt.timezone.utc),
                  dzen_requests=load_dzen_requests(root))
    if new == old:
        print("RSS_DELAY no newly due articles; keep both feeds unchanged")
        return False
    state_path = root/STATE
    original = state_path.read_bytes()
    state_path.write_text(json.dumps(new, ensure_ascii=False, indent=2)+"\n",encoding="utf-8")
    try:
        dzen, dzen_images = build_dzen_rss.render_bundle(root, rows)
        vk, vk_images = build_vk_rss.render(root, rows)
        outputs = {root/"dzen-rss.xml":dzen, root/"vk-rss.xml":vk}
        for path, xml in outputs.items():
            before = ET.parse(path).getroot().findall("./channel/item")
            after = ET.fromstring(xml).findall("./channel/item")
            if before and not after:
                raise ValueError("Refusing to empty a previously populated RSS: "+path.name)
        for path, raw in {**dzen_images, **vk_images}.items():
            if path.is_symlink() or (path.is_file() and path.read_bytes()!=raw):
                raise ValueError("Refusing to overwrite RSS image: "+str(path))
        for path,raw in {**dzen_images, **vk_images}.items():
            if not path.is_file():
                path.parent.mkdir(parents=True,exist_ok=True)
                path.write_bytes(raw)
        for path,xml in outputs.items():
            if path.read_text(encoding="utf-8")!=xml:
                path.write_text(xml,encoding="utf-8")
    except Exception:
        state_path.write_bytes(original)
        raise
    print("RSS_DELAY admitted",json.dumps(new,ensure_ascii=False))
    return True

if __name__=="__main__":
    refresh()
