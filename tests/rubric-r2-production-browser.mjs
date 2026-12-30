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
  let promisesFixture=null, avatarsUnavailable=false;
  const server=createServer(async(req,res)=>{
    try{
      const pathname=new URL(req.url,"http://localhost").pathname;
      if(pathname==="/assets/promises-authors/catalog.json"&&avatarsUnavailable){res.writeHead(503);res.end();return;}
      if(pathname==="/data/promises_registry.json"&&promisesFixture!==null){
        res.writeHead(promisesFixture.status,{"Content-Type":"application/json; charset=utf-8"});
        res.end(JSON.stringify(promisesFixture.data));return;
      }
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
    async function preview(name){
      const dir=process.env.PROMISES_PREVIEW_DIR;
      if(!dir)return;
      await mkdir(dir,{recursive:true});
      const {cssContentSize}=await call("Page.getLayoutMetrics");
      const {data}=await call("Page.captureScreenshot",{format:"png",captureBeyondViewport:true,
        clip:{x:0,y:0,width:cssContentSize.width,height:cssContentSize.height,scale:1}});
      await writeFile(join(dir,name+".png"),Buffer.from(data,"base64"));
    }
    const avatars=JSON.parse(await readFile("assets/promises-authors/catalog.json","utf8"));
    for(const [key,p] of Object.entries(avatars)){
      assert.match(key,/^[a-z0-9]+(?:-[a-z0-9]+)*$/);
      assert.equal(p.path,"assets/promises-authors/"+key+".webp");
      const file=await readFile(p.path);
      assert.ok(file.byteLength<=20*1024&&file.toString("ascii",8,12)==="WEBP");
      assert.ok(p.credit&&p.license&&p.changes&&p.source_url.startsWith("https://")&&p.license_url.startsWith("https://"));
    }
    async function checkAvatars(selector,expected){
      const actual=await evaluate(`(async()=>{const nodes=[...document.querySelectorAll(${JSON.stringify(selector)})];await Promise.all(nodes.map(async img=>{img.loading="eager";try{await img.decode()}catch{}}));return nodes.map(img=>({path:new URL(img.src).pathname,width:img.naturalWidth,height:img.naturalHeight})).sort((a,b)=>a.path.localeCompare(b.path))})()`);
      assert.deepEqual(actual,expected.map(key=>({path:"/"+avatars[key].path,width:160,height:160})).sort((a,b)=>a.path.localeCompare(b.path)));
    }
    for(const width of [320,390,760,900,1440]){
      await call("Emulation.setDeviceMetricsOverride",{width,height:844,deviceScaleFactor:1,mobile:false});
      const url=origin+"/promises/";
      await call("Page.navigate",{url});
      const state=await until("promises loaded "+width,async()=>{
        const s=await evaluate('(()=>({url:location.href,width:innerWidth,count:document.querySelectorAll(".promises-entry").length,columns:getComputedStyle(document.querySelector(".promises-grid")||document.body).gridTemplateColumns.split(" ").length,overflow:document.documentElement.scrollWidth>innerWidth,groups:[...document.querySelectorAll(".promises-section>h2")].map(e=>e.textContent),status:[...document.querySelectorAll(".promises-status")].map(e=>e.textContent),links:[...document.querySelectorAll(".promises-entry a")].every(a=>["http:","https:"].includes(a.protocol))}))()');
        return s.url===url&&s.width===width&&s.count>0?s:null;
      });
      const registry=JSON.parse(await readFile("data/promises_registry.json","utf8"));
      assert.equal(state.count,registry.entries.length);
      assert.ok(!state.overflow&&state.links,"promises readable and safe");
      assert.equal(state.columns,width<=760?1:2);
      const names={"Илон Маск":"elon-musk","Джек Кларк":"jack-clark"};
      const avatarKeys=registry.entries.map(e=>e.id==="p-20261227-xu-claude-2027-experiment"?"model-claude":e.track==="neurooracle"?(e.oracle?.model_id?"model-"+e.oracle.model_id:/^Claude(?:\s|$)/i.test(e.oracle?.model||"")?"model-claude":""):names[e.author?.name]||e.author?.id).filter(k=>Object.hasOwn(avatars,k));
      await checkAvatars(".promises-entry .promises-avatar img",avatarKeys);
      assert.equal(await evaluate('document.querySelectorAll(".promises-entry .promises-photo-credit").length'),avatarKeys.length);
      if(width===390||width===1440)await preview(width===390?"mobile":"desktop");
      if(registry.entries.some(x=>x.record_type==="candidate"))assert.ok(state.groups.includes("На проверке")&&state.status.includes("На проверке"));
      if(registry.entries.some(x=>x.record_type==="retrospective_statement"))assert.ok(state.groups.includes("Громкие заявления")&&state.status.includes("Заявление, не прогноз"));
    }
    const realRegistry=JSON.parse(await readFile("data/promises_registry.json","utf8"));
    const humanRows=realRegistry.entries.filter(e=>e.track!=="neurooracle"&&e.id!=="p-20261227-xu-claude-2027-experiment");
    const firstAuthor=await evaluate('document.querySelector("#promises-author-filter").options[1]?.value');
    if(firstAuthor){
      const selectedName=await evaluate('(()=>{const s=document.querySelector("#promises-author-filter");s.selectedIndex=1;s.dispatchEvent(new Event("change",{bubbles:true}));return s.selectedOptions[0].textContent})()');
      const expected=humanRows.filter(e=>e.author.name===selectedName).length;
      assert.equal(await evaluate('document.querySelectorAll(".promises-section:not(#neurooracle) .promises-entry").length'),expected);
      await evaluate('(()=>{const s=document.querySelector("#promises-status-filter");s.value="unknown";s.dispatchEvent(new Event("change",{bubbles:true}));})()');
      if(!humanRows.some(e=>e.author.name===selectedName&&!e.assessment?.status&&!["candidate","retrospective_statement"].includes(e.record_type)))
        assert.ok(await evaluate('!!document.querySelector(".promises-empty")'));
      await evaluate('document.querySelector("#promises-reset").click()');
      assert.equal(await evaluate('document.querySelectorAll(".promises-section:not(#neurooracle) .promises-entry").length'),humanRows.length);
      const year=await evaluate('(()=>{const s=document.querySelector("#promises-year-filter");s.selectedIndex=1;s.dispatchEvent(new Event("change",{bubbles:true}));return s.value})()');
      assert.equal(await evaluate('document.querySelectorAll(".promises-section:not(#neurooracle) .promises-entry").length'),humanRows.filter(e=>e.statement_date.startsWith(year)).length);
      await evaluate('document.querySelector("#promises-reset").click()');
      const detail=await evaluate('(()=>{const d=document.querySelector(".promises-entry details");const before=d.open;d.querySelector("summary").click();return {before,after:d.open,history:d.textContent.includes("История")}})()');
      assert.deepEqual(detail,{before:false,after:true,history:true});
      await preview("details");
      await evaluate('document.querySelector("#promises-author-filter").selectedIndex=1;document.querySelector("#promises-author-filter").dispatchEvent(new Event("change",{bubbles:true}));');
      await preview("filtered");
      await evaluate('document.querySelector("#promises-reset").click()');
      const profile=await evaluate('document.querySelector(".promises-name a").href');
      await call("Page.navigate",{url:profile});
      const profileState=await until("author profile",()=>evaluate('(()=>{const s=document.querySelector(".promises-profile");return s?{name:document.querySelector("#promises-title").textContent,count:document.querySelectorAll(".promises-entry").length,stats:[...s.querySelectorAll(".promises-stats dd")].map(x=>Number(x.textContent)),oracle:!!document.querySelector("#neurooracle")}:null})()'));
      const ownRows=humanRows.filter(e=>e.author.name===profileState.name);
      assert.equal(profileState.count,ownRows.length);
      assert.equal(profileState.stats.reduce((a,b)=>a+b,0),ownRows.filter(e=>["forecast","promise","goal"].includes(e.record_type)&&e.assessment?.mode==="numeric"&&e.assessment?.criterion&&["direct_verified","mirror_verified"].includes(e.source?.access)&&["waiting","fulfilled","partial","missed","fulfilled_late","unverifiable"].includes(e.assessment.status)).length);
      assert.equal(profileState.oracle,false);
      await preview("profile");
      await call("Page.navigate",{url:origin+"/promises/authors/"});
      await until("authors catalogue",()=>evaluate('location.pathname.endsWith("/authors/")&&!!document.querySelector(".promises-person")'));
      assert.equal(await evaluate('document.querySelectorAll(".promises-person").length'),new Set(humanRows.map(e=>e.author.id||e.author.name)).size);
      const catalogKeys=await evaluate('Array.from(document.querySelectorAll(".promises-person h2 a"),a=>new URL(a.href).searchParams.get("id"))');
      await checkAvatars(".promises-person .promises-avatar img",catalogKeys.filter(k=>Object.hasOwn(avatars,k)));
      assert.equal(await evaluate('document.querySelectorAll(".promises-person .promises-photo-credit").length'),catalogKeys.filter(k=>Object.hasOwn(avatars,k)).length);
      await preview("catalogue");
      for(const key of ["elon-musk","jack-clark"].filter(k=>catalogKeys.includes(k))){
        const url=origin+"/promises/authors/?id="+key;
        await call("Page.navigate",{url});
        await until("avatar profile "+key,()=>evaluate(`location.href===${JSON.stringify(url)}&&!!document.querySelector(".promises-profile")`));
        await checkAvatars(".promises-profile .promises-avatar img",[key]);
        assert.equal(await evaluate('document.querySelectorAll(".promises-profile .promises-photo-credit a").length'),2);
      }
    }
    avatarsUnavailable=true;
    await call("Page.navigate",{url:origin+"/promises/?avatars=unavailable"});
    await until("optional avatars unavailable",()=>evaluate('location.search==="?avatars=unavailable"&&!!document.querySelector(".promises-entry")'));
    assert.equal(await evaluate('document.querySelectorAll(".promises-avatar img").length'),0);
    assert.equal(await evaluate('document.querySelectorAll(".promises-avatar.placeholder").length'),realRegistry.entries.length);
    avatarsUnavailable=false;
    const statusLabels=["Ждём","Сбылось","Частично","Не сбылось","Сбылось позже","Непроверяемо"];
    promisesFixture={status:200,data:{schema_version:1,entries:["waiting","fulfilled","partial","missed","fulfilled_late","unverifiable"].map((status,i)=>({
      id:"fixture-"+i,record_type:i===0?"promise":i===1?"goal":"forecast",title:i===0?"<img src=x onerror=alert(1)>":"Test "+i,
      statement_date:"2026-12-01",quote:null,source:{access:"direct_verified",original_url:"javascript:alert(1)",evidence_urls:["data:text/html,unsafe","https://example.org/evidence"]},
      assessment:{status,mode:"numeric",criterion:"Objective test"},history:[{on:"2026-12-02",note:"Preserved history",evidence_urls:["https://example.org/history"]}]
    }))}};
    await call("Page.navigate",{url:origin+"/promises/?fixture=1"});
    const fixtureState=await until("promises fixture",()=>evaluate('(()=>{const rows=[...document.querySelectorAll(".promises-entry")];return rows.length===6?{statuses:rows.map(e=>e.querySelector(".promises-status").textContent),title:rows[0].querySelector("h3").textContent,types:rows.map(e=>e.querySelector(".promises-type").textContent),images:rows[0].querySelectorAll("img").length,links:[...rows[0].querySelectorAll("a")].map(a=>a.href),history:rows[0].textContent.includes("Preserved history")}:null})()'));
    assert.deepEqual(fixtureState.statuses,statusLabels);
    assert.deepEqual(fixtureState.types,["Обещание","Цель","Прогноз","Прогноз","Прогноз","Прогноз"]);
    assert.equal(fixtureState.title,"<img src=x onerror=alert(1)>");
    assert.equal(fixtureState.images,0);assert.deepEqual(fixtureState.links,["https://example.org/evidence","https://example.org/history"]);assert.ok(fixtureState.history);
    promisesFixture={status:200,data:{schema_version:1,entries:[]}};
    await call("Page.navigate",{url:origin+"/promises/?fixture=empty"});
    await until("empty promises registry",()=>evaluate('location.search==="?fixture=empty"&&document.querySelector("#promises-message")?.textContent==="В книге пока нет записей."'));
    promisesFixture={status:503,data:{}};
    await call("Page.navigate",{url:origin+"/promises/?fixture=error"});
    await until("failed promises load",()=>evaluate('location.search==="?fixture=error"&&document.querySelector("#promises-message")?.textContent.startsWith("Не удалось загрузить")'));
    promisesFixture=null;
    const quotes=origin+"/rubrics/quotes/";
    await call("Page.navigate",{url:quotes});
    await until("quotes promises link",()=>evaluate('location.href.endsWith("/rubrics/quotes/")&&!!document.querySelector("main a[href=\\"../../promises/\\"]")'));
    console.log("PASS promises registry and rubric link");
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
