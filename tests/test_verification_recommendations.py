import copy
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from scripts import triage_apply_requests as t, news_verification as v, verification_recommendations as q, editorial_collections as c
from test_triage_apply_requests import fixture, NOW

class RecommendationTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.pool,self.routes=fixture()
        self.routes["items"][0].update(decision="manual",lane="hold")
        self.ledger=v.empty()
        card=v.enroll(self.ledger,self.pool["items"][0],NOW,"Reason for the test","Check the original source")
        card["revision"]=3
        card["history"]=[{"decision":"full","reason":"Verified original project","result":"The code and original demonstration exist.","sources":[{"url":"https://example.org/original","finding":"Original demonstration"}],"checked_at":NOW,"revision":3,"request":"test-result.json"}]
        for path,obj in ((t.POOL,self.pool),(t.ROUTES,self.routes),(v.PATH,self.ledger),(c.PATH,c.empty())):
            self.write(path,obj)
    def write(self,path,obj):
        p=self.root/path;p.parent.mkdir(parents=True,exist_ok=True)
        p.write_text(json.dumps(obj,ensure_ascii=False),encoding="utf-8")
    def member(self,i,status="unverified",revision=None):
        x=self.pool["items"][i]
        return {"pool_id":x["id"],"sequence":x["sequence"],"verification_revision":revision,
                "evidence_status":status,"confirmed":"Original project" if revision else "No confirmed facts",
                "remaining":"Independent replication still needed","sources":[]}
    def recommendation(self,kind="merge",members=None,group=None,readiness="needs_verification"):
        return {"kind":kind,"title":"Experiments with AI","group":group,
                "members":members or [self.member(0,"confirmed",3),self.member(1)],
                "rationale":"Different experiments answer the same question.",
                "readiness":readiness,"readiness_reason":"Second project needs primary source.",
                "archive_context":[]}
    def submit(self,recs,name="verifier-recommendations-test.json"):
        req={"schema_version":1,"action":q.ACTION,"worker":v.WORKER,"recommendations":recs}
        # Generate a historical receipt using the old pure implementation;
        # production consume must preserve already-issued receipts, not create new ones.
        self.write(t.REQUESTS/name,req)
        path=self.root/t.REQUESTS/name
        try:
            summary=q.prepare(req,self.pool,self.routes,json.loads((self.root/c.PATH).read_text()),self.ledger,
                              root=self.root,protected=set(),source=str(t.REQUESTS/name))
            receipt={"status":"applied",**summary}
        except (ValueError,TypeError,KeyError) as exc:
            receipt={"status":"rejected","error":str(exc)}
        receipt.update(schema_version=1,request=name,request_sha256=hashlib.sha256(path.read_bytes()).hexdigest())
        self.write(t.RECEIPTS/name,receipt)
        self.assertEqual(t.consume(self.root),{})
        return receipt
    def unchanged_files(self):
        return {str(p):(self.root/p).read_bytes() for p in (t.POOL,t.ROUTES,v.PATH,c.PATH)}
    def test_receipt_is_only_change_and_replay(self):
        before=self.unchanged_files()
        rec=self.submit([self.recommendation(),self.recommendation("practical_review",[self.member(0,"confirmed",3)])])
        self.assertEqual(rec["status"],"applied")
        self.assertEqual(rec["recommendation_count"],2)
        self.assertEqual(rec["applied"],[1])
        self.assertEqual(len(rec["recommendations"]),2)
        self.assertEqual(rec["recommendations"][0]["members"][1]["evidence_status"],"unverified")
        self.assertEqual(self.unchanged_files(),before)
        self.assertEqual(t.consume(self.root),{})
        path=self.root/t.REQUESTS/rec["request"]
        self.assertEqual(rec["request_sha256"],hashlib.sha256(path.read_bytes()).hexdigest())
        path.write_text("{}")
        with self.assertRaisesRegex(ValueError,"changed after applying"):t.consume(self.root)
    def test_bad_revision_member_and_ready_status(self):
        for n,mutate in enumerate((
            lambda x:x["members"][0].update(verification_revision=99),
            lambda x:x["members"][1].update(sequence=999),
            lambda x:x.update(readiness="ready_to_propose"),
            lambda x:x.update(group="unknown"),
            lambda x:x["members"].append(copy.deepcopy(x["members"][0])),
            lambda x:x["members"][1].update(evidence_status="confirmed"),
            lambda x:x.update(action="publish"),
        )):
            rec=self.recommendation();mutate(rec);before=self.unchanged_files()
            result=self.submit([rec],f"verifier-recommendations-bad-{n}.json")
            self.assertEqual(result["status"],"rejected",result)
            self.assertEqual(self.unchanged_files(),before)
    def test_no_steal_and_atomic_failure(self):
        self.pool["items"][1].update(status="in_review",review_started_at=NOW)
        self.write(t.POOL,self.pool)
        before=self.unchanged_files()
        r=self.submit([self.recommendation("practical_review",[self.member(0,"confirmed",3)]),self.recommendation()])
        self.assertEqual(r["status"],"rejected")
        self.assertNotIn("recommendations",r)
        self.assertEqual(self.unchanged_files(),before)
    def test_collection_add_existing_and_new(self):
        leader=self.pool["items"][2];self.routes["items"][2].update(decision="defer",lane="hold",group="test_group",group_primary=3)
        collection={"group":"test_group","title":"Existing collection","state":"collecting","primary_sequence":3,
                    "members":[{"pool_id":leader["id"],"sequence":3}],"note":"Existing protected test collection"}
        req={"schema_version":1,"action":"collection_upsert","worker":"hpii-morning-triage","approval":"explicit_chief_editor_chat_command","collection":collection}
        # use actual collection transaction to create valid metadata from clean fixture
        self.routes["items"][2].pop("group");self.routes["items"][2].pop("group_primary")
        self.pool,self.routes,cols,_=c.apply_request(self.pool,self.routes,c.empty(),req,source="test.json")
        self.write(t.POOL,self.pool);self.write(t.ROUTES,self.routes);self.write(c.PATH,cols)
        before=self.unchanged_files()
        r=self.submit([self.recommendation("collection_add",group="test_group"),self.recommendation("collection_new")])
        self.assertEqual(r["status"],"applied",r)
        self.assertEqual(r["recommendations"][0]["group_state"],"collecting")
        self.assertEqual(self.unchanged_files(),before)

    def test_new_recommendation_request_rejected(self):
        name="verifier-recommendations-retired.json"
        self.write(t.REQUESTS/name,{"schema_version":1,"action":q.ACTION,"worker":v.WORKER,
                                  "recommendations":[self.recommendation()]})
        before=self.unchanged_files()
        result=t.consume(self.root)[name]
        self.assertEqual(result["status"],"rejected")
        self.assertEqual(self.unchanged_files(),before)
        self.assertEqual(t.consume(self.root),{})
