// Test actual browser layout and scroll events in real time, not --dump-dom's
// virtual clock, which can advance timers before the compositor scrolls.
import assert from "node:assert/strict";
import {spawn} from "node:child_process";
import {createServer} from "node:http";
import {mkdtemp,readFile,rm,mkdir,writeFile} from "node:fs/promises";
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
  const layout=()=>evaluate('(()=>{if(document.readyState!=="complete")return null;const card=document.querySelector(".rubric-r2 .archive-card");if(!card)return null;const r=card.getBoundingClientRect(),im=card.querySelector("img").getBoundingClientRect(),copy=card.querySelector(".rubric-copy").getBoundingClientRect(),time=card.querySelector(".rubric-time").getBoundingClientRect();return {url:location.href,viewport:innerWidth,overflow:document.documentElement.scrollWidth>innerWidth,card:r.width,img:im.width,ib:im.bottom,ct:copy.top,cw:copy.width,time:time.top,title:parseFloat(getComputedStyle(card.querySelector("h3")).fontSize),radius:parseFloat(getComputedStyle(card).borderTopLeftRadius),dates:document.querySelectorAll(".rubric-day-title").length,columns:getComputedStyle(card).gridTemplateColumns.split(" ").length}})()');
  async function check(rubric,width){
    await call("Emulation.setDeviceMetricsOverride",{width,height:844,deviceScaleFactor:1,mobile:false});
    const url=pathToFileURL(resolve(rubric==="archive"?"articles/index.html":(rubric.startsWith("entities/")||rubric.startsWith("topics/"))?rubric+"/index.html":"rubrics/"+rubric+"/index.html")).href;
    await call("Page.navigate",{url});
    return until("R2 "+rubric+" at "+width,async()=>{const s=await layout();return s?.url===url&&s.viewport===width?s:null});
  }
  for(const rubric of ["news","skynet","what-are-you-doing","quotes","made-with-ai"]){
    const s=await check(rubric,390);
    console.log(rubric,s);
    assert.ok(!s.overflow&&s.dates>0&&s.columns===1&&s.img>=s.card-3&&s.img>=320&&s.ct>=s.ib&&s.title>=19&&s.radius>=8,"full-width readable mobile card");
  }
  const tiny=await check("skynet",320);
  console.log("small phone",tiny);
  assert.ok(!tiny.overflow&&tiny.img>=tiny.card-3&&tiny.img>=275&&tiny.ct>=tiny.ib,"small phone fits including scrollbar");
  const tablet=await check("skynet",650);
  console.log("tablet",tablet);
  assert.ok(!tablet.overflow&&tablet.columns===2&&tablet.img>200,"compact tablet row");
  const desktop=await check("skynet",1440);
  console.log("desktop",desktop);
  assert.ok(!desktop.overflow&&desktop.columns===4&&Math.abs(desktop.img-156)<=2&&desktop.title===17,"approved desktop R2");
  for(const width of [320,390,650,1440]){
    const a=await check("archive",width);
    console.log("all articles archive",width,a);
    assert.ok(!a.overflow&&a.dates>0,"archive fits viewport");
    const labels=await evaluate('Array.from(document.querySelectorAll(".archive-r2 .archive-card")).every(c=>c.querySelector(".archive-rubric")?.textContent.trim())');
    assert.ok(labels,"every article has a rubric label");
    if(width<=540)assert.ok(a.columns===1&&a.img>=a.card-3&&a.ct>=a.ib,"archive mobile full-width cover");
    else if(width<=700)assert.equal(a.columns,2);
    else assert.ok(a.columns===4&&Math.abs(a.img-156)<=2,"archive desktop R2");
  }
  for(const page of ["entities/companies/openai","entities/products/chatgpt","topics/ai-in-russia","topics/agents"]){
    for(const width of [320,390,650,1440]){
      const s=await check(page,width);
      console.log(page,width,s);
      assert.ok(!s.overflow&&s.dates>0,"entity R2 fits viewport");
      if(width<=540)assert.ok(s.columns===1&&s.img>=s.card-3&&s.ct>=s.ib,"entity mobile cover");
      else if(width<=700)assert.equal(s.columns,2);
      else assert.ok(s.columns===4&&Math.abs(s.img-156)<=2,"entity desktop R2");
    }
  }
  for(const width of [320,390,650,1440]){
    await call("Emulation.setDeviceMetricsOverride",{width,height:844,deviceScaleFactor:1,mobile:false});
    const url=pathToFileURL(resolve("topics/index.html")).href;
    await call("Page.navigate",{url});
    const s=await until("topic directory",async()=>{
      const result=await evaluate('(()=>{const g=document.querySelector(".topic-atlas");if(document.readyState!=="complete"||!g)return null;return {url:location.href,width:innerWidth,overflow:document.documentElement.scrollWidth>innerWidth,columns:getComputedStyle(g.querySelector(".directory-row")).gridTemplateColumns.split(" ").length,tiles:g.querySelectorAll(".directory-row").length,groups:g.querySelectorAll(".directory-section").length,icons:g.querySelectorAll(".symbol svg").length,sectionDisplay:getComputedStyle(g.querySelector(".directory-section")).display}})()');
      return result?.url===url&&result.width===width?result:null;
    });
    assert.ok(!s.overflow&&s.tiles>0,"topic directory fits");
    assert.equal(s.columns,width<=560?3:4);assert.ok(s.groups>=3&&s.icons===s.tiles);assert.equal(s.sectionDisplay,width<=560?"block":"grid");
  }
  for(const width of [320,390,650,1440]){
    await call("Emulation.setDeviceMetricsOverride",{width,height:844,deviceScaleFactor:1,mobile:false});
    const url=pathToFileURL(resolve("briefs/index.html")).href;
    await call("Page.navigate",{url});
    const s=await until("short news wire",async()=>{
      const result=await evaluate('(()=>{const day=document.querySelector(".brief-wire .brief-day"),row=day?.querySelector(".brief-item");if(document.readyState!=="complete"||!row)return null;return {url:location.href,width:innerWidth,overflow:document.documentElement.scrollWidth>innerWidth,dayDisplay:getComputedStyle(day).display,columns:getComputedStyle(row).gridTemplateColumns.split(" ").length,bodySize:parseFloat(getComputedStyle(row.querySelector("p")).fontSize),groups:document.querySelectorAll(".brief-day").length,stories:document.querySelectorAll(".brief-item").length,images:document.querySelectorAll(".brief-items img").length,menu:[...document.querySelectorAll(".home-menu a")].map(a=>a.textContent)}})()');
      return result?.url===url&&result.width===width?result:null;
    });
    assert.ok(!s.overflow&&s.groups>0&&s.stories>0&&s.images===0&&s.bodySize>=14,"short news wire readable without overflow");
    assert.equal(s.columns,width<=700?1:2);
    assert.equal(s.dayDisplay,width<=700?"block":"grid");
    assert.deepEqual(s.menu,["Все статьи","Коротко","Досье","Компании и продукты"]);
  }
  const server=createServer(async(req,res)=>{
    try{
      const pathname=new URL(req.url,"http://localhost").pathname;
      const path=resolve("."+decodeURIComponent(pathname)+(pathname.endsWith("/")?"index.html":""));
      if(!path.startsWith(resolve(".")+"/"))throw Error("outside root");
      const content=await readFile(path);
      res.writeHead(200,{"Content-Type":path.endsWith(".html")?"text/html; charset=utf-8":path.endsWith(".js")?"application/javascript":path.endsWith(".css")?"text/css":path.endsWith(".webp")?"image/webp":"application/octet-stream"});
      res.end(content);
    }catch{res.writeHead(404);res.end()}
  });
  await new Promise(ok=>server.listen(0,"127.0.0.1",ok));
  try{
    await call("Network.setBlockedURLs",{urls:["https://*"]});
    const origin="http://127.0.0.1:"+server.address().port;
    // Isolated design snapshot for chief editor approval; no production homepage changes.
    if(process.env.HOME_886_PREVIEW_DIR){
      const output=process.env.HOME_886_PREVIEW_DIR;
      await mkdir(output,{recursive:true});
      for(const width of [320,390,701,768,900,1000,1440]){
        await call("Emulation.setDeviceMetricsOverride",{width,height:844,deviceScaleFactor:1,mobile:false});
        const url=origin+"/lab/design/home-2/";
        await call("Page.navigate",{url});
        await until("homepage lab "+width,()=>evaluate(`location.href===${JSON.stringify(url)}&&document.readyState==="complete"&&!!document.querySelector(".home2-focus-grid")`));
        const s=await evaluate(`(async()=>{const imgs=[...document.querySelectorAll("main img")];await Promise.all(imgs.map(async im=>{im.loading="eager";try{await im.decode()}catch{}}));return {overflow:document.documentElement.scrollWidth>innerWidth,focus:[...document.querySelectorAll(".home2-focus-card")].map(a=>a.dataset.rubric),fresh:[...document.querySelectorAll(".home2-lead,.home2-story")].map(a=>a.href),sections:[...document.querySelectorAll("main section[id]")].map(e=>e.id),images:imgs.every(im=>im.naturalWidth>0),columns:getComputedStyle(document.querySelector(".home2-focus-grid")).gridTemplateColumns.split(" ").length,promises:document.querySelectorAll('main a[href*="promises/"]').length,headings:document.querySelectorAll("main h1").length}})()`);
        assert.ok(!s.overflow&&s.images,"lab images and layout fit "+width);
        const brand=await evaluate(`(async()=>{const im=document.querySelector("header .logo .home2-brand-mark");if(!im)return null;await im.decode();return {width:im.naturalWidth,height:im.naturalHeight,clip:getComputedStyle(im).clipPath,badge:!!document.querySelector("header .logo .badge"),favicon:document.querySelector('link[rel="icon"]')?.getAttribute("href"),size:im.getBoundingClientRect().width}})()`);
        assert.ok(brand&&brand.width===256&&brand.height===256&&!brand.badge&&brand.clip.startsWith("ellipse(")&&brand.favicon.endsWith("assets/icon.svg"));
        assert.equal(brand.size,width<=700?52:56);
        assert.deepEqual(s.focus,["skynet","what-are-you-doing","quotes","made-with-ai","news"]);
        assert.deepEqual(s.sections,["focus","archive","short-news","dossier"]);
        assert.equal(s.fresh.length,5);assert.equal(new Set(s.fresh).size,5);
        assert.equal(s.promises,0);assert.equal(s.headings,1);assert.equal(s.columns,width<=700?1:width<=1000?6:5);
        if(width>700&&width<=1000){
          const grid=await evaluate(`(()=>{const g=document.querySelector(".home2-focus-grid"),box=g.getBoundingClientRect(),cards=[...g.children].map(c=>{const r=c.getBoundingClientRect();return {left:r.left,right:r.right,top:r.top,width:r.width}});return {left:box.left,right:box.right,cards}})()`);
          const c=grid.cards;
          assert.ok(c[0].top===c[1].top&&c[1].top===c[2].top&&c[3].top===c[4].top&&c[3].top>c[0].top,"tablet 3+2 rows");
          assert.ok(Math.abs(c[3].left-grid.left)<1&&Math.abs(c[4].right-grid.right)<1&&Math.abs(c[3].width-c[4].width)<1&&c[3].width>c[0].width,"tablet second row fills both halves");
        }
        if(width===390||width===768||width===1440){
          const {cssContentSize}=await call("Page.getLayoutMetrics");
          const {data}=await call("Page.captureScreenshot",{format:"png",captureBeyondViewport:true,clip:{x:0,y:0,width:cssContentSize.width,height:cssContentSize.height,scale:1}});
          await writeFile(join(output,width===390?"mobile.png":width===768?"tablet.png":"desktop.png"),Buffer.from(data,"base64"));
        }
        if(width===1440){
          const selectors=[".home-menu a:first-child",...["skynet","what-are-you-doing","quotes","made-with-ai","news"].map(key=>'.rubric-navigation a[href$="/'+key+'/"]')];
          const colors=[];
          await evaluate("window.scrollTo(0,0)");
          for(const selector of selectors){
            await call("Input.dispatchMouseEvent",{type:"mouseMoved",x:1,y:1});
            const snapshot=()=>evaluate(`(()=>{const a=document.querySelector(${JSON.stringify(selector)}),r=a.getBoundingClientRect(),s=getComputedStyle(a);const probe=document.createElement("span");probe.style.color=s.getPropertyValue("--nav-accent").trim();probe.style.backgroundColor=s.getPropertyValue("--nav-wash").trim();document.body.append(probe);const p=getComputedStyle(probe),expectedColor=p.color,expectedBg=p.backgroundColor;probe.remove();return {x:r.x+r.width/2,y:r.y+r.height/2,w:r.width,h:r.height,color:s.color,bg:s.backgroundColor,expectedColor,expectedBg,hover:a.matches(":hover"),mediaHover:matchMedia("(hover:hover)").matches,hit:a.contains(document.elementFromPoint(r.x+r.width/2,r.y+r.height/2))}})()`);
            const before=await until("menu reset "+selector,async()=>{const s=await snapshot();return !s.hover&&s.color!==s.expectedColor&&s.bg!==s.expectedBg?s:null},3000);
            assert.ok(before.hit,"navigation link is visible: "+JSON.stringify({selector,before}));
            await call("Input.dispatchMouseEvent",{type:"mouseMoved",x:before.x,y:before.y});
            await sleep(200);
            console.log("Menu hover diagnostic",selector,await snapshot());
            const after=await until("menu accent "+selector,async()=>{const s=await snapshot();return s.hover&&s.color===s.expectedColor&&s.bg===s.expectedBg?s:null},3000);
            assert.ok(after.color!==before.color&&after.bg!==before.bg&&after.w===before.w&&after.h===before.h,"subtle menu hover without reflow: "+JSON.stringify({selector,before,after}));
            colors.push(after.color);
          }
          assert.equal(new Set(colors).size,selectors.length,"distinct accent colours");
          const {data}=await call("Page.captureScreenshot",{format:"png",clip:{x:0,y:0,width:1425,height:180,scale:1}});
          await writeFile(join(output,"hover.png"),Buffer.from(data,"base64"));
        }
        console.log("PASS homepage design lab",width,s);
      }
    }
    for(const pathname of ["/articles/","/rubrics/skynet/","/topics/agents/","/entities/companies/openai/","/briefs/"]){
      const url=origin+pathname;
      await call("Page.navigate",{url});
      const state=()=>evaluate('(()=>{const rows=[...document.querySelectorAll("[data-listing-content] .archive-card,[data-listing-content] .brief-item")];const link=document.querySelector("[data-listing-next]");return {url:location.href,ready:document.readyState==="complete",count:rows.length,unique:new Set(rows.map(r=>r.id||r.getAttribute("href"))).size,href:link?.getAttribute("href"),text:link?.textContent.trim(),wired:link?.dataset.listingReady==="true"}})()');
      const initial=await until("initial 20 "+pathname,async()=>{const s=await state();return s.url===url&&s.ready&&s.wired&&s.count===20?s:null});
      assert.equal(initial.text,"Показать ещё");assert.equal(initial.href,"page-2.html");
      await evaluate('document.querySelector("[data-listing-next]").click()');
      const loaded=await until("append 20 "+pathname,async()=>{const s=await state();return s.url===url&&s.count===40?s:null});
      assert.equal(loaded.unique,40);
      if(pathname==="/rubrics/skynet/"){
        let previous=loaded;
        while(previous.href){
          await evaluate('document.querySelector("[data-listing-next]").click()');
          const n=previous.count;
          previous=await until("next or final",async()=>{const s=await state();return s.url===url&&s.count>n?s:null});
          assert.equal(previous.unique,previous.count);assert.ok(previous.count<=n+20);
        }
      }
      console.log("PASS click-driven static continuation",pathname,loaded.count);
    }
  }finally{server.closeAllConnections();await new Promise(ok=>server.close(ok))}
  console.log("PASS: all listing layouts and real network pagination");
}finally{
  ws?.close();
  chrome.kill();
  await sleep(250);
  await rm(profile,{recursive:true,force:true,maxRetries:5,retryDelay:100});
}
