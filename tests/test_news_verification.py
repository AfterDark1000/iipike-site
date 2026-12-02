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
    def result(self,c,decision="full",**kw):
        return {**self.identity(), "revision":c["revision"],"claim":c["reservation"]["claim"],
                "decision":decision,"reason":"Подтверждено исходным сообщением","result":"Проверены дата и цифры",
                "sources":self.evidence(),**kw}
    def test_full_cycle_and_replay(self):
        self.assertEqual(self.submit(request([self.assignment()]))["applied"],[1])
        pool=self.read(t.POOL);routes=r.validate_document(self.read(t.ROUTES),pool)
        self.assertFalse(r.long_allowed(pool["items"][0],routes))
        self.assertFalse(r.short_allowed(pool["items"][0],routes))
        c=self.claim()["items"][0];self.assertEqual(c["sequence"],1)
        self.assertTrue(self.claim()["work_in_progress"])
        self.assertEqual(self.submit(request([row(self.items[0],"hot")]))["status"],"rejected")
        bad=self.result(c);bad["claim"]="foreign"
        self.assertEqual(self.submit(self.req("result",items=[bad]))["status"],"partial_conflict")
        self.assertEqual(self.submit(self.req("result",items=[self.result(c,"manual")]))["status"],"applied")
        self.assertEqual(self.claim()["items"],[])
        exact=self.submit(self.req("claim",count=1,mode="exact",items=[self.identity()]))["items"][0]
        self.assertEqual(len(exact["history"]),1)
        self.assertEqual(self.submit(self.req("result",items=[self.result(exact)]))["status"],"applied")
        c=self.card()
        bad={**self.identity(),"revision":c["revision"]-1}
        self.assertEqual(self.submit(self.req("approve",approval=v.CHIEF,items=[bad]))["status"],"partial_conflict")
        self.assertEqual(self.submit(self.req("approve",approval=v.CHIEF,items=[{**self.identity(),"revision":c["revision"]}]))["status"],"applied")
        self.assertTrue(r.long_allowed(self.read(t.POOL)["items"][0],r.validate_document(self.read(t.ROUTES),self.read(t.POOL))))
        self.assertEqual(len(self.card()["history"]),2);self.assertEqual(len(self.card()["resolutions"]),1)
    def test_merge_and_owner_reject_and_bad_assignment(self):
        self.assertEqual(self.submit(request([row(self.items[0],"manual")]))["status"],"rejected")
        self.submit(request([self.assignment(),self.assignment(2)]))
        c=self.card();q={**self.identity(),"revision":c["revision"],"decision":"merge",
              "reason":"Совместный подтверждённый сюжет","sources":self.evidence(),"target":self.identity(1)}
        rec=self.submit(self.req("approve",approval=v.CHIEF,items=[q]))
        self.assertEqual(rec["applied"],[1])
        routes=self.read(t.ROUTES)["items"]
        self.assertEqual(routes[0]["decision"],"linked_secondary");self.assertEqual(routes[1]["decision"],"linked_primary")
        c=self.card(2);q={**self.identity(2),"revision":c["revision"],"decision":"reject","reason":"Подтверждённый смысловой дубль","sources":self.evidence()}
        self.assertEqual(self.submit(self.req("approve",approval=v.CHIEF,items=[q]))["applied"],[3])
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
        results=[]
        for c in claim["items"]:
            item={**self.result(c),"pool_id":c["pool_id"],"sequence":c["sequence"]}
            results.append(item)
        self.assertEqual(set(self.submit(self.req("result",items=results))["applied"]),{1,2})
        cards=[self.card(i) for i in (0,1)]
        approval=self.req("approve",approval=v.CHIEF,items=[{**self.identity(i),"revision":c["revision"]} for i,c in enumerate(cards)])
        self.assertEqual(self.submit(approval)["applied"],[1,2])
        self.assertEqual(self.submit(approval)["status"],"partial_conflict")
        self.assertTrue(all(len(self.card(i)["history"])==1 for i in (0,1)))
