#!/usr/bin/env python3
"""Fallback for manual ChatGPT editor claims; never publishes or approves.

All writes must be committed together on a fresh main snapshot, with a
non-force push and a full retry after any conflicting update.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
import subprocess
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from scripts import site_news_pool, editorial_routing, editorial_collections
import copy

POOL = Path("data/site_news_pool.json")
REQUESTS = Path("data/editorial_claims/requests")
RECEIPTS = Path("data/editorial_claims/receipts")
NAME = re.compile(r"manual-[a-z0-9][a-z0-9_-]{7,95}\.json\Z")
BODY = {"schema_version": 1, "action": "claim_next", "worker": "hpii-manual-editor"}

STATES = {"reserved", "no_long_news", "rejected", "probe_ok", "checkpointed", "returned", "closed_rejected", "closed_approved"}
COMMON = {"schema_version", "action", "worker"}
PAIR = {"pool_id", "pool_sequence"}
EXACT = COMMON | PAIR | {"human_authorized"}
BOUND = COMMON | {"claim_request", "pool_id", "pool_sequence", "claimed_at", "expected_note", "note"}


def approved_story(root, req):
    slug, sha = req["article_id"], req["story_sha"]
    if not isinstance(slug, str) or not site_news_pool.SLUG.fullmatch(slug):
        raise ValueError("Invalid article ID")
    if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise ValueError("Invalid approved story blob SHA")
    path = "refs/remotes/origin/editorial-intake:editorial_inbox/stories/" + slug + ".json"
    try:
        actual = subprocess.check_output(["git", "rev-parse", path], cwd=root, text=True).strip()
        if actual != sha:
            raise ValueError("Approved story changed")
        story = json.loads(subprocess.check_output(["git", "cat-file", "blob", sha], cwd=root))
    except subprocess.CalledProcessError as exc:
        raise ValueError("Approved story not found in editorial-intake") from exc
    if (story.get("id") != slug or story.get("status") != "editor_approved"
            or story.get("approved_by") != "human_editor" or not story.get("approved_at")):
        raise ValueError("Story not explicitly human-approved")


def close_collection_members(root, current, primary, req, now):
    """Resolve membership from the current server-side registry, not free-text notes."""
    routes_doc = json.loads((root / editorial_routing.ROUTES).read_text(encoding="utf-8"))
    routes = editorial_routing.validate_document(routes_doc, current)
    route = routes.get(primary["id"], {})
    supplied = req.get("included_pool_ids")
    if "included_pool_ids" in req and (type(supplied) is not list or
            any(type(x) is not str for x in supplied) or len(set(supplied)) != len(supplied)):
        raise ValueError("Invalid included_pool_ids")
    group = route.get("group")
    if not group:
        if supplied:
            raise ValueError("Standalone article cannot close other candidates")
        return current, []
    if (route.get("group_primary") != primary["sequence"] or
            route.get("lane") != "long" or route.get("decision") not in {"linked_primary", "hot"}):
        raise ValueError("Only the collection primary may approve the group")
    path = root / editorial_collections.PATH
    doc = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else editorial_collections.empty()
    editorial_collections.validate_document(doc, current, routes_doc)
    col = next((c for c in doc["items"] if c["group"] == group), None)
    members = {r["pool_id"]: r for r in routes.values() if r.get("group") == group
               and r["pool_id"] != primary["id"]}
    if any(r.get("group_primary") != primary["sequence"] or
           r["decision"] != "linked_secondary" or r["lane"] != "hold" for r in members.values()):
        raise ValueError("Inconsistent collection secondary route")
    if col is not None:
        if col["state"] != "ready_for_editor":
            raise ValueError("Collection is not ready for editor")
        selected = set(members)
        if supplied is not None and set(supplied) != selected:
            raise ValueError("Ready collection approval requires all registered members")
    else:
        # Legacy groups were sometimes only suggestions to combine. Never infer
        # that all related topics were actually included in the approved story.
        if supplied is None:
            raise ValueError("Legacy group approval requires explicit included_pool_ids")
        selected = set(supplied)
        if not selected <= set(members):
            raise ValueError("Included candidate is not a member of this group")
    result = copy.deepcopy(current)
    closed = []
    stamp = now or site_news_pool.stamp()
    for item in result["items"]:
        if item["id"] not in selected:
            continue
        if item["status"] == "approved" and item["article_id"] == req["article_id"]:
            continue
        if item["status"] != "queued":
            raise ValueError("Collection secondary is reserved or already closed: " + str(item["sequence"]))
        if item["priority"] in ("bomb", "high"):
            raise ValueError("Refusing to absorb standalone high-priority candidate")
        marker = f'Объединено с №{primary["sequence"]}, article_id={req["article_id"]}'
        note = item["note"]
        if note:
            note += "\n"
        if len(note + marker) > 1500:
            raise ValueError("Collection note too long; preserve history before approval")
        item.update(status="approved", closed_at=stamp, article_id=req["article_id"], note=note+marker)
        closed.append({"pool_id": item["id"], "pool_sequence": item["sequence"],
                       "article_id": item["article_id"]})
    site_news_pool.validate(result)
    editorial_collections.validate_document(doc, result, routes_doc)
    return result, closed


def exact_claim_shape(req):
    return (type(req) is dict and set(req) == EXACT
            and type(req.get("schema_version")) is int and req["schema_version"] == 1
            and req.get("action") == "claim_exact" and req.get("worker") == BODY["worker"]
            and req.get("human_authorized") is True
            and type(req.get("pool_sequence")) is int and req["pool_sequence"] > 0
            and isinstance(req.get("pool_id"), str)
            and re.fullmatch(r"n-[0-9a-f]{16}", req["pool_id"]) is not None)


def claim_exact(root, current, routes, req, stamp):
    if not exact_claim_shape(req):
        raise ValueError("Exact claim requires explicit human selection and exact identity")
    item = next((x for x in current["items"] if x["id"] == req["pool_id"]), None)
    if (item is None or item["sequence"] != req["pool_sequence"] or item["status"] != "queued"
            or not editorial_routing.long_allowed(item, routes)
            or item["id"] in editorial_routing.reserved_brief_ids(root)
            or (routes.get(item["id"], {}).get("group")
                and routes[item["id"]].get("decision") not in {"linked_primary", "hot"})):
        raise ValueError("Exact candidate is not a free long-lane news item")
    updated = copy.deepcopy(current)
    target = next(x for x in updated["items"] if x["id"] == item["id"])
    target.update(status="in_review", review_started_at=stamp)
    site_news_pool.validate(updated)
    return updated, copy.deepcopy(target)


def reconcile_approved(root, current, routes, req, base, now):
    """Explicit owner-confirmed repair of a missed closure, never a new approval.
    Verify the exact saved human-approved story and retain all route/claim history.
    No source-URL or similarity-only inference and no stealing active reservations.
    """
    fields = COMMON | PAIR | {"human_authorized", "article_id", "story_sha", "expected_note", "note"}
    if (set(req) not in (fields, fields | {"included_pool_ids"})
            or req.get("human_authorized") is not True
            or type(req.get("pool_sequence")) is not int
            or not isinstance(req.get("pool_id"), str)
            or not isinstance(req.get("expected_note"), str)
            or not isinstance(req.get("note"), str) or not req["note"].strip()
            or len(req["note"]) > 1500):
        raise ValueError("Invalid explicit approved-story reconciliation")
    approved_story(root, req)
    item = next((x for x in current["items"] if x["id"] == req["pool_id"]), None)
    if item is None or item["sequence"] != req["pool_sequence"]:
        raise ValueError("Reconciliation identity mismatch")
    # A queued item can still have an independently reserved verification card.
    ledger_path = root / "data/editorial_verification.json"
    if ledger_path.is_file():
        cards = json.loads(ledger_path.read_text(encoding="utf-8"))["cards"]
        for rid in [item["id"], *(req.get("included_pool_ids") or [])]:
            if cards.get(rid, {}).get("reservation"):
                raise ValueError("Reconciliation cannot steal a verification reservation")
    if any(rid in editorial_routing.reserved_brief_ids(root)
           for rid in (req.get("included_pool_ids") or [])):
        raise ValueError("Reconciliation cannot steal a brief reservation")
    if item["status"] == "approved" and item["article_id"] == req["article_id"]:
        # Replay is safe; a prior partial group closure must still be repaired
        # explicitly, never inferred from matching article title or URL.
        if req.get("included_pool_ids"):
            changed, merged = close_collection_members(root, current, item, req, now)
        else:
            changed, merged = current, []
        return changed, {**base, "status": "closed_approved", "pool_id": item["id"],
                         "pool_sequence": item["sequence"], "pool_status": "approved",
                         "article_id": req["article_id"], "story_sha": req["story_sha"],
                         "merged_members": merged, "already_closed": True}
    route = routes.get(item["id"], {})
    if (item["status"] != "queued" or item["note"] != req["expected_note"]
            or item["note"].startswith(("AUTO_EDITOR claim=", "SHORT_EDITOR claim="))
            or (route.get("lane", "long") != "long"
                and route.get("decision") != "reject_after_verification")
            or item["id"] in editorial_routing.reserved_brief_ids(root)):
        raise ValueError("Reconciliation candidate is protected, changed or not queued")
    if route.get("group") and route.get("decision") not in {"linked_primary", "hot"}:
        raise ValueError("Only the existing primary may reconcile group members")
    changed = copy.deepcopy(current)
    target = next(x for x in changed["items"] if x["id"] == item["id"])
    note = (target["note"] + "\n" if target["note"] else "") + req["note"]
    if len(note) > 1500:
        raise ValueError("Reconciliation would truncate existing note")
    target.update(status="approved", closed_at=now or site_news_pool.stamp(),
                  article_id=req["article_id"], note=note)
    changed, merged = close_collection_members(root, changed, target, req, now)
    site_news_pool.validate(changed)
    return changed, {**base, "status": "closed_approved", "pool_id": item["id"],
                     "pool_sequence": item["sequence"], "pool_status": "approved",
                     "article_id": req["article_id"], "story_sha": req["story_sha"],
                     "merged_members": merged, "reconciled": True}


def bound_action(root, current, req, base, now):
    action = req["action"]
    fields = BOUND | ({"article_id", "story_sha", "human_authorized"} if action == "approve"
                      else {"human_authorized"} if action == "return" else set())
    if action == "approve" and "included_pool_ids" in req:
        fields = fields | {"included_pool_ids"}
    if set(req) != fields or (action in {"return", "approve"} and req.get("human_authorized") is not True):
        raise ValueError("Invalid bound request or missing human authorization")
    name = req["claim_request"]
    if not isinstance(name, str) or not NAME.fullmatch(name):
        raise ValueError("Invalid original claim request")
    receipt_path = root / RECEIPTS / name
    request_path = root / REQUESTS / name
    if any(p.is_symlink() or not p.is_file() for p in (receipt_path, request_path)):
        raise ValueError("Missing original manual claim")
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    if (receipt.get("status") != "reserved" or receipt.get("worker") != BODY["worker"]
            or receipt.get("request") != name
            or receipt.get("request_sha256") != hashlib.sha256(request_path.read_bytes()).hexdigest()
            or not (json.loads(request_path.read_bytes()) == BODY
                    or (exact_claim_shape(json.loads(request_path.read_bytes()))
                        and all(json.loads(request_path.read_bytes())[k] == req[k] for k in PAIR)))
            or any(receipt.get(k) != req[k] for k in ("pool_id", "pool_sequence", "claimed_at"))):
        raise ValueError("Claim identity mismatch")
    item = next((i for i in current["items"] if i["id"] == req["pool_id"]), None)
    if (item is None or item["status"] != "in_review" or item["sequence"] != req["pool_sequence"]
            or item["review_started_at"] != req["claimed_at"] or item["note"] != req["expected_note"]
            or item["note"].startswith(("AUTO_EDITOR claim=", "SHORT_EDITOR claim="))):
        raise ValueError("Stale or foreign reservation/checkpoint")
    note = req["note"]
    if not isinstance(note, str) or not note.strip() or len(note) > 1500:
        raise ValueError("Invalid checkpoint or decision note")
    if note.startswith(("AUTO_EDITOR claim=", "SHORT_EDITOR claim=")):
        raise ValueError("Foreign worker marker forbidden")
    merged = []
    if action == "checkpoint":
        changed, target = site_news_pool.checkpoint(current, item["id"], note)
        status = "checkpointed"
    else:
        if action == "approve":
            approved_story(root, req)
        changed, target = site_news_pool.transition(current, item["id"], action,
            article_id=req.get("article_id"), note=note, now=now)
        if action == "approve":
            changed, merged = close_collection_members(root, changed, target, req, now)
        status = {"return": "returned", "reject": "closed_rejected", "approve": "closed_approved"}[action]
    return changed, {**base, "status": status, "pool_id": target["id"],
                     "pool_sequence": target["sequence"], "pool_status": target["status"],
                     "claimed_at": target["review_started_at"], "note": target["note"],
                     **({"merged_members": merged} if action == "approve" else {})}


def dump(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8")


def consume(root=ROOT, *, now=None):
    root = Path(root)
    original = json.loads((root / POOL).read_text(encoding="utf-8"))
    site_news_pool.validate(original)
    route_path = root / editorial_routing.ROUTES
    if not route_path.is_file():
        raise ValueError("Missing routing registry; refusing manual claim")
    routes_doc = json.loads(route_path.read_text(encoding="utf-8"))
    routes = editorial_routing.validate_document(routes_doc, original, require_all=True)
    current = original
    req_dir, rec_dir = root / REQUESTS, root / RECEIPTS
    out = {}
    if not req_dir.exists():
        return out
    for path in sorted(req_dir.iterdir()):
        if path.is_symlink() or not path.is_file() or not NAME.fullmatch(path.name):
            raise ValueError("Unsafe manual claim request entry")
        raw = path.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        receipt = rec_dir / path.name
        base = {"schema_version": 1, "request": path.name,
                "request_sha256": digest, "worker": BODY["worker"]}
        if receipt.exists() or receipt.is_symlink():
            if receipt.is_symlink() or not receipt.is_file():
                raise ValueError("Unsafe manual claim receipt")
            old = json.loads(receipt.read_text(encoding="utf-8"))
            if (any(old.get(k) != v for k, v in base.items()) or
                    old.get("status") not in STATES):
                raise ValueError("Invalid or modified acknowledged manual claim")
            continue
        try:
            if len(raw) > 4096:
                raise ValueError("Request too large")
            req = json.loads(raw)
            if (type(req) is not dict or type(req.get("schema_version")) is not int
                    or req["schema_version"] != 1 or req.get("worker") != BODY["worker"]
                    or req.get("action") not in {"claim_next", "claim_exact", "reconcile_approved", "probe", "checkpoint", "return", "reject", "approve"}):
                raise ValueError("Invalid manual claim request")
            action = req["action"]
            if action in {"claim_next", "probe"} and set(req) != COMMON:
                raise ValueError("Invalid claim/probe fields")
            if action == "reconcile_approved":
                current, out[path.name] = reconcile_approved(root, current, routes, req, base, now)
                continue
            if action == "claim_exact":
                stamp = now or datetime.now(timezone.utc).isoformat(timespec="microseconds")
                current, item = claim_exact(root, current, routes, req, stamp)
                out[path.name] = {**base, "status": "reserved", "pool_id": item["id"],
                                  "pool_sequence": item["sequence"], "claimed_at": item["review_started_at"],
                                  "effective_priority": editorial_routing.effective_priority(item, routes)}
                continue
            if action in {"checkpoint", "return", "reject", "approve"}:
                current, out[path.name] = bound_action(root, current, req, base, now)
                continue
        except (ValueError, TypeError, UnicodeError, KeyError) as exc:
            out[path.name] = {**base, "status": "rejected", "error": str(exc)[:400]}
            continue
        # Canonical Python logic owns FIFO, effective priority, route and status.
        # Do not suppress errors from the actual pool/route validation.
        stamp = now or datetime.now(timezone.utc).isoformat(timespec="microseconds")
        proposed, item = site_news_pool.next_item(current, now=stamp, routing=routes)
        if action == "probe":
            site_news_pool.validate(proposed)
            editorial_routing.validate_document(routes_doc, proposed, require_all=True)
            out[path.name] = {**base, "status": "probe_ok", "pool_unchanged": True,
                              "candidate_available": item is not None}
            continue
        current = proposed
        if item is None:
            out[path.name] = {**base, "status": "no_long_news"}
        else:
            out[path.name] = {**base, "status": "reserved",
                "pool_id": item["id"], "pool_sequence": item["sequence"],
                "claimed_at": item["review_started_at"],
                "effective_priority": editorial_routing.effective_priority(item, routes)}
    site_news_pool.validate(current)
    editorial_routing.validate_document(routes_doc, current, require_all=True)
    if current != original:
        dump(root / POOL, current)
    for name, record in out.items():
        dump(rec_dir / name, record)
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--consume", action="store_true", required=True)
    args = parser.parse_args()
    print(json.dumps(consume(), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
