import test from "node:test";
import assert from "node:assert/strict";
import {createHmac,webcrypto} from "node:crypto";
import gateway from "../src/index.mjs";
globalThis.crypto ||= webcrypto;
const env={ADMIN_ORIGIN:"https://iipike.ru",BACKEND_ORIGIN:"https://worker.example",GITHUB_CLIENT_ID:"fixture",GITHUB_CLIENT_SECRET:"fixture",SESSION_SIGNING_KEY:"fixture-secret-longer-than-thirty-two-characters",GITHUB_REPO_TOKEN:"fixture",ALLOWED_GITHUB_USER_ID:"284211090"};
const id="test-story",url="https://dzen.ru/a/awnisoO-MDNV08VP";
function auth(){const raw=Buffer.from(JSON.stringify({kind:"session",user_id:284211090,login:"AfterDark1000",exp:Math.floor(Date.now()/1000)+600})).toString("base64url");return {Origin:env.ADMIN_ORIGIN,Authorization:"Bearer "+raw+"."+createHmac("sha256",env.SESSION_SIGNING_KEY).update(raw).digest("base64url"),"content-type":"application/json"}}
const post=(body={article_id:id,dzen_url:url},headers=auth())=>gateway.fetch(new Request(env.BACKEND_ORIGIN+"/api/dzen-link",{method:"POST",headers,body:JSON.stringify(body)}),env);
test("owner requests only, no direct news writes, duplicate and conflicting links refused",async t=>{
 const rows=[{id,url:"articles/"+id+"/"}];let request=null,writes=0;
 const box=obj=>Response.json({type:"file",sha:"b".repeat(40),content:Buffer.from(JSON.stringify(obj)).toString("base64")});
 t.mock.method(globalThis,"fetch",async(input,opts={})=>{
  const p=new URL(input);assert.equal(p.origin,"https://api.github.com");
  if(p.pathname.endsWith("/contents/news.json"))return box(rows);
  if(p.pathname.endsWith("/contents/content/approved/"+id+".json"))return box({slug:id,status:"approved"});
  if(p.pathname.endsWith("/contents/data/dzen_link_requests/"+id+".json")){
   if(opts.method==="PUT"){writes++;const body=JSON.parse(opts.body);assert.equal(body.branch,"main");request=JSON.parse(Buffer.from(body.content,"base64"));assert.deepEqual(request,{schema_version:1,article_id:id,dzen_url:url,confirmed_by:"AfterDark1000"});return Response.json({commit:{sha:"a".repeat(40)}},{status:201})}
   return request?box(request):Response.json({}, {status:404});
  }throw Error("Unexpected GitHub request "+p.pathname);
 });
 assert.equal((await post(undefined,{Origin:env.ADMIN_ORIGIN,"content-type":"application/json"})).status,401);
 assert.equal((await post(undefined,{...auth(),Origin:"https://wrong.example"})).status,403);
 assert.equal((await post({article_id:id,dzen_url:"https://other.example/a/awnisoO-MDNV08VP"})).status,400);
 rows.push({id:"other",site_first_dzen_url:url});assert.equal((await post()).status,409);rows.pop();
 assert.equal(writes,0);
 const result=await post();assert.equal(result.status,202,await result.clone().text());assert.equal((await result.json()).status,"queued");
 assert.equal((await post()).status,202);assert.equal(writes,1);
 rows[0].site_first_dzen_url=url;rows[0].site_first_dzen_id="a".repeat(24);
 assert.equal((await (await post()).json()).status,"linked");
 assert.equal((await post({article_id:id,dzen_url:"https://dzen.ru/a/aaaaaaaaaaaaaaaa"})).status,409);
 assert.equal(writes,1);
});
