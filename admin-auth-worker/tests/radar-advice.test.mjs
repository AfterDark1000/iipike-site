import test from "node:test";
import assert from "node:assert/strict";
import {makeCatalog} from "../../admin/radar/editorial.mjs";
import {recommendations,leaderFree,rubricLabel,publicationLink} from "../../admin/radar/advice.mjs";
import {extractPayload,reportFromInputs} from "../../admin/radar/build-report.mjs";
const news=["leader","one","two"].map(id=>({url:"articles/"+id+"/",title:id,rubric:"news",companies:id==="leader"?[]:["example"],products:[]}));
const registry={companies:[{key:"example",name:"Example"}],products:[]},empty={items:[]};
const catalog=makeCatalog(news,registry,empty,empty);
const url=id=>"https://iipike.ru/articles/"+id+"/";
const day="2026-12-08",data={end:day,scopes:{all_web:{[day]:{total:[1030,3],page:[[url("leader"),990,0],[url("one"),20,2],[url("two"),20,1]]}},generativeAi:{[day]:{total:[8,0],page:[[url("one"),4,0],[url("two"),4,0]]}}}};
test("Radar advice excludes concentrated leader and requires distinct published evidence",()=>{
 const r=recommendations(data,[day],catalog);
 assert.equal(r.mode,"advice_only");
 const g=r.themes.find(t=>t.scope==="all_web"&&t.kind==="companies");
 assert.equal(g.impressions,40);assert.equal(g.evidence.length,2);assert.equal(g.excluded_leader,url("leader"));
 assert.ok(r.themes.some(t=>t.scope==="generativeAi"));
 assert.ok(r.tag_review.some(t=>t.path==="/articles/leader/"&&t.missing.includes("companies")));
 assert.equal(r.first_ai.length,2);
 const one={...data,scopes:{...data.scopes,generativeAi:{[day]:{total:[50,0],page:[[url("one"),50,0]]}}}};
 assert.ok(!recommendations(one,[day],catalog).themes.some(t=>t.scope==="generativeAi"));
});
test("Radar leader-free series excludes both protocols and preserves missing day",()=>{
 const d=structuredClone(data);d.scopes.all_web[day].page.push(["http://iipike.ru/articles/leader/",10,0]);
 assert.deepEqual(leaderFree(d,"all_web",["2026-12-07",day],catalog).rows,[{day:"2026-12-07",all:null,without:null},{day,all:1040,without:40}]);
});
test("Radar publication links are catalog-bound and rubric labels are explicit",()=>{
 assert.equal(publicationLink("http://iipike.ru/articles/one/",catalog),url("one"));
 assert.equal(publicationLink("https://example.org/articles/one/",catalog),null);
 assert.equal(rubricLabel("skynet"),"Скайнет просыпается");assert.equal(rubricLabel("Наука"),"Наука");
});
test("Radar report is deterministic JSON for 28 days with coverage and no executable HTML",()=>{
 const html='<script type="application/json" id="data">'+JSON.stringify(data)+'</script>';
 assert.deepEqual(extractPayload(html),data);assert.throws(()=>extractPayload(html+html));
 const report=reportFromInputs(data,news,registry,empty,empty);
 assert.equal(report.period.start,"2026-11-11");assert.equal(report.coverage.all_web.days_with_total,1);
 assert.deepEqual(JSON.parse(JSON.stringify(report)),report);
 assert.throws(()=>reportFromInputs(data,[],registry,empty,empty));
});
