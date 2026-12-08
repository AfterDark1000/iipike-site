import test from "node:test";
import assert from "node:assert/strict";
import {createHmac,createHash,webcrypto} from "node:crypto";
import {readFileSync} from "node:fs";
import gateway from "../src/index.mjs";
globalThis.crypto ||= webcrypto;
const env={ADMIN_ORIGIN:"https://iipike.ru",BACKEND_ORIGIN:"https://worker.example",GITHUB_CLIENT_ID:"fixture",
 GITHUB_CLIENT_SECRET:"fixture",SESSION_SIGNING_KEY:"fixture-secret-longer-than-thirty-two-characters",
 GITHUB_REPO_TOKEN:"fixture",ALLOWED_GITHUB_USER_ID:"284211090"};
const id="manual-cover-test",base="a".repeat(40),storySha="b".repeat(40),treeSha="c".repeat(40),
 newTree="d".repeat(40),commitSha="e".repeat(40);
const asset=readFileSync(new URL("../../assets/editorial/ubisoft-motherbrain-npc-memory-20261119.webp",import.meta.url));
const sha=createHash("sha1").update("blob "+asset.length+"\0").update(asset).digest("hex");
const target="editorial_inbox/covers/"+id+".webp";
function auth(){
 const raw=Buffer.from(JSON.stringify({kind:"session",user_id:284211090,login:"AfterDark1000",exp:Math.floor(Date.now()/1000)+600})).toString("base64url");
 return {Origin:env.ADMIN_ORIGIN,Authorization:"Bearer "+raw+"."+createHmac("sha256",env.SESSION_SIGNING_KEY).update(raw).digest("base64url")};
}
const call=(path,opts={})=>gateway.fetch(new Request(env.BACKEND_ORIGIN+path,{headers:auth(),...opts}),env);
function post(expected=storySha,name=id+".webp",bytes=asset,snapshot=null){
 const form=new FormData();
 form.set("article_id",id);form.set("story_sha",expected);form.set("file",new Blob([bytes],{type:"image/webp"}),name);
 if(snapshot!==null)form.set("cover_snapshot",snapshot);
 return call("/api/manual-cover",{method:"POST",body:form});
}
test("owner-only pinned ordinary cover upload; reject stale text, existing cover and concurrent branch changes",async(t)=>{
 let approved=true,published=false,existing=false,conflict=false,writes=[],saved=false;
 const missing=()=>Response.json({}, {status:404});
 t.mock.method(globalThis,"fetch",async(input,opts={})=>{
  const url=new URL(input);assert.equal(url.origin,"https://api.github.com");
  const path=url.pathname.split("/iipike-site")[1],ref=url.searchParams.get("ref");
  if(path==="/git/ref/heads/editorial-intake")return Response.json({object:{sha:base}});
  if(path==="/contents/articles/"+id+"/index.html"){assert.equal(ref,"main");return published?Response.json({}):missing()}
  if(path==="/contents/editorial_inbox/stories/"+id+".json"){
   assert.equal(ref,base);
   return Response.json({type:"file",sha:storySha,content:Buffer.from(JSON.stringify({id,title:"Тестовая статья",status:approved?"editor_approved":"draft",approved_by:"human_editor"})).toString("base64")});
  }
  if(path.startsWith("/contents/editorial_inbox/covers/")){
   if(ref===commitSha){assert.equal(path,"/contents/"+target);return saved?Response.json({sha}):missing()}
   assert.equal(ref,base);
   return existing&&path.endsWith(".png")?Response.json({sha:"f".repeat(40)}):missing();
  }
  if(path==="/git/commits/"+base)return Response.json({tree:{sha:treeSha}});
  const body=JSON.parse(opts.body);writes.push({path,body});
  if(path==="/git/blobs"){assert.deepEqual(Buffer.from(body.content,"base64"),asset);return Response.json({sha},{status:201})}
  if(path==="/git/trees"){assert.deepEqual(body,{base_tree:treeSha,tree:[{path:target,mode:"100644",type:"blob",sha},...(existing?[{path:target.replace(/webp$/,"png"),mode:"100644",type:"blob",sha:null}]:[])]});return Response.json({sha:newTree},{status:201})}
  if(path==="/git/commits"){assert.deepEqual(body.parents,[base]);assert.equal(body.tree,newTree);return Response.json({sha:commitSha},{status:201})}
  if(path==="/git/refs/heads/editorial-intake"){assert.deepEqual(body,{sha:commitSha,force:false});if(conflict)return Response.json({}, {status:422});saved=true;return Response.json({object:{sha:commitSha}})}
  throw Error("Unexpected GitHub request "+path);
 });
 assert.equal((await call("/api/manual-cover?article_id="+id,{headers:{Origin:env.ADMIN_ORIGIN}})).status,401);
 assert.equal((await call("/api/manual-cover?article_id="+id,{headers:{...auth(),Origin:"https://wrong.example"}})).status,403);
 assert.equal((await call("/api/manual-cover?article_id=../bad")).status,400);
 assert.equal((await call("/api/manual-cover?article_id="+id)).status,200);
 assert.equal((await post("f".repeat(40))).status,409);
 assert.equal((await post(storySha,"wrong.webp")).status,400);
 approved=false;assert.equal((await post()).status,409);approved=true;
 existing=true;assert.equal((await post()).status,409);existing=false;
 published=true;assert.equal((await post()).status,409);published=false;
 assert.equal(writes.length,0);
 conflict=true;assert.equal((await post()).status,409);assert.equal(saved,false);
 conflict=false;writes=[];
 const res=await post();assert.equal(res.status,200,await res.clone().text());
 const result=await res.json();assert.equal(result.image_path,target);assert.equal(result.image_blob_sha,sha);assert.equal(result.commit_sha,commitSha);
 assert.equal(writes.length,4);assert.equal(saved,true);
 existing=true;writes=[];saved=false;
 const lookup=await call("/api/manual-cover?article_id="+id+"&replace=1");
 assert.equal(lookup.status,200);const snapshot=(await lookup.json()).cover_snapshot;
 assert.equal(snapshot,"png:"+"f".repeat(40));
 assert.equal((await post(storySha,id+".webp",asset,"wrong")).status,409);assert.equal(writes.length,0);
 const replaced=await post(storySha,id+".webp",asset,snapshot);assert.equal(replaced.status,200,await replaced.clone().text());assert.equal(writes.length,4);
});
