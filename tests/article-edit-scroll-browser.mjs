// Test actual browser layout and scroll events in real time, not --dump-dom's
// virtual clock, which can advance timers before the compositor scrolls.
import assert from "node:assert/strict";
import {spawn} from "node:child_process";
import {mkdtemp,readFile,rm} from "node:fs/promises";
import {tmpdir} from "node:os";
import {join,resolve} from "node:path";
import {createServer} from "node:http";
import {setTimeout as sleep} from "node:timers/promises";

const source=Array.from({length:32},(_,i)=>"Контрольный абзац "+(i+1)+". "+"Длинный текст для проверки переноса строк и сопоставления абзацев. ".repeat(6)).join("\n\n");
const body=source.replace("Контрольный абзац 7.","![Проверочное изображение](illustrations/fixture/tall.svg)\n\nКонтрольный абзац 7.").replace("Контрольный абзац 9.","| Модель | Цена |\n| --- | ---: |\n| A | 10 |\n| B | 20 |\n\nКонтрольный абзац 9.").replace("tall.svg","tall.png");
const fixture={ok:true,id:"fixture",title:"Проверка редактора",cover:"assets/test.png",markdown:body,original:body,base_sha:"a".repeat(40),pending:false,dzen_published:false};
const server=createServer(async(req,res)=>{
 const path=new URL(req.url,"http://localhost").pathname;
 try{
  if(path==="/admin/auth/gate.js"){
   res.setHeader("content-type","application/javascript");
   res.end("window.HpiiAdminAuth={fetchApi:async(path,opts)=>{if(opts?.method===\"POST\"){window.sentEdit=JSON.parse(opts.body);return {status:\"queued\"}}return ("+JSON.stringify(fixture)+")}};document.documentElement.classList.add(\"hpii-authorized\");window.dispatchEvent(new CustomEvent(\"hpii-admin-authorized\"));");
  }else if(path.endsWith(".png")){
   res.setHeader("content-type","image/svg+xml");res.end('<svg xmlns="http://www.w3.org/2000/svg" width="600" height="1000"><rect width="600" height="1000" fill="#a5b29f"/></svg>');
  }else if(["/admin/article-edit/","/admin/article-edit/app.js","/admin/dzen-tables.js"].includes(path)){
   res.setHeader("content-type",path.endsWith(".js")?"application/javascript":"text/html; charset=utf-8");
   res.end(await readFile(resolve("."+path+(path.endsWith("/")?"index.html":""))));
  }else{res.statusCode=404;res.end()}
 }catch(e){res.statusCode=500;res.end(String(e))}
});
await new Promise(ok=>server.listen(0,"127.0.0.1",ok));
const base="http://127.0.0.1:"+server.address().port;
const profile=await mkdtemp(join(tmpdir(),"hpii-dossier-"));
const chrome=spawn("google-chrome",["--headless","--no-sandbox","--disable-dev-shm-usage",
  "--disable-background-networking","--allow-file-access-from-files",
  "--remote-debugging-port=0","--user-data-dir="+profile,"about:blank"],
  {stdio:["ignore","ignore","ignore"]});
let ws;
async function until(label,probe,timeout=15000){
  const end=Date.now()+timeout;
  let last;
  while(Date.now()<end){
    last=await probe();
    if(last)return last;
    await sleep(80);
  }
  throw Error(label+" timed out");
}
try{
  const port=await until("Chrome debugging port",async()=>{
    try{return (await readFile(join(profile,"DevToolsActivePort"),"utf8")).split("\n")[0]}catch{return null}
  });
  const target=await until("Chrome page target",async()=>{
    try{return (await (await fetch("http://127.0.0.1:"+port+"/json/list")).json()).find(x=>x.type==="page")}catch{return null}
  });
  ws=new WebSocket(target.webSocketDebuggerUrl);
  await new Promise((ok,bad)=>{ws.addEventListener("open",ok,{once:true});ws.addEventListener("error",bad,{once:true})});
  let serial=0;
  const pending=new Map();
  ws.addEventListener("message",event=>{
    const msg=JSON.parse(event.data),job=pending.get(msg.id);
    if(!job)return;
    pending.delete(msg.id);clearTimeout(job.timer);
    if(msg.error)job.reject(Error(JSON.stringify(msg.error)));else job.resolve(msg.result);
  });
  function call(method,params={}){
    return new Promise((resolve,reject)=>{
      const id=++serial;
      const timer=setTimeout(()=>{pending.delete(id);reject(Error("CDP timeout: "+method))},10000);
      pending.set(id,{resolve,reject,timer});
      ws.send(JSON.stringify({id,method,params}));
    });
  }
  async function evaluate(expression){
    const r=await call("Runtime.evaluate",{expression,returnByValue:true,awaitPromise:true});
    if(r.exceptionDetails)throw Error(JSON.stringify(r.exceptionDetails));
    return r.result.value;
  }
  await call("Runtime.enable");
  ws.addEventListener("message",e=>{const m=JSON.parse(e.data);if(m.method==="Runtime.exceptionThrown")console.log("Browser exception",JSON.stringify(m.params.exceptionDetails));});
  await call("Emulation.setDeviceMetricsOverride",{width:1440,height:900,deviceScaleFactor:1,mobile:false});
  await call("Page.navigate",{url:base+"/admin/article-edit/?id=fixture"});
  const snapshot=()=>evaluate('(()=>{const l=document.getElementById("body"),r=document.getElementById("previewPane");if(!l||!r||document.getElementById("editor").hidden)return null;return {lt:l.getBoundingClientRect().top,rt:r.getBoundingClientRect().top,lh:l.clientHeight,rh:r.clientHeight,l:l.scrollTop,r:r.scrollTop,lmax:l.scrollHeight-l.clientHeight,rmax:r.scrollHeight-r.clientHeight,blocks:document.querySelectorAll("#preview > *").length}})()');
  let s=await until("editor loaded",async()=>{const v=await snapshot();const ready=await evaluate('document.getElementById("sourceMirror")?.querySelectorAll("span").length>20');return ready&&v?.blocks>20&&v.lmax>0&&v.rmax>0?v:null});
  assert.ok(Math.abs(s.lt-s.rt)<=1&&Math.abs(s.lh-s.rh)<=2,"same top and viewport height");
  assert.equal(s.l,0);assert.equal(s.r,0);
  // Exercise the real editor toolbar and rendered look, then restore the fixture.
  assert.equal(await evaluate(`(()=>{const t=document.getElementById("body");const selected=t.value.slice(0,10);t.setSelectionRange(0,10);document.querySelector('button[data-wrap="~~"]').click();return t.value.startsWith("~~")&&document.querySelector("#preview del")?.textContent===selected})()`),true);
  await evaluate(`(()=>{const t=document.getElementById("body");t.setSelectionRange(0,14);document.querySelector('button[data-wrap="~~"]').click()})()`);

  await evaluate('document.getElementById("body").scrollTop=600');
  s=await until("left scroll drives right",async()=>{const v=await snapshot();return v.r>50?v:null});
  console.log("left drives right",s);
  const before=s.l;
  await evaluate('document.getElementById("previewPane").scrollTop+=500');
  s=await until("right scroll drives left",async()=>{const v=await snapshot();return Math.abs(v.l-before)>50?v:null});
  console.log("right drives left",s);
  // Jump to the source marker of a known paragraph, and verify its rendered
  // partner is near the viewport top even with a tall image in between.
  await evaluate('(()=>{const l=document.getElementById("body"),m=document.getElementById("sourceMirror"),p=Array.from(document.querySelectorAll("#preview > *"));const i=p.findIndex(x=>x.textContent.startsWith("Контрольный абзац 12."));const a=m.querySelectorAll("span")[i];l.scrollTop=a.getBoundingClientRect().top-m.getBoundingClientRect().top-parseFloat(getComputedStyle(l).paddingTop)})()');
  await until("paragraph correspondence",async()=>evaluate('(()=>{const p=Array.from(document.querySelectorAll("#preview > *")).find(x=>x.textContent.startsWith("Контрольный абзац 12."));const r=document.getElementById("previewPane");return Math.abs(p.getBoundingClientRect().top-r.getBoundingClientRect().top-16)<35})()'));
  await evaluate('(()=>{const l=document.getElementById("body");l.scrollTop=l.scrollHeight})()');
  await until("both at bottom",async()=>{const v=await snapshot();return Math.abs(v.r-v.rmax)<3&&Math.abs(v.l-v.lmax)<3?v:null});
  await evaluate('document.getElementById("syncScroll").click()');
  s=await snapshot();const hold=s.r;
  await evaluate('document.getElementById("body").scrollTop=0');
  await sleep(300);s=await snapshot();assert.equal(s.l,0);assert.equal(s.r,hold);
  await evaluate('document.getElementById("syncScroll").click()');
  await until("sync restored",async()=>{const v=await snapshot();return v.r<3?v:null});
  await call("Emulation.setDeviceMetricsOverride",{width:390,height:844,deviceScaleFactor:1,mobile:false});
  await until("mobile stacked",async()=>{const v=await snapshot();return v.rt>v.lt+v.lh-3?v:null});
  // Real browser: two batches (four + four), including a bad file,
  // no caption dialogs, moving an empty-caption image, removing another.
  await evaluate('(async()=>{const t=document.getElementById("body"),f=document.getElementById("imageFile");t.setSelectionRange(20,20);f.click=()=>{};window.prompt=()=>{throw Error("Unexpected caption dialog")};window.confirm=()=>true;const c=document.createElement("canvas");c.width=900;c.height=500;c.getContext("2d").fillRect(0,0,900,500);window.fixtureBlob=await new Promise(ok=>c.toBlob(ok,"image/png"));window.fixtureJfif=await new Promise(ok=>c.toBlob(ok,"image/jpeg"));window.chooseBatch=(names)=>{document.getElementById("addImage").click();const dt=new DataTransfer();for(const name of names)dt.items.add(name==="broken.png"?new File(["invalid"],name,{type:"image/png"}):/\\.jfif$/i.test(name)?new File([window.fixtureJfif],name,{type:name==="two.JFIF"?"":"image/pjpeg"}):new File([window.fixtureBlob],name,{type:"image/png"}));f.files=dt.files;f.dispatchEvent(new Event("change"))};window.chooseBatch(["one.jfif","two.JFIF","three.png","four.png"])})()');
  const count=()=>evaluate('Array.from(document.querySelectorAll("#preview img")).filter(x=>x.src.startsWith("blob:")&&x.complete&&x.naturalWidth===900).length');
  await until("first four images",async()=>(await count())===4);
  await evaluate('window.chooseBatch(["five.png","broken.png","six.png","seven.png"])');
  await until("valid files survive a bad file",async()=>(await count())===7);
  assert.ok((await evaluate('document.getElementById("imageStatus").textContent')).includes("broken.png"));
  assert.equal(await evaluate('document.getElementById("imageStatus").classList.contains("error")'),true);
  await evaluate('window.chooseBatch(["eight.png"])');
  await until("eighth image visible",async()=>(await count())===8);
  assert.equal(await evaluate('document.getElementById("addImage").disabled'),true);
  const moved=await evaluate('(()=>{const t=document.getElementById("body");const line=t.value.split("\\n").find(l=>l.startsWith("![]("));const name=line.split("/").at(-1).slice(0,-1);window.movedLine=line;window.movedURL=Array.from(document.querySelectorAll("#preview img")).find(i=>i.src.startsWith("blob:")).src;const at=t.value.indexOf(line);t.setRangeText("",at,at+line.length,"end");t.dispatchEvent(new Event("input",{bubbles:true}));return {line,button:document.getElementById("addImage").textContent}})()');
  assert.ok(moved.button.includes("(7/8)"));
  await evaluate('(()=>{const t=document.getElementById("body");const at=t.value.indexOf("Контрольный абзац 5.");t.setRangeText(window.movedLine+"\\n\\n",at,at,"end");t.dispatchEvent(new Event("input",{bubbles:true}));const gone=t.value.split("\\n").find(l=>l.startsWith("![](")&&l!==window.movedLine);window.removedLine=gone;const z=t.value.indexOf(gone);t.setRangeText("",z,z+gone.length,"end");t.dispatchEvent(new Event("input",{bubbles:true}));const caption=t.value.split("\\n").find(l=>l.startsWith("![](")&&l!==window.movedLine);const p=t.value.indexOf(caption);t.setRangeText(caption.replace("![]","![Тестовая иллюстрация]"),p,p+caption.length,"end");t.dispatchEvent(new Event("input",{bubbles:true}))})()');
  await until("moved illustration keeps its original decoded blob",async()=>evaluate('Array.from(document.querySelectorAll("#preview img")).some(i=>i.src===window.movedURL&&i.complete&&i.naturalWidth===900)'));
  assert.equal(await evaluate('document.getElementById("body").value.indexOf(window.movedLine)<document.getElementById("body").value.indexOf("Контрольный абзац 5.")'),true);
  assert.ok((await evaluate('document.getElementById("addImage").textContent')).includes("(7/8)"));
  await evaluate('document.getElementById("save").click()');
  await until("image edit sent",async()=>evaluate('window.sentEdit?.illustrations?.length===7'));
  const submitted=await evaluate('({files:window.sentEdit.illustrations,body:window.sentEdit.article_markdown,base:window.sentEdit.base_sha,removed:window.removedLine})');
  for(const file of submitted.files){assert.match(file.name,/^owner-[a-f0-9]{32}\.webp$/);assert.ok(file.base64.length);const bytes=Buffer.from(file.base64,"base64");assert.equal(bytes.toString("ascii",0,4),"RIFF");assert.equal(bytes.toString("ascii",8,12),"WEBP");assert.ok(submitted.body.includes(file.name))}
  assert.ok(submitted.body.includes("![](illustrations/fixture/"+submitted.files[0].name+")"));
  assert.ok(submitted.body.includes("![Тестовая иллюстрация]"));
  assert.ok(!submitted.body.includes(submitted.removed));
  assert.equal(submitted.base,fixture.base_sha);
  // Also exercise the actual upload UI with an unpublished story and a 1133×310 chart.
  fixture.target="inbox";fixture.inbox_ref="b".repeat(40);fixture.markdown=source;fixture.original=source;fixture.cover=null;
  await call("Page.navigate",{url:base+"/admin/article-edit/?id=fixture&wide=1"});
  await until("queued editor loaded",async()=>evaluate('document.getElementById("queueNote")?.hidden===false&&document.getElementById("body")?.disabled===false'));
  await evaluate('(async()=>{const f=document.getElementById("imageFile"),t=document.getElementById("body");t.setSelectionRange(20,20);f.click=()=>{};window.prompt=()=>{throw Error("Unexpected caption dialog")};window.confirm=()=>true;document.getElementById("addImage").click();const c=document.createElement("canvas");c.width=1133;c.height=310;const ctx=c.getContext("2d"),pixels=ctx.createImageData(c.width,c.height);let seed=31;for(let i=0;i<pixels.data.length;i+=4){seed=(Math.imul(seed,1664525)+1013904223)>>>0;const v=seed>>>24;pixels.data[i]=v;pixels.data[i+1]=v;pixels.data[i+2]=v;pixels.data[i+3]=255}ctx.putImageData(pixels,0,0);const blob=await new Promise(ok=>c.toBlob(ok,"image/jpeg",.95));const dt=new DataTransfer();dt.items.add(new File([blob],"wide-chart.jfif",{type:"image/pjpeg"}));f.files=dt.files;f.dispatchEvent(new Event("change"))})()');
  await until("wide queued chart visible without cropping",async()=>evaluate('Array.from(document.querySelectorAll("#preview img")).some(i=>i.src.startsWith("blob:")&&i.complete&&i.naturalWidth===1133&&i.naturalHeight===310)'));
  await evaluate('document.getElementById("save").click()');
  await until("wide queued chart sent",async()=>evaluate('window.sentEdit?.target==="inbox"&&window.sentEdit?.illustrations?.length===1'));
  const queuedUpload=await evaluate("window.sentEdit.illustrations[0]");assert.match(queuedUpload.name,/\.webp$/);assert.equal(Buffer.from(queuedUpload.base64,"base64").toString("ascii",8,12),"WEBP");
  console.log("PASS: JFIF to WebP, aligned pane heights, bidirectional paragraph mapping, end, toggle, mobile, 8 images in two batches, bad-file isolation, move/remove, captions, preview/save, 1133x310 queued chart");
}finally{
  ws?.close();chrome.kill();server.close();
  await sleep(250);
  await rm(profile,{recursive:true,force:true,maxRetries:5,retryDelay:100});
}
