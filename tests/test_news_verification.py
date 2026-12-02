import copy
import json
import tempfile
import unittest
from pathlib import Path
from scripts import triage_apply_requests as t, news_verification as v, site_news_pool as p, editorial_routing as r
from test_triage_apply_requests import fixture, request, row, NOW

class VerificationTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name);self.pool,self.routes=fixture()
        self.items=self.pool["items"]
        for path,data in ((t.POOL,self.pool),(t.ROUTES,self.routes),(v.PATH,v.empty())):
            self.write(path,data)
        self.n=0
    def write(self,path,data):
        path=self.root/path;path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text(json.dumps(data),encoding="utf-8")
    def read(self,path):return json.loads((self.root/path).read_text())
    def submit(self,doc):
        self.n+=1;name=f"test-{self.n:03d}.json"
        self.write(t.REQUESTS/name,doc)
        result=t.consume(self.root)[name]
        self.assertEqual(t.consume(self.root),{})
        return result
    def req(self,action,**kw):
        return {"schema_version":1,"action":"verification_"+action,"worker":v.WORKER,**kw}
    def identity(self,i=0):
        x=self.items[i];return {"pool_id":x["id"],"sequence":x["sequence"]}
    def assignment(self,i=0):
        return {**row(self.items[i],"manual"),"verification_reason":"Первичный источник отсутствует",
                "verification_task":"Найти первоисточник, проверить дату и цифры"}
    def card(self,i=0):return self.read(v.PATH)["cards"][self.items[i]["id"]]
    def claim(self):
        return self.submit(self.req("claim",count=10,mode="next"))
    def evidence(self):
        return [{"url":"https://example.org/original","finding":"Оригинальное заявление содержит подтверждение."}]
    def result(self,c,conclusion="confirmed",**kw):
        return {"pool_id":c["pool_id"],"sequence":c["sequence"],"revision":c["revision"],"claim":c["reservation"]["claim"],
                "conclusion":conclusion,"facts":"Проверены дата и цифры","corrections":"Нет",
                "limitations":"Независимого воспроизведения нет","questions":"Нет","duplicate":None,
                "sources":self.evidence(),**kw}
    def resolution(self,c,decision="full",**kw):
        return {"pool_id":c["pool_id"],"sequence":c["sequence"],"revision":c["revision"],
                "decision":decision,"reason":"Редакционное решение после проверки фактов",
                "sources":self.evidence(),**kw}
    def approve(self,*rows,worker=v.SORTER):
        return self.submit({"schema_version":1,"action":"verification_approve","worker":worker,
                            "approval":v.CHIEF,"items":list(rows)})
    def assert_held(self,i=0):
        pool=self.read(t.POOL);routes=r.validate_document(self.read(t.ROUTES),pool)
        self.assertFalse(r.long_allowed(pool["items"][i],routes))
        self.assertFalse(r.short_allowed(pool["items"][i],routes))

    def test_full_cycle_and_replay(self):
        self.assertEqual(self.submit(request([self.assignment()]))["applied"],[1])
        self.assert_held()
        c=self.claim()["items"][0];self.assertEqual(c["sequence"],1)
        self.assertTrue(self.claim()["work_in_progress"])
        self.assertEqual(self.submit(request([row(self.items[0],"hot")]))["status"],"rejected")
        bad=self.result(c,claim="foreign")
        self.assertEqual(self.submit(self.req("result",items=[bad]))["status"],"partial_conflict")
        before=(self.read(t.POOL),self.read(t.ROUTES))
        self.assertEqual(self.submit(self.req("result",items=[self.result(c,"unconfirmed")]))["status"],"applied")
        self.assertEqual((self.read(t.POOL),self.read(t.ROUTES)),before)
        self.assertIsNone(self.card()["reservation"]);self.assertTrue(v.pending(self.card()))
        self.assert_held()
        self.assertEqual(self.claim()["items"],[])
        self.assertEqual(self.submit(self.req("claim",count=1,mode="exact",items=[self.identity()]))["items"],[])
        self.assertEqual(self.submit(self.req("claim",count=10,mode="retry"))["items"],[])
        self.assertEqual(self.approve(self.resolution(self.card()),worker=v.WORKER)["status"],"rejected")
        self.assertEqual(self.submit(request([self.assignment()]))["status"],"rejected")
        self.assertEqual(self.approve(self.resolution(self.card(),"manual"))["applied"],[1])
        self.assert_held()
        self.assertEqual(self.claim()["items"],[])
        exact=self.submit(self.req("claim",count=1,mode="exact",items=[self.identity()]))["items"][0]
        self.assertEqual(len(exact["history"]),1)
        self.assertEqual(self.submit(self.req("result",items=[self.result(exact)]))["status"],"applied")
        c=self.card()
        self.assertEqual(self.approve(self.resolution(c,revision=c["revision"]-1))["status"],"partial_conflict")
        self.assertEqual(self.approve(self.resolution(c))["status"],"applied")
        self.assertTrue(r.long_allowed(self.read(t.POOL)["items"][0],r.validate_document(self.read(t.ROUTES),self.read(t.POOL))))
        self.assertEqual(len(self.card()["history"]),2);self.assertEqual(len(self.card()["resolutions"]),2)
        self.assertEqual(self.approve(self.resolution(c))["status"],"partial_conflict")

    def test_merge_reject_and_bad_assignment(self):
        self.assertEqual(self.submit(request([row(self.items[0],"manual")]))["status"],"rejected")
        self.submit(request([self.assignment(),self.assignment(2)]))
        self.assertEqual(self.approve(self.resolution(self.card(),"merge",target=self.identity(1)))["status"],"partial_conflict")
        cards=self.claim()["items"]
        self.assertEqual(self.submit(self.req("result",items=[self.result(c) for c in cards]))["status"],"applied")
        c=self.card();q=self.resolution(c,"merge",target=self.identity(1))
        self.assertEqual(self.approve(q)["applied"],[1])
        routes=self.read(t.ROUTES)["items"]
        self.assertEqual(routes[0]["decision"],"linked_secondary");self.assertEqual(routes[1]["decision"],"linked_primary")
        c=self.card(2);q=self.resolution(c,"reject")
        self.assertEqual(self.approve(q)["applied"],[3])
        self.assertEqual(self.read(t.POOL)["items"][2]["status"],"rejected")

    def test_bootstrap_preserves_routes_pool_and_unknown(self):
        self.write(v.PATH,v.empty())
        self.routes["items"][0].update(decision="manual",lane="hold")
        self.write(t.ROUTES,self.routes)
        self.assertEqual(self.submit({"schema_version":1,"action":"verification_bootstrap","worker":"hpii-morning-triage","approval":v.CHIEF})["applied"],[1])
        self.assertEqual(self.card()["reason"],v.UNKNOWN);self.assertIsNone(self.card()["sent_at"])
        self.assertEqual(self.read(t.POOL),self.pool);self.assertEqual(self.read(t.ROUTES),self.routes)

    def test_owner_send_and_guard_reserve_and_batch(self):
        req={"schema_version":1,"action":"verification_send","worker":v.OWNER,"approval":v.ADMIN,
             "items":[{**self.identity(i),"reason":"Нужно подтвердить исходные сведения","task":"Найти источник и проверить утверждение"} for i in (0,1)]}
        self.assertEqual(self.submit(req)["applied"],[1,2])
        claim=self.claim()
        self.assertEqual(set(claim["applied"]),{1,2})
        old=self.read(t.POOL);routes=self.read(t.ROUTES)
        self.assertEqual(self.submit(req)["status"],"partial_conflict")
        self.assertEqual(self.read(t.POOL),old);self.assertEqual(self.read(t.ROUTES),routes)
        self.assertEqual(set(self.submit(self.req("result",items=[self.result(c) for c in claim["items"]]))["applied"]),{1,2})
        self.assertEqual(self.submit(req)["status"],"partial_conflict")
        self.assertEqual(self.approve(self.resolution(self.card()),worker=v.OWNER)["status"],"rejected")
        self.assertEqual(self.submit({"schema_version":1,"action":"verification_approve","worker":v.OWNER,"approval":v.ADMIN,
                                     "items":[self.resolution(self.card())]})["status"],"rejected")
        cards=[self.card(i) for i in (0,1)]
        self.assertEqual(self.approve(*(self.resolution(c) for c in cards))["applied"],[1,2])
        self.assertTrue(all(len(self.card(i)["history"])==1 for i in (0,1)))

    def test_factual_fields_duplicate_and_legacy_write_blocked(self):
        self.submit(request([self.assignment()]))
        c=self.claim()["items"][0]
        for bad in (self.result(c,decision="full"),self.result(c,conclusion="unknown"),
                    self.result(c,duplicate=self.identity()),self.result(c,duplicate={**self.identity(1),"sequence":999}),
                    self.result(c,corrections=""),self.result(c,sources=[])):
            self.assertEqual(self.submit(self.req("result",items=[bad]))["status"],"rejected")
            self.assertEqual(self.card(),c)
        old={**self.identity(),"revision":c["revision"],"claim":c["reservation"]["claim"],
             "decision":"full","reason":"Historical proposal","result":"Historical factual result","sources":self.evidence()}
        self.assertEqual(self.submit(self.req("result",items=[old]))["status"],"rejected")
        result=self.result(c,"correction_required",duplicate=self.identity(1))
        self.assertEqual(self.submit(self.req("result",items=[result]))["applied"],[1])
        h=self.card()["history"][-1]
        self.assertEqual(h["duplicate"],self.identity(1))
        self.assertNotIn("decision",h)
        self.assertEqual(h["conclusion"],"correction_required")

    def test_legacy_manual_history_is_preserved_and_waits_for_sorter(self):
        self.submit(request([self.assignment()]))
        ledger=self.read(v.PATH);c=ledger["cards"][self.items[0]["id"]]
        c["revision"]=3
        legacy={"decision":"manual","reason":"Historical proposal","result":"Historical factual result",
                "sources":self.evidence(),"checked_at":NOW,"revision":3,"request":"old.json"}
        c["history"].append(legacy);self.write(v.PATH,ledger)
        before=self.read(v.PATH)
        self.assertEqual(self.claim()["items"],[])
        self.assertEqual(self.submit(self.req("claim",count=1,mode="exact",items=[self.identity()]))["items"],[])
        self.assertEqual(self.read(v.PATH),before)
        self.assertEqual(self.approve(self.resolution(self.card(),"defer"))["applied"],[1])
        self.assertEqual(self.card()["history"],[legacy])
        self.assert_held()

    def test_all_conclusions_are_valid(self):
        for conclusion in v.CONCLUSIONS:
            v.fact_result({"conclusion":conclusion,"facts":"Нет","corrections":"Нет",
                           "limitations":"Нет","questions":"Нет","duplicate":None,"sources":self.evidence()})
