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

test("confirmed title is owner-only, registers site first and atomically edits only approved social rows; partial result is retryable",async t=>{
 const title="Кто оказался самым прожорливым пользователем ИИ?",oldTitle="Исходный заголовок";
 const rows=[{id,url:"articles/"+id+"/",title:oldTitle}];
 const queues={threads_editorial_queue:{schema_version:1,items:[{id,dzen_title:oldTitle,status:"approved",threads_text:"Не менять"}]},x_editorial_queue:{schema_version:1,items:[{id,dzen_title:oldTitle,status:"approved",x_text:"Не менять"}]}};
 let request=null,siteWrites=0,socialCommits=0,block=true,entries=[];
 const box=obj=>Response.json({type:"file",sha:"b".repeat(40),content:Buffer.from(JSON.stringify(obj)).toString("base64")});
 const sha=c=>c.repeat(40);
 t.mock.method(globalThis,"fetch",async(input,opts={})=>{
  const p=new URL(input);assert.equal(p.origin,"https://api.github.com");
  if(p.pathname.includes("/iipike-site/")){
   if(p.pathname.endsWith("/contents/news.json"))return box(rows);
   if(p.pathname.endsWith("/contents/content/approved/"+id+".json"))return box({slug:id,status:"approved"});
   if(p.pathname.endsWith("/contents/data/dzen_link_requests/"+id+".json")){
    if(opts.method==="PUT"){siteWrites++;request=JSON.parse(Buffer.from(JSON.parse(opts.body).content,"base64"));return Response.json({commit:{sha:sha("a")}},{status:201})}
    return request?box(request):Response.json({}, {status:404});
   }
  }else if(p.pathname.includes("/dzen-telegram-crosspost/")){
   if(p.pathname.endsWith("/git/ref/heads/main"))return block?Response.json({}, {status:403}):Response.json({object:{sha:sha("c")}});
   if(p.pathname.endsWith("/git/commits/"+sha("c")))return Response.json({tree:{sha:sha("d")}});
   for(const [key,value] of Object.entries(queues))if(p.pathname.endsWith("/contents/"+key+".json")){assert.equal(p.searchParams.get("ref"),sha("c"));return box(value)}
   if(p.pathname.endsWith("/git/trees")){const body=JSON.parse(opts.body);assert.equal(body.base_tree,sha("d"));entries=body.tree;return Response.json({sha:sha("e")},{status:201})}
   if(p.pathname.endsWith("/git/commits")){assert.deepEqual(JSON.parse(opts.body).parents,[sha("c")]);return Response.json({sha:sha("f")},{status:201})}
   if(p.pathname.endsWith("/git/refs/heads/main")){assert.deepEqual(JSON.parse(opts.body),{sha:sha("f"),force:false});socialCommits++;for(const e of entries)queues[e.path.replace(".json","")]=JSON.parse(e.content);return Response.json({object:{sha:sha("f")}})}
  }
  throw Error("Unexpected request "+p.pathname);
 });
 const body={article_id:id,dzen_title:title};
 assert.equal((await post(body,{Origin:env.ADMIN_ORIGIN,"content-type":"application/json"})).status,401);
 assert.equal((await post({...body,dzen_title:""})).status,400);
 assert.equal(siteWrites,0);
 const partial=await post(body);assert.equal(partial.status,202);assert.equal((await partial.json()).status,"partial");
 assert.deepEqual(request,{schema_version:1,article_id:id,dzen_title:title,confirmed_by:"AfterDark1000"});
 assert.equal(siteWrites,1);assert.equal(socialCommits,0);
 block=false;
 const done=await post(body);assert.equal(done.status,202);assert.deepEqual((await done.json()).social,{threads:"updated",x:"updated"});
 assert.equal(siteWrites,1);assert.equal(socialCommits,1);
 assert.equal(queues.threads_editorial_queue.items[0].threads_text,"Не менять");
 assert.equal(queues.x_editorial_queue.items[0].x_text,"Не менять");
 assert.equal((await (await post(body)).json()).social.threads,"unchanged");
 assert.equal(socialCommits,1);
 queues.x_editorial_queue.items[0].status="published";
 const protectedResult=await post({...body,dzen_title:"Ещё один заголовок"});
 assert.equal((await protectedResult.json()).status,"partial");assert.equal(socialCommits,1);
});
