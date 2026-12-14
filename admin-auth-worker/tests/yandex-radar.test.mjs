import test from "node:test";
import assert from "node:assert/strict";
import {webcrypto} from "node:crypto";
import gateway from "../src/index.mjs";
import {readYandex,validateYandex} from "../src/yandex-read.mjs";
globalThis.crypto ||= webcrypto;
const env={ADMIN_ORIGIN:"https://iipike.ru",BACKEND_ORIGIN:"https://hpii-auth.example.workers.dev",GITHUB_CLIENT_ID:"fake-client",GITHUB_CLIENT_SECRET:"fake-secret",SESSION_SIGNING_KEY:"testing-only-secret-which-is-much-longer-than-32",GITHUB_REPO_TOKEN:"fake-write-token",RADAR_READ_TOKEN:"fake-radar-token",YANDEX_ANALYTICS_READ_TOKEN:"fake-yandex-read-token",ALLOWED_GITHUB_USER_ID:"284211090"};
const url="https://api.github.com/repos/AfterDark1000/iipike-analytics/contents/reports/latest.json?ref=main";
const totals={sampled:false,totals:[47,13,131]},rows={sampled:false,truncated:false,rows:[{value:"/",metrics:[10]}]};
const data={schema_version:1,site:"iipike.ru",timezone:"Asia/Yekaterinburg",generated_at_utc:"2026-12-11T09:36:09Z",through_complete_day:"2026-12-10",last_7_days_from:"2026-12-04",last_30_days_from:"2026-11-11",metrika:{status:"ok",owner_filter:"unknown",last_7_days:totals,last_30_days:totals,visits_by_day:{sampled:false,truncated:false,rows:[{value:"2026-12-10",metrics:[9,4,32]}]},traffic_sources:rows,top_entry_pages:rows,top_viewed_pages:rows},webmaster:{status:"error",reason:"Webmaster: HTTP 404 (HOST_NOT_LOADED)"}};
const envelope=x=>({type:"file",path:"reports/latest.json",encoding:"base64",content:Buffer.from(JSON.stringify(x)).toString("base64")});
test("Yandex reads only fixed private snapshot with dedicated read credential",async()=>{
 const x={...data,token:"not returned",metrika:{...data.metrika,counter_id:"private-counter"}};
 assert.deepEqual(await readYandex(env,async(u,o)=>{assert.equal(u,url);assert.equal(o.method,"GET");assert.equal(o.redirect,"manual");assert.equal(o.headers.authorization,"Bearer fake-yandex-read-token");return Response.json(envelope(x))}),{status:200,data});
 assert.deepEqual(await readYandex({RADAR_READ_TOKEN:"not used"},()=>{throw Error("must not fetch")}),{status:503,error:"yandex_not_configured"});
});
test("Yandex errors and redirects fail closed",async()=>{
 for(const code of [401,403,404,429])assert.deepEqual(await readYandex(env,async()=>new Response("private body",{status:code})),{status:502,error:"yandex_github_"+code});
 assert.deepEqual(await readYandex(env,async()=>new Response(null,{status:302,headers:{location:"https://invalid.example"}})),{status:502,error:"yandex_github_redirect"});
 assert.deepEqual(await readYandex(env,async()=>Response.json({...envelope(data),path:"elsewhere.json"})),{status:502,error:"yandex_data_invalid"});
 assert.throws(()=>validateYandex({...data,site:"other.example"}));
 assert.throws(()=>validateYandex({...data,last_7_days_from:"2026-12-01"}));
 assert.equal(validateYandex({...data,webmaster:{status:"error",reason:"secret detail"}}).webmaster.reason,"Ошибка источника");
});
test("Yandex accepts future valid Webmaster history but preserves unavailable status",()=>{
 const h=[{date:"2026-12-09T00:00:00+05:00",value:4}];
 const v=validateYandex({...data,webmaster:{status:"ok",search_query_history:{TOTAL_SHOWS:h,TOTAL_CLICKS:[],AVG_SHOW_POSITION:[]},pages_in_search_history:h}});
 assert.deepEqual(v.webmaster.search_query_history.TOTAL_SHOWS,[{date:"2026-12-09",value:4}]);
 assert.deepEqual(v.webmaster.search_query_history.TOTAL_CLICKS,[]);
 assert.equal(validateYandex(data).webmaster.status,"error");
});
test("Yandex gateway needs owner authorization, GET only and no parameters",async()=>{
 const saved=globalThis.fetch;let reads=0;
 const call=(path,opts={})=>gateway.fetch(new Request(env.BACKEND_ORIGIN+path,opts),env);
 globalThis.fetch=async(u,o)=>{
  if(u==="https://github.com/login/oauth/access_token")return Response.json({access_token:"user-token"});
  if(u==="https://api.github.com/user")return Response.json({id:284211090,login:"AfterDark1000"});
  assert.equal(u,url);assert.equal(o.method,"GET");reads++;return Response.json(envelope(data));
 };
 try{
  assert.equal((await call("/api/radar/yandex")).status,403);
  assert.equal((await call("/api/radar/yandex",{headers:{Origin:env.ADMIN_ORIGIN}})).status,401);
  const start=await call("/auth/start"),cookie=start.headers.get("set-cookie").split(";")[0],state=new URL(start.headers.get("location")).searchParams.get("state");
  const cb=await call("/auth/callback?code=ok&state="+state,{headers:{Cookie:cookie}});
  const token=(await cb.text()).match(/"token":"([^"]+)"/)?.[1];assert.ok(token);
  const headers={Origin:env.ADMIN_ORIGIN,Authorization:"Bearer "+token};
  assert.equal((await call("/api/radar/yandex?path=other",{headers})).status,400);
  assert.notEqual((await call("/api/radar/yandex",{headers,method:"POST"})).status,200);
  assert.equal(reads,0);
  const result=await call("/api/radar/yandex",{headers});assert.equal(result.status,200);assert.equal(result.headers.get("cache-control"),"no-store");assert.deepEqual(await result.json(),{ok:true,data});assert.equal(reads,1);
 }finally{globalThis.fetch=saved}
});

test("Yandex archive and optional reports stay independent of core data",()=>{
 const archive={method:"latest_observed_daily_row",start:"2026-11-01",end:"2026-12-10",rows:[{value:"2026-12-08",metrics:[2,1,3],sampled:false}]};
 const enriched={...data,metrika:{...data.metrika,owner_filter:"active",daily_archive:archive,search_engines:{status:"ok",...rows}}};
 const v=validateYandex(enriched);
 assert.deepEqual(v.metrika.daily_archive,archive);
 assert.equal(v.metrika.owner_filter,"active");
 assert.equal(v.metrika.search_engines.status,"ok");
 const broken=validateYandex({...enriched,metrika:{...enriched.metrika,daily_archive:{...archive,rows:[...archive.rows,...archive.rows]},search_engines:{status:"ok",rows:"invalid"}}});
 assert.equal(broken.metrika.status,"ok");assert.equal(broken.metrika.daily_archive,undefined);assert.equal(broken.metrika.search_engines.status,"error");
});
