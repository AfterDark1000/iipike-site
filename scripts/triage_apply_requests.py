#!/usr/bin/env python3
"""Apply explicitly approved editorial routing decisions via GitHub Actions.

Immutable small request -> SHA-bound receipt; complete pool validator before
any write. Never approve articles, publish, or overwrite active reservations.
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
from scripts import site_news_pool, editorial_routing, editorial_collections, news_verification as verification
from scripts import verification_recommendations as recommendations, auto_editor_cancel

POOL = Path("data/site_news_pool.json")
ROUTES = editorial_routing.ROUTES
REQUESTS = Path("data/editorial_triage/requests")
RECEIPTS = Path("data/editorial_triage/receipts")
NAME = re.compile(r"[a-z0-9][a-z0-9._-]{4,100}\.json\Z")
POOL_ID = re.compile(r"n-[0-9a-f]{16}\Z")
DECISION_LANE = {
    "bomb": "long", "hot": "long", "full": "long", "linked_primary": "long",
    "short": "short", "linked_secondary": "hold", "defer": "hold",
    "reject_after_verification": "hold", "manual": "hold",
}


def read_request(path):
    if (path.is_symlink() or not path.is_file() or
            not NAME.fullmatch(path.name) or path.stat().st_size > 180000):
        raise ValueError("Invalid immutable triage request name/size")
    doc = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(doc, dict) and doc.get("action") == recommendations.ACTION:
        # Previously issued SHA-bound receipts remain readable; new editorial
        # recommendations from the fact-checker are no longer accepted.
        raise ValueError("Verification recommendations retired; sorter owns editorial recommendations")
    if isinstance(doc, dict) and doc.get("action") == auto_editor_cancel.ACTION:
        return auto_editor_cancel.validate_request(doc)
    if isinstance(doc, dict) and doc.get("action") in verification.ACTIONS:
        return verification.request_shape(doc)
    if isinstance(doc, dict) and doc.get("action") in {"owner_close_stale", "owner_move_route"}:
        return validate_owner_operation(doc)
    if isinstance(doc, dict) and doc.get("action") == "promote_linked_primary":
        return validate_promotion(doc)
    if isinstance(doc, dict) and doc.get("action") in {
            "collection_upsert", "collection_release_member", "collection_revise"}:
        return editorial_collections.validate_request(doc)
    if (type(doc) is not dict or
            set(doc) != {"schema_version", "action", "worker", "approval", "items"} or
            doc["schema_version"] != 1 or
            doc["action"] != "apply_approved_triage" or
            doc["worker"] != "hpii-morning-triage" or
            doc["approval"] != "explicit_chief_editor_chat_command" or
            not isinstance(doc["items"], list) or not 1 <= len(doc["items"]) <= 500):
        raise ValueError("Invalid approved triage request; explicit approval required")
    seen_ids, seen_seq = set(), set()
    for row in doc["items"]:
        if (type(row) is not dict or
                not {"sequence", "pool_id", "lane", "decision"} <= set(row) or
                not set(row) <= {"sequence", "pool_id", "lane", "decision", "priority",
                                 "group", "group_primary", "verification_reason", "verification_task"}):
            raise ValueError("Invalid triage item fields")
        seq, rid, dec, lane = (
            row["sequence"], row["pool_id"], row["decision"], row["lane"])
        if (type(seq) is not int or seq < 1 or
                not isinstance(rid, str) or not POOL_ID.fullmatch(rid) or
                dec not in DECISION_LANE or lane != DECISION_LANE[dec]):
            raise ValueError("Invalid triage ID, sequence or lane")
        if rid in seen_ids or seq in seen_seq:
            raise ValueError("Duplicate triage item in one request")
        seen_ids.add(rid)
        seen_seq.add(seq)
        if ("group" in row) != ("group_primary" in row):
            raise ValueError("Incomplete linked group metadata")
        if "group" in row and (not isinstance(row["group"], str) or
                               not row["group"] or
                               type(row["group_primary"]) is not int or
                               row["group_primary"] < 1):
            raise ValueError("Invalid linked group metadata")
        if ("verification_reason" in row) != ("verification_task" in row):
            raise ValueError("Incomplete verification assignment")
        if "verification_reason" in row:
            if dec != "manual" or "group" in row: raise ValueError("Verification assignment only for standalone manual hold")
            verification.text(row["verification_reason"])
            verification.text(row["verification_task"])
        if "priority" in row and (
                row["priority"] not in {"bomb", "high", "normal", "low"} or
                (dec == "bomb" and row["priority"] != "bomb") or
                (dec == "hot" and row["priority"] != "high") or
                (dec != "hot" and row["priority"] == "high") or
                (dec != "bomb" and row["priority"] == "bomb")):
            raise ValueError("Invalid priority for triage decision")
    return doc


OWNER_ROUTES = {"bomb": "bomb", "hot": "high", "full": "normal", "short": "normal", "defer": "low", "manual": "normal"}


def validate_owner_operation(doc):
    move = isinstance(doc, dict) and doc.get("action") == "owner_move_route"
    fields = {"schema_version", "action", "worker", "approval", "items"} | ({"decision"} if move else set())
    if (type(doc) is not dict or set(doc) != fields
            or type(doc["schema_version"]) is not int or doc["schema_version"] != 1
            or doc["action"] not in {"owner_close_stale", "owner_move_route"} or doc["worker"] != "hpii-admin-owner"
            or (move and (type(doc["decision"]) is not str or doc["decision"] not in OWNER_ROUTES))
            or doc["approval"] != "explicit_owner_admin_confirmation"
            or type(doc["items"]) is not list or not 1 <= len(doc["items"]) <= 100):
        raise ValueError("Invalid owner cleanup request")
    ids, seqs = set(), set()
    for row in doc["items"]:
        if (type(row) is not dict or set(row) != {"pool_id", "sequence"}
                or type(row["pool_id"]) is not str or not POOL_ID.fullmatch(row["pool_id"])
                or type(row["sequence"]) is not int or row["sequence"] < 1
                or row["pool_id"] in ids or row["sequence"] in seqs):
            raise ValueError("Invalid or duplicate owner cleanup item")
        ids.add(row["pool_id"])
        seqs.add(row["sequence"])
    return doc


def validate_owner_close(doc):
    if not isinstance(doc, dict) or doc.get("action") != "owner_close_stale":
        raise ValueError("Expected owner closure")
    return validate_owner_operation(doc)


def protected_owner_ids(routes_doc, collections, root):
    protected = {r["pool_id"] for r in routes_doc["items"] if r.get("group")
                 or r["decision"] in {"linked_primary", "linked_secondary"}}
    protected.update(m["pool_id"] for c in collections["items"] for m in c["members"])
    protected.update(editorial_routing.reserved_brief_ids(root))
    return protected


def validate_promotion(doc):
    """Approved sorter request, bound to the exact existing group."""
    if (type(doc) is not dict or set(doc) not in ({"schema_version", "action", "worker", "approval", "items"},
                            {"schema_version", "action", "worker", "approval", "items", "decision"})
            or doc.get("decision", "hot") not in ("hot", "bomb")
            or type(doc["schema_version"]) is not int or doc["schema_version"] != 1
            or doc["action"] != "promote_linked_primary"
            or doc["worker"] != "hpii-morning-triage"
            or doc["approval"] != "explicit_chief_editor_chat_command"
            or type(doc["items"]) is not list or not 1 <= len(doc["items"]) <= 100):
        raise ValueError("Invalid linked promotion approval")
    ids, seqs = set(), set()
    for row in doc["items"]:
        if (type(row) is not dict or set(row) != {"pool_id", "sequence", "group"}
                or type(row["pool_id"]) is not str or not POOL_ID.fullmatch(row["pool_id"])
                or type(row["sequence"]) is not int or row["sequence"] < 1
                or type(row["group"]) is not str or not row["group"]
                or row["pool_id"] in ids or row["sequence"] in seqs):
            raise ValueError("Invalid or duplicate linked promotion item")
        ids.add(row["pool_id"])
        seqs.add(row["sequence"])
    return doc


def promote_primaries(pool, routes_doc, collections, items, *, root, decision="hot"):
    if decision not in ("hot", "bomb"):
        raise ValueError("Invalid primary priority")
    priority = OWNER_ROUTES[decision]
    """Only priority changes; all group routes, members and reservations survive."""
    editorial_collections.validate_document(collections, pool, routes_doc)
    updated = copy.deepcopy(pool)
    by_id = {i["id"]: i for i in updated["items"]}
    routes = {r["pool_id"]: r for r in routes_doc["items"]}
    managed = {c["group"]: c for c in collections["items"]}
    briefs = editorial_routing.reserved_brief_ids(root)
    applied, unchanged, skipped = [], [], []
    for row in items:
        sid, seq = row["pool_id"], row["sequence"]
        item, route = by_id.get(sid), routes.get(sid, {})
        group = route.get("group")
        col = managed.get(group)
        reason = None
        if not item or item["sequence"] != seq:
            reason = "missing_or_changed_id"
        elif item["status"] != "queued":
            reason = "already_reserved_or_closed"
        elif (not group or route.get("decision") != "linked_primary"
              or route.get("lane") != "long" or route.get("group_primary") != seq
              or ("group" in row and row["group"] != group)
              or (col and (col["state"] != "ready_for_editor" or col["primary_sequence"] != seq))):
            reason = "not_ready_linked_primary"
        elif sid in briefs:
            reason = "protected_collection_or_brief"
        elif any(r.get("group_primary") != seq or
                 (r["pool_id"] != sid and (r["decision"] != "linked_secondary" or r["lane"] != "hold"))
                 for r in routes.values() if r.get("group") == group):
            reason = "inconsistent_linked_group"
        if reason:
            skipped.append({"sequence": seq, "reason": reason})
        elif item["priority"] == priority:
            unchanged.append(seq)
        else:
            item["priority"] = priority
            applied.append(seq)
    editorial_collections.validate_document(collections, updated, routes_doc)
    return updated, {"applied": applied, "unchanged": unchanged, "skipped": skipped}


def move_route(pool, routes_doc, collections, request, *, root, source):
    validate_owner_operation(request)
    if request["action"] != "owner_move_route":
        raise ValueError("Expected owner route transfer")
    editorial_collections.validate_document(collections, pool, routes_doc)
    protected = protected_owner_ids(routes_doc, collections, root)
    allowed, skipped, promotions = [], [], []
    decision = request["decision"]
    by_route = {r["pool_id"]: r for r in routes_doc["items"]}
    for row in request["items"]:
        if (decision in ("hot", "bomb") and row["pool_id"] in protected
                and by_route.get(row["pool_id"], {}).get("decision") == "linked_primary"):
            promotions.append(row)
        elif row["pool_id"] in protected:
            skipped.append({"sequence": row["sequence"], "reason": "protected_collection_or_brief"})
        else:
            allowed.append({**row, "decision": decision, "lane": DECISION_LANE[decision],
                            "priority": OWNER_ROUTES[decision]})
    updated, routed, summary = apply_request(pool, routes_doc, {"items": allowed}, source=source)
    summary["skipped"].extend(skipped)
    if promotions:
        updated, promotion_summary = promote_primaries(updated, routed, collections, promotions, root=root, decision=decision)
        for key in summary:
            summary[key].extend(promotion_summary[key])
    editorial_collections.validate_document(collections, updated, routed)
    return updated, routed, summary


def close_stale(pool, routes_doc, collections, request, *, root, now=None):
    """Close only unreserved standalone raw items; preserve IDs and routes."""
    validate_owner_close(request)
    editorial_collections.validate_document(collections, pool, routes_doc)
    result = copy.deepcopy(pool)
    by_id = {x["id"]: x for x in result["items"]}
    protected = protected_owner_ids(routes_doc, collections, root)
    applied, unchanged, skipped = [], [], []
    when = now or site_news_pool.stamp()
    for row in request["items"]:
        sid, seq = row["pool_id"], row["sequence"]
        item = by_id.get(sid)
        reason = None
        if not item or item["sequence"] != seq:
            reason = "missing_or_changed_id"
        elif item["status"] == "rejected":
            unchanged.append(seq)
            continue
        elif item["status"] != "queued":
            reason = "already_reserved_or_closed"
        elif sid in protected:
            reason = "protected_collection_or_brief"
        if reason:
            skipped.append({"sequence": seq, "reason": reason})
            continue
        # Keep original notes; the immutable receipt records the closure reason
        # even when the existing note already uses the full schema allowance.
        marker = "Закрыто владельцем через админку: новость устарела."
        note = (item["note"] + "\n" if item["note"] else "") + marker
        item.update(status="rejected", closed_at=when)
        if len(note) <= 1500:
            item["note"] = note
        applied.append(seq)
    site_news_pool.validate(result)
    editorial_collections.validate_document(collections, result, routes_doc)
    return result, {"applied": applied, "unchanged": unchanged, "skipped": skipped}


def apply_request(pool, routes_doc, request, *, source):
    """Pure no-side-effect merge with fail-closed conflicts and intact WIP."""
    site_news_pool.validate(pool)
    editorial_routing.validate_document(routes_doc, pool)
    updated = copy.deepcopy(pool)
    result = copy.deepcopy(routes_doc)
    by_id = {x["id"]: x for x in updated["items"]}
    original_routing = {x["pool_id"]: x for x in result["items"]}
    applied, unchanged, skipped = [], [], []
    for row in request["items"]:
        item = by_id.get(row["pool_id"])
        seq = row["sequence"]
        if item is None or item["sequence"] != seq:
            skipped.append({"sequence": seq, "reason": "missing_or_changed_id"})
            continue
        if item["status"] != "queued":
            skipped.append({"sequence": seq, "reason": "already_reserved_or_closed"})
            continue
        clean_row = {k: v for k, v in row.items() if k not in {"priority", "verification_reason", "verification_task"}}
        current = original_routing.get(item["id"])
        new_priority = (OWNER_ROUTES[row["decision"]] if row["decision"] in ("bomb", "hot") else
                        row.get("priority", "normal" if item["priority"] == "bomb" else item["priority"]))
        if current == clean_row and item["priority"] == new_priority:
            unchanged.append(seq)
            continue
        original_routing[item["id"]] = clean_row
        item["priority"] = new_priority
        applied.append(seq)
    result["items"] = sorted(original_routing.values(), key=lambda x: x["sequence"])
    if applied:
        result["source"] = source
        result["approved_date"] = site_news_pool.stamp()[:10]
        result["note"] = "Approved decisions merged by immutable GitHub triage request; no publishing."
    site_news_pool.validate(updated)
    editorial_routing.validate_document(result, updated)
    return updated, result, {
        "applied": applied, "unchanged": unchanged, "skipped": skipped
    }


def consume(root=ROOT, *, intake_root=None):
    root = Path(root)
    pool_path, route_path = root / POOL, root / ROUTES
    pool = json.loads(pool_path.read_text(encoding="utf-8"))
    route = json.loads(route_path.read_text(encoding="utf-8"))
    site_news_pool.validate(pool)
    editorial_routing.validate_document(route, pool, require_all=True)
    collections_path = root / editorial_collections.PATH
    collections = (json.loads(collections_path.read_text(encoding="utf-8"))
                   if collections_path.exists() else editorial_collections.empty())
    editorial_collections.validate_document(collections, pool, route)
    orig_pool, orig_route, orig_collections = (
        copy.deepcopy(pool), copy.deepcopy(route), copy.deepcopy(collections))
    ledger = verification.load(root)
    original_ledger = copy.deepcopy(ledger)
    verification.validate(ledger,pool,{r["pool_id"]:r for r in route["items"]})
    req_dir, rec_dir = root / REQUESTS, root / RECEIPTS
    outputs = {}
    if not req_dir.exists():
        return outputs
    for req_path in sorted(req_dir.iterdir()):
        if req_path.is_symlink() or not req_path.is_file() or not NAME.fullmatch(req_path.name):
            raise ValueError("Unsafe triage request entry")
        digest = hashlib.sha256(req_path.read_bytes()).hexdigest()
        receipt_path = rec_dir / req_path.name
        if receipt_path.exists():
            old = json.loads(receipt_path.read_text(encoding="utf-8"))
            if old.get("request_sha256") != digest:
                raise ValueError("Approved triage request was changed after applying")
            if old.get("status") not in {"applied", "partial_conflict", "no_changes", "rejected"}:
                raise ValueError("Invalid triage receipt")
            continue
        try:
            request = read_request(req_path)
            source = (REQUESTS / req_path.name).as_posix()
            next_ledger=copy.deepcopy(ledger)
            action=request["action"]
            protected=protected_owner_ids(route,collections,root)
            active_cards={r["pool_id"] for r in route["items"]
                          if r["decision"]=="manual" and r["lane"]=="hold" and not r.get("group")
                          and next_ledger is not None}
            if action == recommendations.ACTION:
                summary = recommendations.prepare(
                    request, pool, route, collections, ledger, root=root,
                    protected=protected, source=source)
                next_pool, next_route, next_collections = pool, route, collections
            elif action in verification.ACTIONS:
                next_ledger,next_pool,next_route,summary=verification.apply(
                    next_ledger,pool,route,request,root=root,protected=protected,source=source)
                next_collections=collections
            elif action == auto_editor_cancel.ACTION:
                if request["pool_id"] in protected or request["pool_id"] in active_cards:
                    raise ValueError("Protected item requires separate review")
                next_pool, next_route, summary = auto_editor_cancel.close(
                    root, intake_root, pool, route, request, source=source)
                next_collections = collections
            elif action == "owner_close_stale":
                if any(x["pool_id"] in active_cards for x in request["items"]):
                    raise ValueError("Use verification approval to close quarantine items")
                next_pool, summary = close_stale(pool, route, collections, request, root=root)
                next_route, next_collections = route, collections
            elif request["action"] == "owner_move_route":
                if any(x["pool_id"] in active_cards for x in request["items"]):
                    raise ValueError("Use verification approval to move quarantine items")
                if next_ledger is not None and request["decision"]=="manual":
                    raise ValueError("Use verification assignment with reason and task")
                next_pool, next_route, summary = move_route(pool, route, collections, request, root=root, source=source)
                next_collections = collections
            elif request["action"] == "promote_linked_primary":
                next_pool, summary = promote_primaries(pool, route, collections, request["items"], root=root, decision=request.get("decision", "hot"))
                next_route, next_collections = route, collections
            elif request["action"] in {"collection_upsert", "collection_release_member", "collection_revise"}:
                members=request.get("collection",{}).get("members",[])
                if action == "collection_revise":
                    members = request["standalone"] + [m for col in request["replacement"] for m in col["members"]]
                if any(x["pool_id"] in active_cards for x in members):
                    raise ValueError("Quarantine items require verification approval before collection membership")
                next_pool, next_route, next_collections, summary = (
                    editorial_collections.apply_request(
                        pool, route, collections, request, source=source, root=root))
            else:
                if next_ledger is not None:
                    current={r["pool_id"]:r for r in route["items"]}
                    for row in request["items"]:
                        rid=row["pool_id"]
                        if rid in active_cards:
                            card=next_ledger["cards"].get(rid)
                            if (row["decision"]!="manual" or row.get("group") or
                                (card and (card["reservation"] or
                                 (verification.pending(card) and "verification_reason" in row)))):
                                raise ValueError("Quarantine requires current, explicitly approved sorter decision")
                        if row["decision"]=="manual" and (rid not in active_cards or rid not in next_ledger["cards"]) and "verification_reason" not in row:
                            raise ValueError("New quarantine route requires reason and task")
                        if row["decision"]=="manual" and rid in protected:
                            raise ValueError("Protected group or brief cannot enter quarantine")
                next_pool, next_route, summary = apply_request(
                    pool, route, request, source=source)
                next_collections = collections
                if next_ledger is not None:
                    items={i["id"]:i for i in next_pool["items"]}
                    for row in request["items"]:
                        if (row["sequence"] in summary["applied"]+summary["unchanged"]
                            and row["decision"]=="manual" and "verification_reason" in row):
                            verification.enroll(next_ledger,items[row["pool_id"]],site_news_pool.stamp(),
                                row["verification_reason"],row["verification_task"])
                            if row["sequence"] in summary["unchanged"]:
                                summary["unchanged"].remove(row["sequence"]);summary["applied"].append(row["sequence"])
            # Rejected requests cannot leave partial mutations for later requests.
            editorial_collections.validate_document(
                next_collections, next_pool, next_route)
            verification.validate(next_ledger,next_pool,{r["pool_id"]:r for r in next_route["items"]})
            pool, route, collections, ledger = next_pool, next_route, next_collections, next_ledger
            outcome = ("partial_conflict" if summary["skipped"] else
                       "applied" if summary["applied"] else "no_changes")
            receipt = {
                "schema_version": 1, "request": req_path.name,
                "request_sha256": digest, "status": outcome, **summary
            }
        except (ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
            receipt = {
                "schema_version": 1, "request": req_path.name,
                "request_sha256": digest, "status": "rejected",
                "error": str(exc)[:450]
            }
        outputs[req_path.name] = receipt
    site_news_pool.validate(pool)
    editorial_routing.validate_document(route, pool, require_all=True)
    editorial_collections.validate_document(collections, pool, route)
    if collections != orig_collections:
        collections_path.parent.mkdir(parents=True, exist_ok=True)
        collections_path.write_text(
            json.dumps(collections, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8")
    if pool != orig_pool:
        pool_path.write_text(json.dumps(pool, ensure_ascii=False, indent=2) + "\n",
                             encoding="utf-8")
    if route != orig_route:
        route_path.write_text(json.dumps(route, ensure_ascii=False, indent=2) + "\n",
                              encoding="utf-8")
    verification.validate(ledger,pool,{r["pool_id"]:r for r in route["items"]})
    if ledger != original_ledger:
        (root/verification.PATH).write_text(json.dumps(ledger,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    rec_dir.mkdir(parents=True, exist_ok=True)
    for name, doc in outputs.items():
        (rec_dir / name).write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n",
                                    encoding="utf-8")
    return outputs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--consume", action="store_true")
    parser.add_argument("--intake-root", type=Path)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if args.check:
        pool = json.loads((ROOT / POOL).read_text(encoding="utf-8"))
        doc = json.loads((ROOT / ROUTES).read_text(encoding="utf-8"))
        collections_path = ROOT / editorial_collections.PATH
        collections = (json.loads(collections_path.read_text(encoding="utf-8"))
                       if collections_path.exists() else editorial_collections.empty())
        editorial_collections.validate_document(collections, pool, doc)
        verification.validate(verification.load(ROOT),pool,{r["pool_id"]:r for r in doc["items"]})
        print({"routes": len(editorial_routing.validate_document(doc, pool, require_all=True)),
               "collections": len(collections["items"])})
        return
    if not args.consume:
        parser.error("Use --consume or --check")
    print(json.dumps(consume(intake_root=args.intake_root), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
