"""Tests for editorial collection accumulation, guarding and chief-editor release."""
import copy
import json
from pathlib import Path
import tempfile
import unittest

from scripts.site_news_pool import add, next_item
from scripts.auto_editor_workbench import claim_ordinary
from scripts import editorial_collections as c, editorial_routing as routing
from scripts import triage_apply_requests as triage

NOW = "2026-11-25T03:00:00+00:00"
GROUP = "experimental_small_ai_projects"


def fixture():
    pool, _ = add({"schema_version": 1, "note": "Collection fixture.", "items": []}, [
        {"title": "Story about a small experimental game", "source_url": "https://example.org/1"},
        {"title": "Story about another artistic experiment", "source_url": "https://example.org/2"},
        {"title": "Story about a visual world", "source_url": "https://example.org/3"},
        {"title": "Story about independent breakthrough", "source_url": "https://example.org/4"},
        {"title": "Story about a fifth standalone item", "source_url": "https://example.org/5"},
    ], now=NOW)
    routes = {"schema_version": 1, "approved_date": "2026-11-25",
              "source": "test", "source_pool_sha": "test", "note": "test",
              "items": [{"sequence": x["sequence"], "pool_id": x["id"],
                         "lane": "long", "decision": "full"} for x in pool["items"]]}
    return pool, routes, c.empty()


def members(pool, seqs):
    return [{"sequence": seq, "pool_id": pool["items"][seq - 1]["id"]}
            for seq in seqs]


def collection(pool, seqs=(1, 2, 3), *, state="collecting"):
    return {"group": GROUP, "title": "Interesting small AI-generated projects",
            "note": "Collect genuinely different and checked demonstrations.",
            "state": state, "primary_sequence": 1,
            "members": members(pool, seqs)}


def request(value):
    return {"schema_version": 1, "action": "collection_upsert",
            "worker": "hpii-morning-triage",
            "approval": "explicit_chief_editor_chat_command",
            "collection": value}


class CollectionTests(unittest.TestCase):
    def test_collecting_blocks_manual_and_auto_claims(self):
        pool, routes, cols = fixture()
        original = copy.deepcopy(pool)
        p, r, coll, receipt = c.apply_request(
            pool, routes, cols, request(collection(pool)), source="test.json")
        self.assertEqual(receipt["applied"], [1, 2, 3])
        self.assertEqual(pool, original)
        self.assertEqual(coll["items"][0]["state"], "collecting")
        self.assertEqual({x["sequence"]: x["decision"] for x in r["items"]},
                         {1: "defer", 2: "linked_secondary", 3: "linked_secondary",
                          4: "full", 5: "full"})
        mapped = {x["pool_id"]: x for x in r["items"]}
        self.assertFalse(routing.long_allowed(p["items"][0], mapped))
        _, manual = next_item(p, now=NOW, routing=mapped)
        self.assertEqual(manual["sequence"], 4)
        _, auto = claim_ordinary(p, "test-collection-01.json",
                                 now=NOW, routing=mapped)
        self.assertEqual(auto["pool_sequence"], 4)
        self.assertTrue(all(i["status"] == "queued" for i in p["items"]))
        c.validate_document(coll, p, r)

    def test_ready_opens_leader_and_preserves_companions(self):
        pool, routes, cols = fixture()
        p, r, coll, _ = c.apply_request(
            pool, routes, cols, request(collection(pool)), source="create")
        p, r, coll, receipt = c.apply_request(
            p, r, coll, request(collection(pool, state="ready_for_editor")),
            source="chief-release")
        self.assertEqual(receipt["applied"], [1, 2, 3])
        m = {x["pool_id"]: x for x in r["items"]}
        _, chosen = next_item(p, now=NOW, routing=m)
        self.assertEqual(chosen["sequence"], 1)
        _, automated = claim_ordinary(p, "test-collection-02.json",
                                      now=NOW, routing=m)
        self.assertEqual(automated["pool_sequence"], 4)
        self.assertFalse(routing.long_allowed(p["items"][1], m))
        c.validate_document(coll, p, r)

    def test_promoted_ready_leader_preserves_group_and_editor_routing(self):
        pool, routes, cols = fixture()
        value = collection(pool, state="ready_for_editor")
        # Give the ready group a later primary, so FIFO would otherwise pick #1.
        value["primary_sequence"] = 3
        value["members"] = members(pool, (2, 3))
        p, r, coll, _ = c.apply_request(pool, routes, cols, request(value), source="ready")
        before = copy.deepcopy(p)
        req = {"schema_version": 1, "action": "promote_linked_primary",
               "worker": "hpii-morning-triage", "approval": "explicit_chief_editor_chat_command",
               "items": [dict(members(p, (3,))[0], group=GROUP),
                         dict(members(p, (2,))[0], group=GROUP)]}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for rel, payload in ((triage.POOL,p), (triage.ROUTES,r), (c.PATH,coll)):
                dest = root / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_text(json.dumps(payload), encoding="utf-8")
            path = root / triage.REQUESTS / "promote-test.json"
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps(req), encoding="utf-8")
            receipt = triage.consume(root)[path.name]
            self.assertEqual(receipt["applied"], [3])
            self.assertEqual(receipt["skipped"][0]["sequence"], 2)
            p = json.loads((root / triage.POOL).read_text())
            self.assertEqual(json.loads((root / triage.ROUTES).read_text()), r)
            self.assertEqual(json.loads((root / c.PATH).read_text()), coll)
            self.assertEqual(p["items"][2], dict(before["items"][2], priority="high"))
            self.assertEqual(p["items"][:2], before["items"][:2])
            self.assertEqual(p["items"][3:], before["items"][3:])
            self.assertEqual(triage.consume(root), {})
            self.assertEqual(triage.promote_primaries(p,r,coll,req["items"][:1],root=root)[1]["unchanged"], [3])
            mapped = {x["pool_id"]: x for x in r["items"]}
            self.assertEqual(next_item(p, now=NOW, routing=mapped)[1]["sequence"], 3)
            self.assertEqual(claim_ordinary(p, "promote-test.json", now=NOW, routing=mapped)[1]["pool_sequence"], 1)
            replay = c.apply_request(p,r,coll,request(value),source="replay")
            self.assertEqual(replay[:3], (p,r,coll))
            changed = dict(value, note="Revised editorial note.")
            self.assertEqual(c.apply_request(p,r,coll,request(changed),source="update")[0], p)
            owner = {"schema_version":1,"action":"owner_move_route","worker":"hpii-admin-owner",
                     "approval":"explicit_owner_admin_confirmation","decision":"hot",
                     "items":members(before,(3,))}
            out, rr, result = triage.move_route(before,r,coll,owner,root=root,source="owner")
            self.assertEqual(out,p)
            self.assertEqual(rr,r)
            self.assertEqual(result["applied"],[3])
            busy = copy.deepcopy(before)
            busy["items"][2].update(status="in_review", review_started_at=NOW)
            self.assertEqual(triage.promote_primaries(busy,r,coll,req["items"][:1],root=root)[1]["skipped"][0]["reason"],"already_reserved_or_closed")
            self.assertEqual(triage.promote_primaries(before,r,coll,[dict(req["items"][0], group="other")],root=root)[1]["skipped"][0]["reason"],"not_ready_linked_primary")

    def test_collecting_cannot_be_promoted_and_legacy_group_can(self):
        pool,routes,cols = fixture()
        p,r,coll,_ = c.apply_request(pool,routes,cols,request(collection(pool)),source="collecting")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rows = [dict(members(p,(1,))[0], group=GROUP)]
            self.assertEqual(triage.promote_primaries(p,r,coll,rows,root=root)[0],p)
            self.assertEqual(triage.promote_primaries(p,r,coll,rows,root=root)[1]["applied"],[])
            r["items"][0].update(decision="linked_primary",lane="long")
            promoted, summary = triage.promote_primaries(p,r,c.empty(),rows,root=root)
            self.assertEqual(summary["applied"],[1])
            self.assertEqual(promoted["items"][0]["priority"],"high")
            r["items"][1]["group_primary"] = 2
            self.assertEqual(triage.promote_primaries(p,r,c.empty(),rows,root=root)[1]["skipped"][0]["reason"],"inconsistent_linked_group")

    def test_incremental_append_is_not_fixed_to_four(self):
        pool, routes, cols = fixture()
        p, r, coll, _ = c.apply_request(
            pool, routes, cols, request(collection(pool, (1, 2))), source="create")
        self.assertEqual(len(coll["items"][0]["members"]), 2)
        p, r, coll, _ = c.apply_request(
            p, r, coll, request(collection(pool, (1, 2, 3, 4))), source="append")
        self.assertEqual(len(coll["items"][0]["members"]), 4)
        m = {x["pool_id"]: x for x in r["items"]}
        _, manual = next_item(p, now=NOW, routing=m)
        self.assertEqual(manual["sequence"], 5)

    def test_append_ready_preserves_primary_priority_routes_and_claim_order(self):
        for priority in ("normal", "high", "bomb"):
            with self.subTest(priority=priority):
                pool, routes, cols = fixture()
                value = collection(pool, (1, 2), state="ready_for_editor")
                p, r, coll, _ = c.apply_request(pool, routes, cols, request(value), source="ready")
                p["items"][0]["priority"] = priority
                before = copy.deepcopy((p, r, coll))
                expanded = collection(pool, (1, 2, 3), state="ready_for_editor")
                pp, rr, cc, receipt = c.apply_request(p, r, coll, request(expanded), source="append")
                self.assertEqual((p, r, coll), before)
                self.assertEqual(pp, p)
                self.assertEqual(cc["items"], [expanded])
                self.assertEqual(rr["items"][:2], r["items"][:2])
                self.assertEqual(rr["items"][3:], r["items"][3:])
                self.assertEqual(rr["items"][2], dict(members(pool,(3,))[0],
                    lane="hold", decision="linked_secondary", group=GROUP, group_primary=1))
                self.assertEqual(receipt["applied"], [1, 2, 3])
                mapped = {x["pool_id"]: x for x in rr["items"]}
                claimed, chosen = next_item(pp, now=NOW, routing=mapped)
                self.assertEqual(chosen["sequence"], 1)
                self.assertFalse(routing.long_allowed(pp["items"][2], mapped))
                self.assertEqual(c.apply_request(pp, rr, cc, request(expanded), source="replay")[:3],
                                 (pp, rr, cc))
                with self.assertRaisesRegex(ValueError, "reserved"):
                    c.apply_request(claimed, rr, cc,
                        request(collection(pool, (1,2,3,4), state="ready_for_editor")), source="after-claim")

    def test_ready_append_conflicts_are_atomic(self):
        pool, routes, cols = fixture()
        p, r, coll, _ = c.apply_request(pool, routes, cols,
            request(collection(pool, (1,2), state="ready_for_editor")), source="ready")
        expanded = collection(pool, (1,2,3), state="ready_for_editor")
        for seq in (1,2,3):
            busy = copy.deepcopy(p)
            busy["items"][seq-1].update(status="in_review", review_started_at=NOW)
            before = copy.deepcopy((busy,r,coll))
            with self.assertRaisesRegex(ValueError, "reserved"):
                c.apply_request(busy,r,coll,request(expanded),source="conflict")
            self.assertEqual((busy,r,coll),before)
        closed = copy.deepcopy(p)
        closed["items"][0].update(status="approved", review_started_at=NOW,
                                   closed_at=NOW, article_id="approved-story")
        with self.assertRaisesRegex(ValueError, "reserved"):
            c.apply_request(closed,r,coll,request(expanded),source="closed")
        for invalid, message in (
            (dict(expanded, state="collecting"), "preserve readiness"),
            (dict(expanded, primary_sequence=2), "primary"),
            (collection(pool,(1,3),state="ready_for_editor"), "Removing"),
        ):
            with self.assertRaisesRegex(ValueError,message):
                c.apply_request(p,r,coll,request(invalid),source="conflict")
        hot = copy.deepcopy(p)
        hot["items"][2]["priority"] = "high"
        with self.assertRaisesRegex(ValueError,"Hot stories"):
            c.apply_request(hot,r,coll,request(expanded),source="hot")

    def test_ready_append_consumer_rechecks_claim_and_stale_membership(self):
        pool,routes,cols = fixture()
        p,r,coll,_ = c.apply_request(pool,routes,cols,
            request(collection(pool,(1,2),state="ready_for_editor")),source="ready")
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            for rel,data in ((triage.POOL,p),(triage.ROUTES,r),(c.PATH,coll)):
                dest=root/rel
                dest.parent.mkdir(parents=True,exist_ok=True)
                dest.write_text(json.dumps(data),encoding="utf-8")
            reqdir=root/triage.REQUESTS
            reqdir.mkdir(parents=True)
            first=reqdir/"append-a.json"
            first.write_text(json.dumps(request(collection(pool,(1,2,3),state="ready_for_editor"))),encoding="utf-8")
            self.assertEqual(triage.consume(root)[first.name]["status"],"applied")
            self.assertEqual(triage.consume(root),{})
            stale=reqdir/"append-b.json"
            stale.write_text(json.dumps(request(collection(pool,(1,2,4),state="ready_for_editor"))),encoding="utf-8")
            self.assertEqual(triage.consume(root)[stale.name]["status"],"rejected")
            fresh_pool=json.loads((root/triage.POOL).read_text())
            fresh_routes=json.loads((root/triage.ROUTES).read_text())
            mapped={x["pool_id"]:x for x in fresh_routes["items"]}
            claimed,_=next_item(fresh_pool,now=NOW,routing=mapped)
            (root/triage.POOL).write_text(json.dumps(claimed),encoding="utf-8")
            before=[(root/x).read_bytes() for x in (triage.POOL,triage.ROUTES,c.PATH)]
            after_claim=reqdir/"append-c.json"
            after_claim.write_text(json.dumps(request(collection(pool,(1,2,3,4),state="ready_for_editor"))),encoding="utf-8")
            self.assertEqual(triage.consume(root)[after_claim.name]["status"],"rejected")
            self.assertEqual([(root/x).read_bytes() for x in (triage.POOL,triage.ROUTES,c.PATH)],before)

    def test_reject_reserved_item_and_bad_id_without_changes(self):
        pool, routes, cols = fixture()
        pool["items"][1].update(status="in_review", review_started_at=NOW)
        with self.assertRaisesRegex(ValueError, "reserved"):
            c.apply_request(pool, routes, cols, request(collection(pool)),
                            source="conflict")
        self.assertEqual(routes["items"][0]["decision"], "full")
        pool["items"][1].update(status="queued", review_started_at=None)
        wrong = collection(pool)
        wrong["members"][0]["pool_id"] = "n-0000000000000000"
        with self.assertRaisesRegex(ValueError, "unknown"):
            c.apply_request(pool, routes, cols, request(wrong), source="conflict")

    def test_cannot_silently_remove_members(self):
        pool, routes, cols = fixture()
        p, r, coll, _ = c.apply_request(
            pool, routes, cols, request(collection(pool)), source="create")
        with self.assertRaisesRegex(ValueError, "release"):
            c.apply_request(p, r, coll,
                            request(collection(pool, (1, 2))), source="shrink")

    def test_release_individual_breakthrough_for_full_or_hot(self):
        pool, routes, cols = fixture()
        p, r, coll, _ = c.apply_request(
            pool, routes, cols, request(collection(pool)), source="create")
        release = {"schema_version": 1, "action": "collection_release_member",
                   "worker": "hpii-morning-triage",
                   "approval": "explicit_chief_editor_chat_command",
                   "group": GROUP, "member": members(pool, (3,))[0],
                   "decision": "hot"}
        p, r, coll, outcome = c.apply_request(p, r, coll, release, source="release")
        self.assertEqual(outcome["applied"], [3])
        self.assertEqual(p["items"][2]["priority"], "high")
        self.assertEqual([m["sequence"] for m in coll["items"][0]["members"]],
                         [1, 2])
        self.assertEqual(r["items"][2]["decision"], "hot")
        c.validate_document(coll, p, r)

    def test_reject_primary_release(self):
        pool, routes, cols = fixture()
        p, r, coll, _ = c.apply_request(
            pool, routes, cols, request(collection(pool)), source="create")
        release = {"schema_version": 1, "action": "collection_release_member",
                   "worker": "hpii-morning-triage",
                   "approval": "explicit_chief_editor_chat_command",
                   "group": GROUP, "member": members(pool, (1,))[0],
                   "decision": "full"}
        with self.assertRaisesRegex(ValueError, "primary"):
            c.apply_request(p, r, coll, release, source="release")

    def test_reject_unauthorized_stage_transition(self):
        pool, routes, cols = fixture()
        bad = request(collection(pool))
        bad["approval"] = "model_approval"
        with self.assertRaisesRegex(ValueError, "approval"):
            c.validate_request(bad)
        bad = request(collection(pool))
        bad["collection"]["members"][1]["pool_id"] = bad["collection"]["members"][0]["pool_id"]
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            c.validate_request(bad)

    def test_registry_catches_route_drift(self):
        pool, routes, cols = fixture()
        p, r, coll, _ = c.apply_request(
            pool, routes, cols, request(collection(pool)), source="create")
        r["items"][0]["decision"] = "linked_primary"
        r["items"][0]["lane"] = "long"
        with self.assertRaisesRegex(ValueError, "state"):
            c.validate_document(coll, p, r)

    def test_consumer_receipt_is_idempotent_and_old_triage_cannot_override(self):
        pool, routes, cols = fixture()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for rel, data in ((triage.POOL, pool), (triage.ROUTES, routes),
                              (c.PATH, cols)):
                dest = root / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_text(json.dumps(data), encoding="utf-8")
            reqdir = root / triage.REQUESTS
            reqdir.mkdir(parents=True, exist_ok=True)
            req1 = reqdir / "collection-a-001.json"
            req1.write_text(json.dumps(request(collection(pool))), encoding="utf-8")
            first = triage.consume(root)[req1.name]
            self.assertEqual(first["status"], "applied")
            self.assertEqual(first["applied"], [1, 2, 3])
            self.assertEqual(triage.consume(root), {})
            locked = json.loads((root / triage.ROUTES).read_text())
            self.assertEqual(locked["items"][0]["lane"], "hold")
            # A regular triage update bypassing the registry is rejected atomically.
            req2 = reqdir / "collection-b-001.json"
            req2.write_text(json.dumps({
                "schema_version": 1, "action": "apply_approved_triage",
                "worker": "hpii-morning-triage",
                "approval": "explicit_chief_editor_chat_command",
                "items": [{"sequence": 1, "pool_id": pool["items"][0]["id"],
                           "lane": "long", "decision": "full"}]}), encoding="utf-8")
            second = triage.consume(root)[req2.name]
            self.assertEqual(second["status"], "rejected")
            self.assertEqual(locked, json.loads((root / triage.ROUTES).read_text()))
            self.assertEqual(json.loads((root / c.PATH).read_text())["items"][0]["state"],
                             "collecting")


if __name__ == "__main__":
    unittest.main()


class CollectionRevisionTests(unittest.TestCase):
    def plan(self, pool):
        old = collection(pool)
        return {**{k: v for k, v in request(old).items() if k != "collection"}, "action": "collection_revise",
                "expected": [old], "replacement": [],
                "standalone": [dict(m, decision=d) for m, d in zip(
                    old["members"], ["reject_after_verification", "short", "defer"])],
                "legacy": [], "reason": "Chief-approved cleanup of unused members."}

    def setup_revision(self):
        pool, routes, cols = fixture()
        return c.apply_request(pool, routes, cols, request(collection(pool)), source="old")[:3]

    def test_disband_primary_without_ever_opening_rejected_stories(self):
        p, r, cols = self.setup_revision()
        req = self.plan(p)
        np, nr, nc, receipt = c.apply_request(p, r, cols, req, source="new")
        self.assertEqual(np, p)
        self.assertEqual(nc, c.empty())
        self.assertEqual(receipt["applied"], [1, 2, 3])
        self.assertEqual([x["lane"] for x in nr["items"][:3]], ["hold", "short", "hold"])
        self.assertTrue(all("group" not in x for x in nr["items"][:3]))
        self.assertEqual(nr["items"][3:], r["items"][3:])

    def test_fail_closed_on_stale_group_and_incomplete_partition(self):
        p, r, cols = self.setup_revision()
        for change in ("stale", "missing", "duplicate"):
            req = self.plan(p)
            if change == "stale":
                req["expected"][0]["note"] += " changed"
            elif change == "missing":
                req["standalone"].pop()
            else:
                req["standalone"].append(req["standalone"][0])
            before = copy.deepcopy((p, r, cols))
            with self.assertRaises(ValueError):
                c.apply_request(p, r, cols, req, source="new")
            self.assertEqual((p, r, cols), before)

    def test_ready_target_can_keep_primary_and_receive_member(self):
        p, r, cols = self.setup_revision()
        target = dict(collection(p, (4, 5), state="ready_for_editor"),
                      group="target_existing_collection", primary_sequence=4)
        p, r, cols, _ = c.apply_request(p, r, cols, request(target), source="target")
        req = self.plan(p)
        req["expected"].append(target)
        req["standalone"].pop()
        req["replacement"] = [dict(target, members=members(p, (3, 4, 5)))]
        np, nr, nc, _ = c.apply_request(p, r, cols, req, source="new")
        self.assertEqual(np, p)
        self.assertEqual(nc["items"][0]["primary_sequence"], 4)
        self.assertEqual(nr["items"][2]["lane"], "hold")
        self.assertEqual(nr["items"][3], r["items"][3])
        # A newly reserved primary must block the whole operation.
        reserved = copy.deepcopy(p)
        reserved["items"][3].update(status="in_review", review_started_at=NOW)
        with self.assertRaises(ValueError):
            c.apply_request(reserved, r, cols, req, source="new")

    def test_legacy_closed_leader_and_unrelated_routes_are_untouched(self):
        p, r, cols = fixture()
        a, b = members(p, (1, 2))
        group = "legacy_closed_group"
        p["items"][0].update(status="approved", article_id="old-article", review_started_at=NOW, closed_at=NOW)
        r["items"][0] = dict(a, group=group, group_primary=1, lane="long", decision="linked_primary")
        r["items"][1] = dict(b, group=group, group_primary=1, lane="hold", decision="linked_secondary")
        req = self.plan(p)
        req.update(expected=[], standalone=[dict(b, decision="reject_after_verification")],
                   legacy=[dict(group=group, primary=a, article_id="old-article", members=[b])])
        np, nr, nc, _ = c.apply_request(p, r, cols, req, source="new")
        self.assertEqual(np, p)
        self.assertEqual(nr["items"][0], r["items"][0])
        self.assertEqual(nr["items"][1], dict(b, lane="hold", decision="reject_after_verification"))
        req["legacy"][0]["article_id"] = "other"
        with self.assertRaises(ValueError):
            c.apply_request(p, r, cols, req, source="new")
