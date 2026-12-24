import test from "node:test";
import assert from "node:assert/strict";
import {webcrypto,createHash} from "node:crypto";
import {readFileSync} from "node:fs";
import gateway,{__test} from "../src/index.mjs";
globalThis.crypto ||= webcrypto;
const env={ADMIN_ORIGIN:"https://iipike.ru",BACKEND_ORIGIN:"https://hpii-auth.example.workers.dev",GITHUB_CLIENT_ID:"fake-client",GITHUB_CLIENT_SECRET:"fake-secret",SESSION_SIGNING_KEY:"testing-only-secret-which-is-much-longer-than-32",GITHUB_REPO_TOKEN:"fake-token",ALLOWED_GITHUB_USER_ID:"284211090"};
const root="https://api.github.com/repos/AfterDark1000/iipike-site",head="a".repeat(40),sha="b".repeat(40),next="c".repeat(40);
const cfg={schema_version:1,items:["one"]};
const rows=["one","two"].map(id=>({id,title:id,url:"articles/"+id+"/",cover:"assets/editorial/"+id+".webp",published:"2026-11-25",rubric:"news"}));
const box=(obj,hash)=>Response.json({type:"file",sha:hash,content:Buffer.from(JSON.stringify(obj)).toString("base64")});
const call=(p,o={})=>gateway.fetch(new Request(env.BACKEND_ORIGIN+p,o),env);
async function login(){
 const start=await call("/auth/start");const cookie=start.headers.get("set-cookie").split(";")[0];
 const state=new URL(start.headers.get("location")).searchParams.get("state");
 const cb=await call("/auth/callback?code=ok&state="+state,{headers:{Cookie:cookie}});
 const token=(await cb.text()).match(/"token":"([^"]+)"/)?.[1];assert.ok(token);
 return {Origin:env.ADMIN_ORIGIN,Authorization:"Bearer "+token,"content-type":"application/json"};
}

test("owner article edits submit only a version-bound request, never rewrite the live source",async()=>{
 const saved=globalThis.fetch,writes=[];let pending=null;
 const doc={slug:"one",status:"approved",title:"Статья",cover:"assets/editorial/one.webp",article_markdown:"Текст"};
 globalThis.fetch=async(url,opts={})=>{
   const u=String(url);
   if(u==="https://github.com/login/oauth/access_token")return Response.json({access_token:"user-token"});
   if(u==="https://api.github.com/user")return Response.json({id:284211090,login:"AfterDark1000"});
   assert.ok(u.startsWith(root),u);const p=u.slice(root.length);
   if(p==="/git/ref/heads/main")return Response.json({object:{sha:head}});
   if(p==="/contents/news.json?ref="+head)return box(rows,"d".repeat(40));
   if(p==="/contents/content/approved/one.json?ref="+head)return box(doc,sha);
   if(p==="/contents/editorial_inbox/stories/one.json?ref="+head)return Response.json({}, {status:404});
   if(p==="/contents/data/article_edits/requests/one.json?ref="+head)return pending?box(pending,next):Response.json({}, {status:404});
   if(p==="/contents/data/article_edits/receipts/one.json?ref="+head)return Response.json({}, {status:404});
   if(p==="/contents/data/article_edits/requests/one.json"&&opts.method==="PUT"){
     const b=JSON.parse(opts.body);writes.push(b);pending=JSON.parse(Buffer.from(b.content,"base64"));
     return Response.json({commit:{sha:next},content:{sha:next}},{status:201});
   }
   throw Error(p);
 };
 try{
  assert.equal((await call("/api/article-edit?article_id=one",{headers:{Origin:env.ADMIN_ORIGIN}})).status,401);
  const headers=await login();
  const get=await call("/api/article-edit?article_id=one",{headers});assert.equal(get.status,200);assert.equal((await get.json()).markdown,"Текст");
  const send=d=>call("/api/article-edit",{method:"POST",headers,body:JSON.stringify(d)});
  const d={article_id:"one",base_sha:sha,article_markdown:"Исправленный текст"};
  assert.equal((await send({...d,base_sha:next})).status,409);
  assert.equal((await send({...d,title:"Подмена"})).status,400);
  const res=await send(d);assert.equal(res.status,202);assert.equal((await res.json()).status,"queued");
  assert.equal(writes.length,1);assert.equal(pending.article_markdown,d.article_markdown);
  assert.equal((await send(d)).status,409);assert.equal(writes.length,1);
 }finally{globalThis.fetch=saved}
});

test("article illustration payload accepts only the bounded owner WebP shape",()=>{
 const body={article_id:"one",base_sha:sha,article_markdown:"Текст"};
 const image={name:"owner-"+"a".repeat(32)+".webp",base64:"AAAA"};
 assert.ok(__test.validArticleEdit({...body,illustration:image}));
 assert.ok(__test.validArticleEdit({...body,cover_replacement:image}));
 assert.ok(!__test.validArticleEdit({...body,target:"inbox",cover_replacement:image}));
 assert.ok(!__test.validArticleEdit({...body,cover_replacement:image,illustration:image}));
 assert.ok(!__test.validArticleEdit({...body,cover_replacement:{...image,name:"../cover.webp"}}));
 const second={...image,name:"owner-"+"b".repeat(32)+".webp"};
 assert.ok(__test.validArticleEdit({...body,illustrations:[image,second]}));
 for(const bad of [[],[image,image],Array.from({length:9},(_,i)=>({...image,name:"owner-"+String(i).repeat(32)+".webp"}))])assert.ok(!__test.validArticleEdit({...body,illustrations:bad}));
 assert.ok(!__test.validArticleEdit({...body,illustration:image,illustrations:[second]}));
 for(const bad of [{...image,name:"../one.webp"},{...image,name:"test.png"},{...image,base64:"!"},{...image,base64:"A".repeat(600004)},{...image,sha:"unexpected"}]){
   assert.ok(!__test.validArticleEdit({...body,illustration:bad}));
 }
});

// Genuine Pillow-encoded 800×600 lossless WebP, deliberately below 1 KB.
const squareish=Buffer.from("UklGRjgAAABXRUJQVlA4TCsAAAAvH8OVAAdQ+JoXv/8BAUnS//9kRP8z/vOf//znP//5z3/+85///Oc//2cTAA==","base64");
test("inline WebP decoding accepts non-cover aspect and small valid lossless images",()=>{
 assert.deepEqual(__test.webpDimensions(squareish,{cover:false}),{width:800,height:600});
 assert.throws(()=>__test.webpDimensions(squareish),/image_size_invalid/);
 const invalid=Buffer.from(squareish);invalid[4]=0;
 assert.throws(()=>__test.webpDimensions(invalid,{cover:false}),/webp_riff_size_invalid/);
 const extended=Buffer.alloc(1024);extended.write("RIFF");extended.writeUInt32LE(1016,4);extended.write("WEBPVP8X",8);extended.writeUInt32LE(10,16);extended.writeUIntLE(799,24,3);extended.writeUIntLE(599,27,3);
 assert.deepEqual(__test.webpDimensions(extended,{cover:false}),{width:800,height:600});
 assert.throws(()=>__test.webpDimensions(extended),/webp_dimensions_invalid/);
 extended[20]=2;assert.throws(()=>__test.webpDimensions(extended,{cover:false}),/animated_webp_invalid/);
});

test("wide 1133×310 chart passes queued and published illustration dimensions, not cover dimensions",()=>{
 const wide=Buffer.from("UklGRjIAAABXRUJQVlA4TCYAAAAvbERNAAfQygrWtP8BAUnS//9kRP8z/vOf//znP//5z3/+83/+AQ==","base64");
 // Add a legal ancillary RIFF chunk to exercise the existing inbox size floor.
 const junk=Buffer.alloc(5008);junk.write("JUNK");junk.writeUInt32LE(5000,4);
 const padded=Buffer.concat([wide,junk]);padded.writeUInt32LE(padded.length-8,4);
 assert.deepEqual(__test.inlineIllustrationDimensions(padded,"inbox"),{width:1133,height:310});
 assert.deepEqual(__test.inlineIllustrationDimensions(wide,"main"),{width:1133,height:310});
 assert.throws(()=>__test.inlineIllustrationDimensions(wide,"inbox"),/illustration_size_invalid/);
 assert.throws(()=>__test.webpDimensions(padded),/webp_dimensions_invalid/);
 const narrow=Buffer.from(padded);const h=99-1;narrow[22]=(narrow[22]&63)|((h&3)<<6);narrow[23]=(h>>2)&255;narrow[24]=(narrow[24]&240)|((h>>10)&15);
 assert.throws(()=>__test.inlineIllustrationDimensions(narrow,"inbox"),/illustration_dimensions_invalid/);
});
test("owner image and edit request commit atomically without overwriting published assets",async()=>{
 const saved=globalThis.fetch,writes=[];
 const name="owner-"+"d".repeat(32)+".webp";
 const image=readFileSync(new URL("../../assets/editorial/ubisoft-motherbrain-npc-memory-20261119.webp",import.meta.url));
 assert.ok(image.length<=450000);
 const hash=createHash("sha1").update("blob "+image.length+"\0").update(image).digest("hex");
 const upload="data/article_edits/uploads/one/"+name,asset="assets/editorial/inline/one/"+name;
 const doc={slug:"one",status:"approved",title:"Статья",cover:"assets/editorial/one.webp",article_markdown:"Текст"};
 const second="owner-"+"e".repeat(32)+".webp";
 const secondHash=createHash("sha1").update("blob "+squareish.length+"\0").update(squareish).digest("hex");
 let existing=false,conflict=false,batchMode=false;
 globalThis.fetch=async(url,opts={})=>{
   const u=String(url);
   if(u==="https://github.com/login/oauth/access_token")return Response.json({access_token:"user-token"});
   if(u==="https://api.github.com/user")return Response.json({id:284211090,login:"AfterDark1000"});
   assert.ok(u.startsWith(root));const p=u.slice(root.length);
   if(p==="/git/ref/heads/main")return Response.json({object:{sha:head}});
   if(p==="/contents/news.json?ref="+head)return box(rows,"d".repeat(40));
   if(p==="/contents/content/approved/one.json?ref="+head)return box(doc,sha);
   if(p==="/contents/editorial_inbox/stories/one.json?ref="+head)return Response.json({}, {status:404});
   if(p==="/contents/data/article_edits/requests/one.json?ref="+head||p==="/contents/data/article_edits/receipts/one.json?ref="+head||p==="/contents/"+upload+"?ref="+head)return Response.json({}, {status:404});
   if(p==="/contents/data/article_edits/uploads/one/"+second+"?ref="+head||p==="/contents/assets/editorial/inline/one/"+second+"?ref="+head)return Response.json({}, {status:404});
   if(p==="/contents/"+asset+"?ref="+head)return Response.json({}, {status:existing?200:404});
   if(p==="/git/commits/"+head)return Response.json({tree:{sha:"e".repeat(40)}});
   const payload=JSON.parse(opts.body);writes.push(p);
   if(p==="/git/blobs"){const bytes=Buffer.from(payload.content,"base64");if(batchMode&&bytes.equals(squareish))return Response.json({sha:secondHash},{status:201});assert.deepEqual(bytes,image);return Response.json({sha:hash},{status:201})}
   if(p==="/git/trees"){
     assert.equal(payload.base_tree,"e".repeat(40));
     assert.deepEqual(payload.tree[0],{path:upload,mode:"100644",type:"blob",sha:hash});
     if(batchMode)assert.deepEqual(payload.tree[1],{path:"data/article_edits/uploads/one/"+second,mode:"100644",type:"blob",sha:secondHash});
     const record=payload.tree[batchMode?2:1];assert.equal(record.path,"data/article_edits/requests/one.json");
     const req=JSON.parse(record.content);
     assert.equal(req.base_sha,sha);if(batchMode)assert.deepEqual(req.illustrations,[{name,sha:hash},{name:second,sha:secondHash}]);else assert.deepEqual(req.illustration,{name,sha:hash});assert.ok(req.article_markdown.includes(name));
     return Response.json({sha:"f".repeat(40)},{status:201});
   }
   if(p==="/git/commits"){assert.deepEqual(payload.parents,[head]);return Response.json({sha:next},{status:201})}
   if(p==="/git/refs/heads/main"){assert.deepEqual(payload,{sha:next,force:false});return conflict?Response.json({}, {status:422}):Response.json({object:{sha:next}})}
   throw Error(p);
 };
 try{
   const headers=await login();
   const send=d=>call("/api/article-edit",{method:"POST",headers,body:JSON.stringify(d)});
   const d={article_id:"one",base_sha:sha,article_markdown:"Текст\n\n![Картинка](illustrations/one/"+name+")",illustration:{name,base64:image.toString("base64")}};
   assert.equal((await send({...d,base_sha:next})).status,409);
   assert.equal((await send({...d,article_markdown:"Без изображения"})).status,400);
   existing=true;assert.equal((await send(d)).status,409);existing=false;
   assert.equal(writes.length,0);
   conflict=true;assert.equal((await send(d)).status,409);
   conflict=false;writes.length=0;
   const res=await send(d);assert.equal(res.status,202,await res.clone().text());
   assert.deepEqual(writes,["/git/blobs","/git/trees","/git/commits","/git/refs/heads/main"]);
   batchMode=true;writes.length=0;
   const {illustration,...plain}=d;
   const batch={...plain,article_markdown:d.article_markdown+"\n\n![Вторая](illustrations/one/"+second+")",illustrations:[illustration,{name:second,base64:squareish.toString("base64")}]};
   assert.equal((await send({...batch,article_markdown:d.article_markdown})).status,400);
   assert.equal(writes.length,0);
   const savedBatch=await send(batch);assert.equal(savedBatch.status,202,await savedBatch.clone().text());
   assert.deepEqual(writes,["/git/blobs","/git/blobs","/git/trees","/git/commits","/git/refs/heads/main"]);
 }finally{globalThis.fetch=saved}
});


test("approved queued article is readable without cover and submits a version-bound inbox request",async()=>{
 const saved=globalThis.fetch,writes=[];let pending=null,published=false,largeBlobFailure=false,blobReads=0;
 const catalogBlob="e".repeat(40);
 const padding={id:"padding",summary:"x".repeat(1048576)};
 const intake="d".repeat(40);
 const story={id:"queued",status:"editor_approved",approved_by:"human_editor",title:"В очереди",article_markdown:"Текст"};
 const live={slug:"queued",status:"approved",title:"В очереди",cover:"assets/editorial/queued.webp",article_markdown:"Текст"};
 globalThis.fetch=async(url,opts={})=>{
   const u=String(url);
   if(u==="https://github.com/login/oauth/access_token")return Response.json({access_token:"user-token"});
   if(u==="https://api.github.com/user")return Response.json({id:284211090,login:"AfterDark1000"});
   assert.ok(u.startsWith(root));const p=u.slice(root.length);
   if(p==="/git/ref/heads/main")return Response.json({object:{sha:head}});
   if(p==="/git/ref/heads/editorial-intake")return Response.json({object:{sha:intake}});
   if(p==="/contents/news.json?ref="+head){
     assert.equal(opts.headers.accept,"application/vnd.github.object+json");
     return Response.json({type:"file",sha:catalogBlob,encoding:"none",content:"",size:1049000});
   }
   if(p==="/git/blobs/"+catalogBlob){
     assert.equal(opts.headers.accept,"application/vnd.github.raw+json");blobReads++;
     if(largeBlobFailure)return Response.json({}, {status:403});
     return Response.json(published?[...rows,padding,{id:"queued",url:"articles/queued/"}]:[...rows,padding]);
   }
   if(p==="/contents/content/approved/queued.json?ref="+head)return published?box(live,next):Response.json({}, {status:404});
   if(p==="/contents/editorial_inbox/stories/queued.json?ref="+intake||p==="/contents/editorial_inbox/stories/queued.json?ref="+head)return box(story,sha);
   if(p==="/contents/editorial_inbox/covers?ref="+intake)return Response.json([]);
   if(p==="/contents/data/article_edits/requests/queued.json?ref="+head)return pending?box(pending,next):Response.json({}, {status:404});
   if(p==="/contents/data/article_edits/receipts/queued.json?ref="+head)return Response.json({}, {status:404});
   if(p==="/contents/data/article_edits/requests/queued.json"&&opts.method==="PUT"){
     const b=JSON.parse(opts.body);writes.push(b);pending=JSON.parse(Buffer.from(b.content,"base64"));
     return Response.json({commit:{sha:next},content:{sha:next}},{status:201});
   }
   throw Error(p);
 };
 try{
   const headers=await login();
   const get=await call("/api/article-edit?article_id=queued",{headers});
   assert.equal(get.status,200);const state=await get.json();
   assert.equal(state.target,"inbox");assert.equal(state.cover,null);assert.equal(state.base_sha,sha);assert.equal(state.inbox_ref,intake);
   assert.equal(blobReads,1);
   largeBlobFailure=true;
   const unavailable=await call("/api/article-edit?article_id=queued",{headers});
   assert.equal(unavailable.status,502);assert.equal(writes.length,0);
   largeBlobFailure=false;
   const send=d=>call("/api/article-edit",{method:"POST",headers,body:JSON.stringify(d)});
   const d={article_id:"queued",target:"inbox",base_sha:sha,article_markdown:"Исправленный текст"};
   assert.equal((await send({...d,target:"main"})).status,400);
   assert.equal((await send({...d,base_sha:next})).status,409);
   assert.equal(writes.length,0);
   const {target,...legacy}=d;
   const accepted=await send(legacy);assert.equal(accepted.status,202,await accepted.clone().text());
   assert.equal(pending.target,"inbox");assert.equal(pending.base_sha,sha);
   pending=null;writes.length=0;
   // Article is released after opening the editor. Exact original survives
   // and can still be submitted to the same request/receipt mechanism.
   published=true;
   const res=await send(legacy);assert.equal(res.status,202,await res.clone().text());
   assert.equal(pending.target,"inbox");assert.equal(pending.base_sha,sha);assert.equal(writes[0].branch,"main");
   assert.equal((await send(d)).status,409);assert.equal(writes.length,1);
 }finally{globalThis.fetch=saved}
});
