import test from "node:test";
import assert from "node:assert/strict";
import {articlePath,makeCatalog,pageInfo,axisTicks,editorial} from "../../admin/radar/editorial.mjs";
const catalog=makeCatalog([{url:"articles/example/",title:"Example",rubric:"news",companies:["openai","openai","google"],products:["chatgpt"]}],
 {companies:[{key:"openai",name:"OpenAI"}],products:[]},
 {items:[{slug:"published",headline:"Published",topic:"Наука"},{slug:"draft",headline:"Draft"}]},
 {items:[{slug:"published"}]});
const web="https://iipike.ru/articles/example/",http="http://iipike.ru/articles/example/",brief="https://iipike.ru/briefs/published/";
test("Radar metadata matches exact published path, keeps protocol variants distinct as raw URLs",()=>{
 assert.equal(articlePath(web),"/articles/example/");
 assert.equal(pageInfo(catalog,http).title,"Example");
 assert.equal(pageInfo(catalog,brief).title,"Published");
 assert.equal(pageInfo(catalog,"https://iipike.ru/briefs/draft/"),null);
 for(const url of ["https://foreign.example/articles/example/","https://iipike.ru/articles/example/?q=1","https://iipike.ru/articles/","https://iipike.ru@foreign.example/articles/example/"])assert.equal(articlePath(url),null);
 const conflict=makeCatalog([{url:"articles/example/",title:"First"},{url:"articles/example/",title:"Second"}],{},null,null);
 assert.equal(pageInfo(conflict,web),null);
});
test("Radar group totals use catalog labels and do not duplicate one tag within one row",()=>{
 const data={scopes:{all_web:{"2026-12-08":{total:[100,3],page:[[web,60,2],[http,10,1],[brief,10,0],["https://iipike.ru/",20,0]]}},generativeAi:{}}};
 const v=editorial(data,"all_web",["2026-12-08"],catalog);
 assert.equal(v.matchedImpressions,80);assert.equal(v.unmatchedImpressions,20);
 assert.equal(v.groups.companies.find(r=>r.key==="openai").impressions,70);
 assert.equal(v.groups.companies.find(r=>r.key==="openai").urls,2);
 assert.equal(v.groups.format.find(r=>r.key==="Короткая новость").impressions,10);
 assert.equal(v.signals[0].kind,"concentration");
});
test("Radar first AI observation uses entire available history, positive impressions only",()=>{
 const data={scopes:{all_web:{},generativeAi:{"2026-12-01":{page:[[web,0,0]]},"2026-12-02":{page:[[http,1,0]]},"2026-12-03":{page:[[web,10,0],[brief,1,0]]}}}};
 const v=editorial(data,"generativeAi",["2026-12-03"],catalog);
 assert.deepEqual(v.firstAI.map(r=>r.url),[brief]);
});
test("Radar spike requires seven returned baseline days and threshold",()=>{
 const days=Array.from({length:8},(_,i)=>"2026-12-0"+(i+1)),records=Object.fromEntries(days.map((d,i)=>[d,{total:[i===7?100:2,0],page:[]}]));
 const data={scopes:{all_web:records,generativeAi:{}}};
 assert.equal(editorial(data,"all_web",days,catalog).signals[0].kind,"spike");
 records[days[0]].total=null;
 assert.equal(editorial(data,"all_web",days,catalog).signals.length,0);
});
test("Radar chart ticks are unique integers including upper bound",()=>{
 assert.deepEqual(axisTicks(3),[0,1,2,3]);
 for(const n of [1,2,3,4,5,687]){const t=axisTicks(n);assert.ok(t.at(-1)>=n);assert.equal(new Set(t).size,t.length);assert.ok(t.every(Number.isInteger))}
});
