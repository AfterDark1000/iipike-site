// Test actual browser layout and scroll events in real time, not --dump-dom's
// virtual clock, which can advance timers before the compositor scrolls.
import assert from "node:assert/strict";
import {spawn} from "node:child_process";
import {mkdtemp,readFile,rm} from "node:fs/promises";
import {tmpdir} from "node:os";
import {join,resolve} from "node:path";
import {pathToFileURL} from "node:url";
import {setTimeout as sleep} from "node:timers/promises";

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
  await call("Network.enable");
  await call("Network.setBlockedURLs",{urls:["http://*","https://*"]});
  await call("Emulation.setDeviceMetricsOverride",{width:390,height:844,deviceScaleFactor:1,mobile:false});
  await call("Emulation.setEmulatedMedia",{features:[{name:"prefers-reduced-motion",value:"reduce"}]});
  const homeUrl=pathToFileURL(resolve(process.argv[2])).href;
  const layout=()=>evaluate(String.raw`(()=>{
    const g=document.getElementById("dossier"), f=document.querySelector(".home2-focus-grid");
    if(document.readyState!=="complete"||!g||!f)return null;
    const cards=[...f.querySelectorAll(".home2-focus-card")];
    const boxes=cards.map(c=>{const r=c.getBoundingClientRect();return {top:Math.round(r.top),left:r.left,right:r.right,width:r.width}});
    const logo=document.querySelector(".home2-brand-mark");
    const dossier=g.querySelector(".home2-dossier-grid");
    return {url:location.href,width:innerWidth,overflow:document.documentElement.scrollWidth>innerWidth,
      focus:boxes,focusWidth:f.clientWidth,rows:new Set(boxes.map(c=>c.top)).size,
      dossier:g.querySelectorAll(".home2-dossier-item").length,
      dossierHeight:g.offsetHeight,columns:getComputedStyle(dossier).gridTemplateColumns.split(" ").length,
      logo:logo?.naturalWidth>0,clip:getComputedStyle(logo).clipPath,
      promises:!!document.querySelector('a[href*="promises/"]'),
      briefs:document.querySelectorAll(".brief-home-link").length,
      fresh:document.querySelectorAll(".home2-lead,.home2-story").length};
  })()`);
  await call("Page.navigate",{url:homeUrl});
  for(const width of [320,390,768,1000,1440]){
    await call("Emulation.setDeviceMetricsOverride",{width,height:900,deviceScaleFactor:1,mobile:false});
    const s=await until("homepage "+width,async()=>{const x=await layout();return x?.url===homeUrl&&x.width===width?x:null});
    assert.ok(!s.overflow&&s.logo&&s.clip.startsWith("ellipse(")&&!s.promises,"approved homepage fits and logo is clipped");
    assert.equal(s.focus.length,5);assert.equal(s.fresh,5);assert.equal(s.briefs,6);assert.equal(s.dossier,3);
    assert.equal(s.rows,width<=700?5:width<=1000?2:1);
    assert.equal(s.columns,width<=1000?1:3);
    if(width>700&&width<=1000){
      assert.equal(s.focus[0].top,s.focus[2].top);
      assert.equal(s.focus[3].top,s.focus[4].top);
      assert.ok(Math.abs(s.focus[3].width-s.focus[4].width)<2);
      assert.ok(Math.abs(s.focus[4].right-s.focus[2].right)<2,"second tablet row fills width");
    }
    if(width===1440){
      assert.ok(s.dossierHeight<400,"compact dossier");
      const links=await evaluate('Array.from(document.querySelectorAll(".home-menu a,.rubric-navigation a")).map(a=>{const r=a.getBoundingClientRect(),s=getComputedStyle(a);return {x:r.left+3,y:r.top+3,bg:s.backgroundColor}})');
      assert.equal(links.length,10);
      for(let i=0;i<links.length;i++){
        await call("Input.dispatchMouseEvent",{type:"mouseMoved",x:links[i].x,y:links[i].y});
        const hover=await until("navigation hover "+i,async()=>evaluate(`(()=>{const a=document.querySelectorAll(".home-menu a,.rubric-navigation a")[${i}];const s=getComputedStyle(a);return a.matches(":hover")&&s.boxShadow.includes("inset")?s.backgroundColor:null})()`));
        assert.notEqual(hover,links[i].bg);
      }
    }
    console.log("PASS homepage",width,s.rows,s.columns);
  }
  await call("Page.navigate",{url:pathToFileURL(resolve(process.argv[3])).href});
  const archiveExpr='(()=>{const g=document.querySelector(".dossier-archive .dossier-grid");if(!g)return null;const cards=Array.from(g.querySelectorAll(".dossier-card"));return {n:cards.length,columns:getComputedStyle(g).gridTemplateColumns.split(" ").length,empty:cards.map(c=>{const art=c.querySelector(".dossier-card-art");return Math.abs(art.clientHeight-art.querySelector("img").clientHeight)})}})()';
  await until("archive document and stylesheet loaded",async()=>evaluate('document.readyState==="complete" && !!document.querySelector(".dossier-archive .dossier-grid")'));
  const archive=await evaluate(archiveExpr);
  console.log("archive desktop",archive);
  assert.ok(archive.n>=2&&archive.columns===2&&archive.empty.every(x=>x<=2),"archive images must not have empty bands");
  await call("Emulation.setDeviceMetricsOverride",{width:390,height:844,deviceScaleFactor:1,mobile:false});
  await until("archive mobile layout",async()=>{const v=await evaluate(archiveExpr);return v?.columns===1&&v.empty.every(x=>x<=2)?v:null});
  console.log("PASS: archive responsive grid");
}finally{
  ws?.close();
  chrome.kill();
  await sleep(250);
  await rm(profile,{recursive:true,force:true,maxRetries:5,retryDelay:100});
}
