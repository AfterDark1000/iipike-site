import test from "node:test";
import assert from "node:assert/strict";
import {webcrypto} from "node:crypto";
import gateway from "../src/index.mjs";
import {readRadar} from "../src/radar-read.mjs";
globalThis.crypto ||= webcrypto;
const env={ADMIN_ORIGIN:"https://iipike.ru",BACKEND_ORIGIN:"https://hpii-auth.example.workers.dev",GITHUB_CLIENT_ID:"fake-client",GITHUB_CLIENT_SECRET:"fake-secret",SESSION_SIGNING_KEY:"testing-only-secret-which-is-much-longer-than-32",GITHUB_REPO_TOKEN:"fake-write-token",RADAR_READ_TOKEN:"fake-radar-read-token",ALLOWED_GITHUB_USER_ID:"284211090"};
const url="https://api.github.com/repos/AfterDark1000/hpii-radar/contents/dashboard/index.html?ref=main";
const records={"2026-12-08":{total:[24,0],page:[["https://iipike.ru/test/",24,0]],country:[],device:[]}};
const data={end:"2026-12-08",scopes:{all_web:records,generativeAi:records}};
const html='<script type="application/json" id="data">'+JSON.stringify(data)+'</script><script>throw Error("never execute")</script>';
const call=(path,opts={})=>gateway.fetch(new Request(env.BACKEND_ORIGIN+path,opts),env);
async function login(){
 const start=await call("/auth/start"),cookie=start.headers.get("set-cookie").split(";")[0],state=new URL(start.headers.get("location")).searchParams.get("state");
 const cb=await call("/auth/callback?code=ok&state="+state,{headers:{Cookie:cookie}});
 const token=(await cb.text()).match(/"token":"([^"]+)"/)?.[1];assert.ok(token);
 return {Origin:env.ADMIN_ORIGIN,Authorization:"Bearer "+token};
}
test("Radar fetches only fixed private path, returns data not executable HTML",async()=>{
 const result=await readRadar(env,async(u,opts)=>{
  assert.equal(u,url);assert.equal(opts.method,"GET");assert.equal(opts.redirect,"manual");assert.equal(opts.headers.accept,"application/vnd.github+json");
  assert.equal(opts.headers.authorization,"Bearer fake-radar-read-token");
  return new Response(html);
 });
 assert.deepEqual(result,{status:200,data});
 assert.equal((await readRadar({},()=>{throw Error("must not fetch")})).status,503);
 assert.equal((await readRadar(env,async()=>new Response("not dashboard"))).status,502);
 assert.equal((await readRadar(env,async()=>new Response(html,{status:403}))).status,502);
});
test("Radar endpoint requires owner session and fixed origin, no arbitrary paths",async()=>{
 const saved=globalThis.fetch;let reads=0;
 globalThis.fetch=async(u,opts)=>{
  if(u==="https://github.com/login/oauth/access_token")return Response.json({access_token:"user-token"});
  if(u==="https://api.github.com/user")return Response.json({id:284211090,login:"AfterDark1000"});
  assert.equal(u,url);assert.equal(opts.method,"GET");reads++;return new Response(html);
 };
 try{
  assert.equal((await call("/api/radar")).status,403);
  assert.equal((await call("/api/radar",{headers:{Origin:env.ADMIN_ORIGIN}})).status,401);
  assert.equal(reads,0);
  const headers=await login();
  assert.equal((await call("/api/radar?path=other",{headers})).status,400);
  assert.notEqual((await call("/api/radar",{method:"POST",headers})).status,200);
  assert.equal(reads,0);
  const result=await call("/api/radar",{headers});
  assert.equal(result.status,200);assert.equal(result.headers.get("cache-control"),"no-store");
  assert.deepEqual(await result.json(),{ok:true,data});assert.equal(reads,1);
 }finally{globalThis.fetch=saved}
});

test("Radar accepts GitHub Contents base64 JSON and reports safe diagnostic codes",async()=>{
 const wrapped={type:"file",path:"dashboard/index.html",encoding:"base64",content:Buffer.from(html).toString("base64")};
 assert.deepEqual(await readRadar(env,async()=>Response.json(wrapped)),{status:200,data});
 for(const code of [401,403,404,429]){
   assert.deepEqual(await readRadar(env,async()=>new Response("private upstream body",{status:code})),{status:502,error:"radar_github_"+code});
 }
 assert.deepEqual(await readRadar(env,async()=>{throw Error("secret must never leak")}),{status:502,error:"radar_github_network"});
 assert.deepEqual(await readRadar(env,async()=>Response.json({...wrapped,path:"another.html"})),{status:502,error:"radar_github_format"});
 assert.deepEqual(await readRadar(env,async()=>new Response("<html>no data</html>")),{status:502,error:"radar_data_invalid"});
});

test("Radar uses Worker-compatible fetch and refuses redirects without forwarding credentials",async()=>{
 let calls=0;
 const original=globalThis.fetch;
 globalThis.fetch=function(u,options){
   calls++;
   assert.equal(u,url);
   if(options.redirect!=="manual")throw new TypeError("Unsupported redirect mode");
   return Promise.resolve(new Response(null,{status:302,headers:{location:"https://example.invalid/other"}}));
 };
 try{
   assert.deepEqual(await readRadar(env),{status:502,error:"radar_github_redirect"});
   assert.equal(calls,1);
 }finally{globalThis.fetch=original}
});
