"""Manual private pilot. No scheduler or public publishing."""
import argparse
import json
import os
import stat
from pathlib import Path
from scripts.livejournal_client import LiveJournal
from scripts.livejournal_delivery import deliver
from scripts.livejournal_guard import exclusive_run, verify_public_page
from scripts.livejournal_ledger import Ledger
from scripts.livejournal_source import article_payload

def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--article", required=True)
    parser.add_argument("--send-private", action="store_true")
    args = parser.parse_args()
    root = args.root.resolve()
    state = args.state.resolve()
    state.mkdir(mode=0o700, parents=True, exist_ok=True)
    if stat.S_IMODE(state.stat().st_mode) & 0o077:
        raise SystemExit("State directory must be private (0700)")
    with exclusive_run(state / "run.lock"):
        rows = json.loads((root / "news.json").read_text(encoding="utf-8"))
        selected = [r for r in rows if r.get("id") == args.article]
        if len(selected) != 1:
            raise SystemExit("Expected exactly one indexed article")
        source, fields = article_payload(root, selected[0], private=True)
        page = root / selected[0]["url"] / "index.html"
        if not verify_public_page(source, page):
            raise SystemExit("Public deployment not verified; no send")
        if not args.send_private:
            print("DRY RUN: verified", source)
            return
        config = state / "credentials.json"
        if config.is_symlink() or stat.S_IMODE(config.stat().st_mode) & 0o077:
            raise SystemExit("Credentials must be a private file (0600)")
        settings = json.loads(config.read_text(encoding="utf-8"))
        if settings["username"] != "iipike":
            raise SystemExit("Unexpected journal")
        client = LiveJournal(settings["username"], settings["password"],
                             curl_ipv4=True, contact_email=settings["contact_email"])
        ledger = Ledger(state / "private-pilot.sqlite")
        result = deliver(client, ledger, args.article, source, fields,
                         lambda url: verify_public_page(url, page))
        print(result["status"])
        if result["status"] != "LJ_PUBLISHED":
            raise SystemExit(1)
        print(result["remote_url"])

if __name__ == "__main__":
    main()
