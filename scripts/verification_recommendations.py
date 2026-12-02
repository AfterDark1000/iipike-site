"""Immutable editorial suggestions, NOT routing, collection membership or fact checks.

The existing triage consumer persists validated suggestions in SHA-bound receipts.
No extra mutable registry, no status transitions, no reservation or publication.
"""
import copy
import hashlib
import json
from scripts import news_verification as v, site_news_pool

ACTION = "verification_recommend"
PREFIX = "verifier-recommendations-"
KINDS = {"merge", "collection_add", "collection_new", "practical_review"}
READINESS = {"candidate", "needs_verification", "ready_to_propose"}
EVIDENCE = {"confirmed", "partly_confirmed", "unverified"}

def request_shape(req):
    if (type(req) is not dict or set(req) != {"schema_version","action","worker","recommendations"}
            or type(req["schema_version"]) is not int or req["schema_version"] != 1
            or req["action"] != ACTION or req["worker"] != v.WORKER
            or not isinstance(req["recommendations"],list) or not 1 <= len(req["recommendations"]) <= 20):
        raise ValueError("Invalid editorial recommendation request")
    for rec in req["recommendations"]:
        if (type(rec) is not dict or set(rec) != {"kind","title","group","members","rationale","readiness","readiness_reason","archive_context"}
                or rec["kind"] not in KINDS or rec["readiness"] not in READINESS):
            raise ValueError("Invalid recommendation fields")
        v.text(rec["title"],8,240); v.text(rec["rationale"]); v.text(rec["readiness_reason"])
        group=rec["group"]
        if group is not None: v.text(group,1,160)
        if (rec["kind"]=="collection_add" and group is None) or (rec["kind"] in {"collection_new","practical_review"} and group is not None):
            raise ValueError("Recommendation group does not match kind")
        members=rec["members"]
        if not isinstance(members,list) or not (2 if rec["kind"]=="merge" else 1)<=len(members)<=30:
            raise ValueError("Invalid recommendation member count")
        seen_ids,seen_seq=set(),set()
        for member in members:
            rid,seq=v.pair(member)
            if (set(member)!={"pool_id","sequence","verification_revision","evidence_status","confirmed","remaining","sources"}
                    or rid in seen_ids or seq in seen_seq or member["evidence_status"] not in EVIDENCE):
                raise ValueError("Invalid or duplicate recommendation member")
            seen_ids.add(rid);seen_seq.add(seq)
            rev=member["verification_revision"]
            if rev is not None and (type(rev) is not int or rev<1):
                raise ValueError("Invalid evidence revision")
            v.text(member["confirmed"],3,4000);v.text(member["remaining"],3,4000)
            if member["sources"]!=[]: v.sources(member["sources"])
            if rev is None and member["evidence_status"]!="unverified" and not member["sources"]:
                raise ValueError("Confirmed claims need saved verification or examined sources")
        if not any(m["verification_revision"] is not None for m in members):
            raise ValueError("Recommendation must reference a completed verification")
        if rec["readiness"]=="ready_to_propose" and any(m["evidence_status"]!="confirmed" for m in members):
            raise ValueError("Unverified members cannot make a ready recommendation")
        archive=rec["archive_context"]
        if not isinstance(archive,list) or len(archive)>20: raise ValueError("Invalid archive context")
        ids=set()
        for entry in archive:
            if not isinstance(entry,dict) or set(entry)!={"article_id","relevance"}:
                raise ValueError("Invalid archive reference")
            aid=v.text(entry["article_id"],1,160);v.text(entry["relevance"])
            if aid in ids: raise ValueError("Duplicate archive reference")
            ids.add(aid)
    return req

def prepare(req,pool,routes,collections,ledger,*,root,protected,source):
    """Validate whole batch on the current snapshot, return receipt content only."""
    request_shape(req)
    if ledger is None: raise ValueError("Verification registry is not installed")
    by_id={i["id"]:i for i in pool["items"]}
    route_by_id={r["pool_id"]:r for r in routes["items"]}
    groups={c["group"]:c for c in collections["items"]}
    existing_route_groups={r["group"] for r in routes["items"] if r.get("group")}
    archive_path=root/"news.json"
    archive_ids={r["id"] for r in json.loads(archive_path.read_text(encoding="utf-8"))} if archive_path.exists() else set()
    saved=[];seen=set();anchors=set()
    for rec in req["recommendations"]:
        group=rec["group"]
        if group is not None and group not in groups and group not in existing_route_groups:
            raise ValueError("Recommendation refers to an unknown existing group")
        if rec["kind"]=="collection_add" and group not in groups:
            raise ValueError("Collection addition requires an existing collection")
        if any(x["article_id"] not in archive_ids for x in rec["archive_context"]):
            raise ValueError("Unknown published archive reference")
        snap=[]
        for m in rec["members"]:
            rid,seq=v.pair(m)
            item=by_id.get(rid)
            if not item or item["sequence"]!=seq or item["status"]!="queued":
                raise ValueError("Recommendation member is no longer a free pool item: #"+str(seq))
            route=route_by_id.get(rid,{})
            card=ledger["cards"].get(rid)
            rev=m["verification_revision"]
            if rev is not None:
                if not card or not card["history"] or card["history"][-1]["revision"]!=rev:
                    raise ValueError("Stale or missing verification evidence: #"+str(seq))
                anchors.add(seq)
            snap.append({"pool_id":rid,"sequence":seq,"status":item["status"],
                         "route":copy.deepcopy(route) or None,
                         "protected":rid in protected,
                         "verification_reserved":bool(card and card["reservation"]),
                         "verification_revision":rev})
        canonical=copy.deepcopy(rec)
        canonical["members"].sort(key=lambda x:x["sequence"])
        canonical["archive_context"].sort(key=lambda x:x["article_id"])
        digest=hashlib.sha256(json.dumps(canonical,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()).hexdigest()
        if digest in seen: raise ValueError("Duplicate editorial recommendation")
        seen.add(digest)
        saved.append({"recommendation_id":digest,"saved_at":site_news_pool.stamp(),
                      "source":source,**canonical,
                      "member_snapshot":sorted(snap,key=lambda x:x["sequence"]),
                      "group_state":groups[group]["state"] if group in groups else None})
    return {"applied":sorted(anchors),"unchanged":[],"skipped":[],
            "recommendation_count":len(saved),"recommendations":saved}
