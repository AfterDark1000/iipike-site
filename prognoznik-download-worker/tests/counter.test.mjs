import test from "node:test";
import assert from "node:assert/strict";
import { DatabaseSync } from "node:sqlite";
import worker,{DownloadAggregate,localDay} from "../src/index.mjs";

function fixture() {
  const db=new DatabaseSync(":memory:");
  const sql={exec(q,...args){const stmt=db.prepare(q);if(/^SELECT/i.test(q))return {toArray:()=>stmt.all(...args)};stmt.run(...args);return {toArray:()=>[]};}};
  const obj=new DownloadAggregate({storage:{sql}});
  const tasks=[];
  const env={STATS_TOKEN:"test-only",PUBLIC_COUNT:"false",DOWNLOADS:{idFromName:x=>x,get:()=>({fetch:(url,init)=>obj.fetch(new Request(url,init))})}};
  const ctx={waitUntil:p=>tasks.push(p)};
  const req=(path,init={})=>worker.fetch(new Request("https://example.test"+path,{...init,headers:{"User-Agent":"Mozilla/5.0",...init.headers}}),env,ctx);
  const settle=async()=>{await Promise.all(tasks.splice(0));};
  const stats=async()=>{await settle();return (await req("/stats",{headers:{Authorization:"Bearer test-only"}})).json();};
  return {req,env,stats,settle};
}
const chrome="/download/chromium/0.4.12",firefox="/download/firefox/0.4.12";
test("fixed redirects, atomic counting and platform split",async()=>{
  const f=fixture();const r=await f.req(chrome);
  assert.equal(r.status,302);assert.equal(r.headers.get("location"),"https://iipike.ru/tools/prognoznik/prognoznik-hpii-0.4.12-release.zip");
  await Promise.all(Array.from({length:19},()=>f.req(chrome)));
  await f.req(firefox);const s=await f.stats();
  assert.equal(s.total,21);assert.equal(s.rows.find(r=>r.platform==="chromium").requests,20);assert.equal(s.rows.find(r=>r.platform==="firefox").requests,1);
});
test("HEAD, range, bots, prefetch and unknown routes do not count",async()=>{
  const f=fixture();
  for(const init of [{method:"HEAD"},{headers:{Range:"bytes=0-9"}},{headers:{"User-Agent":"Googlebot"}},{headers:{"Sec-Purpose":"prefetch"}},{headers:{"User-Agent":""}}])assert.equal((await f.req(chrome,init)).status,302);
  assert.equal((await f.req("/download/chromium/999")).status,404);
  assert.equal((await f.req(chrome,{method:"POST"})).status,405);
  assert.equal((await f.stats()).total,0);
});
test("statistics protected; public count hidden until explicitly enabled and threshold reached",async()=>{
  const f=fixture();assert.equal((await f.req("/stats")).status,404);
  assert.deepEqual(await (await f.req("/count")).json(),{visible:false});
  f.env.PUBLIC_COUNT="true";
  assert.deepEqual(await (await f.req("/count")).json(),{visible:false});
  await Promise.all(Array.from({length:100},()=>f.req(chrome)));await f.settle();
  assert.deepEqual(await (await f.req("/count")).json(),{visible:true,total:100,metric:"download_requests"});
});
test("counter storage failure does not prevent download; stats unavailable rather than fabricated",async()=>{
  const f=fixture();f.env.DOWNLOADS.get=()=>{throw Error("offline")};
  assert.equal((await f.req(chrome)).status,302);await f.settle();
  assert.equal((await f.req("/stats",{headers:{Authorization:"Bearer test-only"}})).status,503);
});
test("editorial day uses UTC+05",()=>assert.equal(localDay(new Date("2026-12-15T19:00:00Z")),"2026-12-16"));
