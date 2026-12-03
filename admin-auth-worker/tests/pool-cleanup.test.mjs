import test from "node:test";
import assert from "node:assert/strict";
import {createHmac,webcrypto} from "node:crypto";
import gateway from "../src/index.mjs";
globalThis.crypto ||= webcrypto;
const env={ADMIN_ORIGIN:"https://iipike.ru",BACKEND_ORIGIN:"https://worker.example",GITHUB_CLIENT_ID:"fixture",GITHUB_CLIENT_SECRET:"fixture",SESSION_SIGNING_KEY:"fixture-secret-longer-than-thirty-two-characters",GITHUB_REPO_TOKEN:"fixture",ALLOWED_GITHUB_USER_ID:"284211090"};
const id="a".repeat(32),items=[{pool_id:"n-"+"b".repeat(16),sequence:123}];
function auth(){const raw=Buffer.from(JSON.stringify({kind:"session",user_id:284211090,login:"AfterDark1000",exp:Math.floor(Date.now()/1000)+600})).toString("base64url");return {Origin:env.ADMIN_ORIGIN,Authorization:"Bearer "+raw+"."+createHmac("sha256",env.SESSION_SIGNING_KEY).update(raw).digest("base64url"),"content-type":"application/json"}}
const call=(path,opts={})=>gateway.fetch(new Request(env.BACKEND_ORIGIN+path,{headers:auth(),...opts}),env);
const post=(body={request_id:id,items},headers=auth())=>call("/api/pool-close",{method:"POST",headers,body:JSON.stringify(body)});
test("owner cleanup queues immutable exact IDs, rejects malformed or foreign requests, confirms only receipt",async t=>{
 let request=null,receipt=null,writes=0;
 const filename="owner-close-"+id+".json",box=obj=>Response.json({type:"file",sha:"b".repeat(40),content:Buffer.from(JSON.stringify(obj)).toString("base64")});
 t.mock.method(globalThis,"fetch",async(input,opts={})=>{
  const p=new URL(input);assert.equal(p.origin,"https://api.github.com");
  if(p.pathname.endsWith("/contents/data/editorial_triage/requests/"+filename)){
   if(opts.method==="PUT"){writes++;const body=JSON.parse(opts.body);assert.equal(body.branch,"main");assert.equal(body.sha,undefined);request=JSON.parse(Buffer.from(body.content,"base64"));return Response.json({commit:{sha:"a".repeat(40)}},{status:201})}
   return request?box(request):Response.json({}, {status:404});
  }
  if(p.pathname.endsWith("/contents/data/editorial_triage/receipts/"+filename))return receipt?box(receipt):Response.json({}, {status:404});
  throw Error("Unexpected GitHub path "+p.pathname);
 });
 assert.equal((await post(undefined,{Origin:env.ADMIN_ORIGIN,"content-type":"application/json"})).status,401);
 assert.equal((await post(undefined,{...auth(),Origin:"https://wrong.example"})).status,403);
 assert.equal((await post({request_id:"../bad",items})).status,400);
 assert.equal((await post({request_id:id,items:[items[0],items[0]]})).status,400);
 assert.equal((await post({request_id:id,items,action:"publish"})).status,400);
 assert.equal(writes,0);
 const res=await post();assert.equal(res.status,202,await res.clone().text());assert.equal((await res.json()).status,"queued");
 assert.deepEqual(request,{schema_version:1,action:"owner_close_stale",worker:"hpii-admin-owner",approval:"explicit_owner_admin_confirmation",items});
 assert.equal((await post()).status,202);assert.equal(writes,1);
 assert.equal((await post({request_id:id,items:[{...items[0],sequence:124}]})).status,409);
 assert.equal((await (await call("/api/pool-close?request_id="+id)).json()).status,"pending");
 receipt={request:filename,status:"applied",applied:[123],unchanged:[],skipped:[]};
 assert.deepEqual(await (await call("/api/pool-close?request_id="+id)).json(),{ok:true,status:"complete",receipt});
});

test("owner route transfer supports only standalone categories and independent receipts",async t=>{
 const filename="owner-move-"+id+".json";let saved=null;
 const box=obj=>Response.json({type:"file",sha:"b".repeat(40),content:Buffer.from(JSON.stringify(obj)).toString("base64")});
 t.mock.method(globalThis,"fetch",async(input,opts={})=>{
  const p=new URL(input);
  if(p.pathname.endsWith("/contents/data/editorial_triage/requests/"+filename)){
   if(opts.method==="PUT"){saved=JSON.parse(Buffer.from(JSON.parse(opts.body).content,"base64"));return Response.json({commit:{sha:"a".repeat(40)}},{status:201})}
   return saved?box(saved):Response.json({}, {status:404});
  }
  if(p.pathname.endsWith("/contents/data/editorial_triage/receipts/"+filename))return box({request:filename,status:"applied",applied:[123],unchanged:[],skipped:[]});
  throw Error("Unexpected path "+p.pathname);
 });
 const move=decision=>call("/api/pool-move",{method:"POST",body:JSON.stringify({request_id:id,items,decision})});
 assert.equal((await move("linked_primary")).status,400);
 assert.equal((await move("bomb")).status,202);
 assert.equal(saved.action,"owner_move_route");assert.equal(saved.decision,"bomb");
 assert.deepEqual(saved.items,items);
 assert.equal((await move("bomb")).status,202);
 assert.equal((await move("short")).status,409);
 assert.equal((await (await call("/api/pool-move?request_id="+id)).json()).status,"complete");
});

test("verification owner endpoint permits assignment only and preserves idempotent receipts",async t=>{
 const filename="owner-verification-"+id+".json";let saved=null,writes=0;
 const box=obj=>Response.json({type:"file",sha:"b".repeat(40),content:Buffer.from(JSON.stringify(obj)).toString("base64")});
 t.mock.method(globalThis,"fetch",async(input,opts={})=>{
  const p=new URL(input);
  if(p.pathname.endsWith("/contents/data/editorial_triage/requests/"+filename)){
   if(opts.method==="PUT"){writes++;saved=JSON.parse(Buffer.from(JSON.parse(opts.body).content,"base64"));return Response.json({commit:{sha:"a".repeat(40)}},{status:201})}
   return saved?box(saved):Response.json({}, {status:404});
  }
  if(p.pathname.endsWith("/contents/data/editorial_triage/receipts/"+filename))return box({request:filename,status:"applied",applied:[123],unchanged:[],skipped:[]});
  throw Error("Unexpected GitHub path "+p.pathname);
 });
 const assignment={...items[0],reason:"Нужно проверить первоисточник",task:"Найти релиз и подтвердить цифры"};
 const body={request_id:id,action:"verification_send",items:[assignment]};
 const send=(b=body,headers=auth())=>call("/api/pool-verify",{method:"POST",headers,body:JSON.stringify(b)});
 assert.equal((await send(body,{Origin:env.ADMIN_ORIGIN,"content-type":"application/json"})).status,401);
 assert.equal((await send({...body,items})).status,400);
 assert.equal((await send({...body,action:"verification_approve",items:[{...items[0],revision:3}]})).status,400);
 assert.equal((await send({...body,action:"verification_approve",items:[{...items[0],revision:3,decision:"full",reason:"Попытка обхода сортировщика",sources:[{url:"https://example.org/a",finding:"Проверено"}]}]})).status,400);
 assert.equal(writes,0);
 assert.equal((await send()).status,202);assert.equal(saved.approval,"explicit_owner_admin_confirmation");
 assert.deepEqual(saved.items,[assignment]);assert.equal((await send()).status,202);assert.equal(writes,1);
 assert.equal((await send({...body,items:[{...assignment,task:"Другое конкретное задание"}]})).status,409);
 assert.equal((await (await call("/api/pool-verify?request_id="+id)).json()).status,"complete");
});
