import test from "node:test";
import assert from "node:assert/strict";
import {createHmac,webcrypto} from "node:crypto";
import gateway from "../src/index.mjs";
globalThis.crypto ||= webcrypto;
const env={ADMIN_ORIGIN:"https://iipike.ru",BACKEND_ORIGIN:"https://worker.example",GITHUB_CLIENT_ID:"fixture",GITHUB_CLIENT_SECRET:"fixture",SESSION_SIGNING_KEY:"fixture-secret-longer-than-thirty-two-characters",GITHUB_REPO_TOKEN:"fixture",ALLOWED_GITHUB_USER_ID:"284211090"};
const id="test-story",sha="b".repeat(40);
function auth(){const raw=Buffer.from(JSON.stringify({kind:"session",user_id:284211090,login:"AfterDark1000",exp:Math.floor(Date.now()/1000)+600})).toString("base64url");return {Origin:env.ADMIN_ORIGIN,Authorization:"Bearer "+raw+"."+createHmac("sha256",env.SESSION_SIGNING_KEY).update(raw).digest("base64url"),"content-type":"application/json"}}
const post=(action,headers=auth(),article_id=id)=>gateway.fetch(new Request(env.BACKEND_ORIGIN+"/api/urgent-publication",{method:"POST",headers,body:JSON.stringify({article_id,action})}),env);
test("owner-only exact urgent requests preserve gates and unrelated IDs",async t=>{
 const box=obj=>Response.json({type:"file",sha,content:Buffer.from(JSON.stringify(obj)).toString("base64")});
 const missing=()=>Response.json({}, {status:404});
 let approved=true,cover=true,published=false,linked=false,observed=false,conflict=false,siteConflict=false;
 let site={story_id:"older",urgent:true,requested_at:"2020-01-01T00:00:00Z"},dzen={schema_version:1,article_ids:["older"]},writes=[];
 t.mock.method(globalThis,"fetch",async(input,opts={})=>{
   const p=new URL(input),path=p.pathname.replace("/repos/AfterDark1000/iipike-site","");
   if(opts.method==="PUT"){
     assert.ok(["/contents/.github/site-first-urgent-request.json","/contents/data/dzen_rss_urgent_requests.json"].includes(path));
     const b=JSON.parse(opts.body);assert.equal(b.branch,"main");assert.equal(b.sha,sha);
     if(conflict||(siteConflict&&path.includes("site-first")))return Response.json({}, {status:409});
     const value=JSON.parse(Buffer.from(b.content,"base64"));writes.push(path);
     if(path.includes("site-first")){site=value;assert.equal(b.message,"hpii: [hpii-urgent-release] "+id)}else dzen=value;
     return Response.json({commit:{sha}},{status:200});
   }
   if(path==="/git/ref/heads/editorial-intake")return Response.json({object:{sha}});
   if(path==="/contents/articles/"+id+"/index.html")return published?box({}):missing();
   if(path==="/contents/editorial_inbox/stories/"+id+".json")return box({id,status:approved?"editor_approved":"draft",approved_by:"human_editor"});
   if(path.startsWith("/contents/editorial_inbox/covers/"))return cover&&path.endsWith(".webp")?box({}):missing();
   if(path==="/contents/data/editorial_full_catalog_snapshot.json")return box({entries:observed?[{title:"Test story",url_evidence:"recorded_in_editorial_archive",title_evidence:"recorded",dzen_url:"https://dzen.ru/a/abcdefghijklmnop",published_at_utc:"2026-12-09T06:17:22Z"}]:[]});
   if(path==="/contents/news.json")return box([{id,title:"Test story",published_at_utc:"2026-12-09T05:49:52Z",url:"articles/"+id+"/",...(linked?{site_first_dzen_url:"https://dzen.ru/a/test"}:{})}]);
   if(path==="/contents/.github/site-first-urgent-request.json")return box(site);
   if(path==="/contents/data/dzen_rss_urgent_requests.json")return box(dzen);
   throw Error("unexpected "+path);
 });
 assert.equal((await post("site_now",{Origin:env.ADMIN_ORIGIN,"content-type":"application/json"})).status,401);
 assert.equal((await post("site_now",{...auth(),Origin:"https://wrong.example"})).status,403);
 assert.equal((await post("site_now",auth(),"../bad")).status,400);
 approved=false;assert.equal((await post("site_now")).status,409);approved=true;
 cover=false;assert.equal((await post("site_now")).status,409);cover=true;
 assert.equal(writes.length,0);
 conflict=true;assert.equal((await post("dzen_now")).status,409);conflict=false;
 assert.equal((await post("dzen_now")).status,202);assert.deepEqual(dzen.article_ids,["older",id]);
 assert.equal((await post("dzen_now")).status,200);
 assert.equal((await post("site_now")).status,202);assert.equal(site.story_id,id);assert.equal(site.urgent,true);
 assert.equal((await post("site_now")).status,200);
 published=true;assert.equal((await post("site_now")).status,409);
 observed=true;assert.equal((await post("dzen_now")).status,409);observed=false;
 linked=true;assert.equal((await post("dzen_now")).status,409);
 assert.equal(writes.length,2);
 published=false;linked=false;site={story_id:"older",urgent:true,requested_at:"2020-01-01T00:00:00Z"};dzen={schema_version:1,article_ids:["older"]};writes=[];
 conflict=true;assert.equal((await post("site_dzen_now")).status,409);assert.equal(writes.length,0);conflict=false;
 siteConflict=true;let partial=await post("site_dzen_now");assert.equal((await partial.json()).status,"dzen_requested_site_failed");assert.deepEqual(dzen.article_ids,["older",id]);assert.equal(site.story_id,"older");siteConflict=false;
 assert.equal((await post("site_dzen_now")).status,202);assert.equal(site.story_id,id);assert.deepEqual(writes,["/contents/data/dzen_rss_urgent_requests.json","/contents/.github/site-first-urgent-request.json"]);
 assert.equal((await post("site_dzen_now")).status,200);assert.equal(writes.length,2);
});
