#!/usr/bin/env python3
"""Chief-authorized cancellation of an unhanded autonomous text approval.

Stage a canonical rejection in intake, with the exact old approval archived
byte-for-byte. Only *after* the intake commit succeeds may triage close the
matching main reservation. Never return it to queued or edit a story.
"""
import argparse
import copy
import hashlib
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from scripts import site_news_pool, editorial_routing

ACTION = "cancel_auto_approval"
INBOX = Path("editorial_inbox")
REQ = Path("data/editorial_triage/requests")
REC = Path("data/editorial_triage/receipts")
SHA = re.compile(r"[0-9a-f]{40}\Z")
CLAIM = re.compile(r"[a-z0-9][a-z0-9._-]{4,100}\.json\Z")
FIELDS = {"schema_version", "action", "worker", "approval", "sequence", "pool_id",
          "article_id", "claim", "review_started_at", "revision", "draft_sha",
          "decision_sha", "reason"}


def validate_request(req):
    if (type(req) is not dict or set(req) != FIELDS or req["schema_version"] != 1
            or req["action"] != ACTION or req["worker"] != "hpii-morning-triage"
            or req["approval"] != "explicit_chief_editor_chat_command"
            or type(req["sequence"]) is not int or req["sequence"] < 1
            or type(req["revision"]) is not int or req["revision"] < 1
            or not re.fullmatch(r"n-[0-9a-f]{16}", req["pool_id"])
            or not site_news_pool.SLUG.fullmatch(req["article_id"])
            or not CLAIM.fullmatch(req["claim"])
            or not SHA.fullmatch(req["draft_sha"]) or not SHA.fullmatch(req["decision_sha"])
            or type(req["reason"]) is not str or not 10 <= len(req["reason"]) <= 900):
        raise ValueError("Invalid exact autonomous cancellation request")
    site_news_pool.utc_time(req["review_started_at"])
    return req


def blob(raw):
    return hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()


def load(path):
    if not path.is_file() or path.is_symlink():
        raise ValueError("Missing or unsafe record: " + path.name)
    return json.loads(path.read_bytes())


def paths(req):
    stem = f'{req["article_id"]}-r{req["revision"]}'
    return (INBOX / "auto_drafts" / (req["article_id"] + ".json"),
            INBOX / "auto_decisions" / (stem + ".json"),
            INBOX / "auto_decision_history" / (stem + "-" + req["decision_sha"] + ".json"))


def check_main(root, pool, routes, req):
    site_news_pool.validate(pool)
    item = next((x for x in pool["items"] if x["id"] == req["pool_id"]), {})
    expected_note = f'AUTO_EDITOR claim={req["claim"]}; article_id={req["article_id"]}'
    if (item.get("sequence") != req["sequence"] or item.get("status") != "in_review"
            or item.get("review_started_at") != req["review_started_at"]
            or item.get("note") != expected_note or item.get("article_id") is not None):
        raise ValueError("Autonomous reservation changed")
    route = next((x for x in routes["items"] if x["pool_id"] == req["pool_id"]), {})
    if (not route or route.get("group") or route.get("lane") != "long"
            or req["pool_id"] in editorial_routing.reserved_brief_ids(root)):
        raise ValueError("Autonomous reservation is grouped or reserved for a brief")
    receipt = load(root / "data/auto_editor/receipts" / req["claim"])
    for key, want in {"status": "reserved", "request": req["claim"],
                      "pool_id": req["pool_id"], "pool_sequence": req["sequence"],
                      "article_id": req["article_id"], "claimed_at": req["review_started_at"]}.items():
        if receipt.get(key) != want:
            raise ValueError("Claim receipt changed: " + key)
    raw = (root / "data/auto_editor/requests" / req["claim"]).read_bytes()
    if hashlib.sha256(raw).hexdigest() != receipt.get("request_sha256"):
        raise ValueError("Claim request does not match receipt")
    aid = req["article_id"]
    public = load(root / "news.json")
    if any(row.get("id") == aid or row.get("url") == f"articles/{aid}/" for row in public):
        raise ValueError("Article already published")
    if ((root / "articles" / aid).exists() or
            (root / INBOX / "stories" / (aid + ".json")).exists() or
            (root / INBOX / "covers" / (aid + ".webp")).exists()):
        raise ValueError("Published article directory exists")


def check_intake(root, req):
    draft_path, decision_path, archived_path = (root / p for p in paths(req))
    aid = req["article_id"]
    if ((root / INBOX / "stories" / (aid + ".json")).exists()
            or (root / INBOX / "covers" / (aid + ".webp")).exists()
            or list((root / INBOX / "auto_handoffs").glob(aid + "-r*-v*.json"))
            or list((root / INBOX / "superseded").glob(aid + "*"))):
        raise ValueError("Article already handed off or in publication intake")
    draft = load(draft_path)
    if blob(draft_path.read_bytes()) != req["draft_sha"]:
        raise ValueError("Draft blob changed")
    for key, want in {"article_id": aid, "revision": req["revision"],
                      "pool_id": req["pool_id"], "pool_sequence": req["sequence"],
                      "request": req["claim"], "status": "ready_for_review"}.items():
        if draft.get(key) != want:
            raise ValueError("Draft identity changed: " + key)
    current = load(decision_path)
    archived = archived_path.exists()
    old_path = archived_path if archived else decision_path
    old = load(old_path)
    if blob(old_path.read_bytes()) != req["decision_sha"]:
        raise ValueError("Original approval blob changed")
    for key, want in {"article_id": aid, "revision": req["revision"],
                      "updated_at": draft["updated_at"], "draft_blob_sha": req["draft_sha"],
                      "action": "approve_text", "status": "text_approved_cover_pending",
                      "decided_by": "AfterDark1000"}.items():
        if old.get(key) != want:
            raise ValueError("Approval identity changed: " + key)
    # Existing consumers already recognize canonical rejection. The old exact
    # blob is preserved in an explicit immutable historical path.
    rejection = {**old, "action": "reject", "status": "rejected",
                 "note": req["reason"] + " | Отменённое утверждение SHA: " + req["decision_sha"],
                 "channel": "hpii-chief-approved-cancellation"}
    rejection.pop("issue_number", None)
    if archived:
        rejection["decided_at"] = current.get("decided_at")
        site_news_pool.utc_time(rejection["decided_at"])
        if current != rejection:
            raise ValueError("Existing cancellation does not match approval and request")
    else:
        rejection["decided_at"] = site_news_pool.stamp()
        # No current-revision cover approval may race with the cancellation.
        for path in (root / INBOX / "auto_cover_decisions").glob(f'{aid}-r{req["revision"]}-v*.json'):
            if load(path).get("action") == "approve_cover":
                raise ValueError("Cover approval exists; requires separate review")
    return decision_path, archived_path, rejection, archived


def prepare(root, intake, pool, routes, req):
    validate_request(req)
    check_main(root, pool, routes, req)
    decision, archive, rejection, already = check_intake(intake, req)
    if already:
        return []
    archive.parent.mkdir(parents=True, exist_ok=True)
    with archive.open("xb") as out:
        out.write(decision.read_bytes())
    decision.write_text(json.dumps(rejection, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return [str(p.relative_to(intake)) for p in (decision, archive)]


def close(root, intake, pool, routes, req, *, source):
    validate_request(req)
    if intake is None:
        raise ValueError("Confirmed intake cancellation required")
    check_main(root, pool, routes, req)
    decision, archive, _, already = check_intake(intake, req)
    if not already:
        raise ValueError("Approval not yet cancelled in intake")
    updated, _ = site_news_pool.transition(pool, req["pool_id"], "reject",
        note=req["reason"] + "; claim=" + req["claim"] + "; approval_sha=" + req["decision_sha"])
    routed = copy.deepcopy(routes)
    row = next(x for x in routed["items"] if x["pool_id"] == req["pool_id"])
    row.update(lane="hold", decision="reject_after_verification")
    routed.update(source=source, approved_date=site_news_pool.stamp()[:10],
                  note="Chief-approved autonomous cancellation; no publication.")
    return updated, routed, {"applied": [req["sequence"]], "unchanged": [], "skipped": [],
                            "cancelled_decision_blob": blob(decision.read_bytes()),
                            "archived_approval_blob": blob(archive.read_bytes())}


def pending(root):
    for path in sorted((root / REQ).glob("*.json")):
        if (root / REC / path.name).exists():
            continue
        req = load(path)
        if isinstance(req, dict) and req.get("action") == ACTION:
            yield path, req


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--intake", type=Path)
    parser.add_argument("--pending", action="store_true")
    args = parser.parse_args()
    if args.pending:
        print("yes" if any(pending(ROOT)) else "no")
        return
    if args.intake is None:
        parser.error("--intake required")
    pool = load(ROOT / "data/site_news_pool.json")
    routes = load(ROOT / editorial_routing.ROUTES)
    staged = []
    for path, req in pending(ROOT):
        try:
            staged.extend(prepare(ROOT, args.intake, pool, routes, req))
        except (ValueError, TypeError, KeyError, FileNotFoundError) as error:
            print(f"{path.name}: cancellation refused: {error}", file=sys.stderr)
    print(json.dumps(staged))


if __name__ == "__main__":
    main()
