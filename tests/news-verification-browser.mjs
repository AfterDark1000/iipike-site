import assert from "node:assert/strict";
import {spawn} from "node:child_process";
import {mkdtemp,readFile,rm,writeFile,mkdir} from "node:fs/promises";
import {tmpdir} from "node:os";
import {join,resolve} from "node:path";
import {createServer} from "node:http";
import {setTimeout as sleep} from "node:timers/promises";
const timestamp="2026-12-02T04:00:00Z";
const ids=["a","b","c","d","e"].map(x=>"n-"+x.repeat(16));
const pool={schema_version:1,items:ids.map((id,i)=>({id,sequence:i+1,title:"Контрольная новость "+(i+1),summary:"Описание",status:"queued",priority:"normal",added_at:timestamp,source_url:"https://example.org/"+id}))};
const routing={schema_version:1,items:ids.map((id,i)=>({pool_id:id,sequence:i+1,lane:i===4?"long":"hold",decision:i===4?"full":"manual"}))};
const evidence={url:"https://example.org/"+("long-path-".repeat(20)),finding:"Подтверждённый источник и конкретное доказательство."};
const ledger={schema_version:1,cards:Object.fromEntries(ids.slice(0,4).map((id,i)=>[id,{pool_id:id,sequence:i+1,reason:"Требуется проверка первоисточника",task:"Проверить точные даты, числа и цитаты",sent_at:null,enrolled_at:timestamp,revision:i?3:1,reservation:null,history:i===3?[{conclusion:"correction_required",revision:3,checked_at:timestamp,facts:"Установлено существование проекта.",corrections:"Прототип не является продуктом.",limitations:"Нет независимой проверки.",questions:"Дата выпуска.",duplicate:{pool_id:ids[1],sequence:2},sources:[evidence]}]:i?[{decision:i===1?"full":"manual",revision:3,checked_at:timestamp,reason:"Обоснование проверки",result:"Результат проверки",sources:[evidence]}]:[],resolutions:[]}]))};
const fixture={"site_news_pool.json":pool,"editorial_routing.json":routing,"editorial_verification.json":ledger};
const server=createServer(async(req,res)=>{
 const path=new URL(req.url,"http://localhost").pathname;
 try{
  if(path==="/admin/auth/gate.js"){
   res.setHeader("content-type","application/javascript");
   res.end('const orig=window.fetch;const fixtures='+JSON.stringify(fixture)+';window.fetch=(url,opts)=>{const name=String(url).split("?")[0].split("/").at(-1);return Object.hasOwn(fixtures,name)?Promise.resolve(Response.json(fixtures[name])):orig(url,opts)};window.HpiiAdminAuth={fetchApi:async(path,opts)=>{if(opts?.method==="POST"){window.sentVerification=JSON.parse(opts.body);return {status:"queued",request_id:window.sentVerification.request_id}}return {status:"complete",receipt:{status:"applied",applied:[2],unchanged:[],skipped:[]}}}};document.documentElement.classList.add("hpii-authorized");window.dispatchEvent(new CustomEvent("hpii-admin-authorized"));');
  }else if(["/admin/pool/","/admin/pool/app.js","/admin/pool/pool-data.mjs"].includes(path)){
   res.setHeader("content-type",path.endsWith("/")?"text/html; charset=utf-8":"application/javascript");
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
  await call("Page.navigate",{url:base+"/admin/pool/"});
  await until("pool loaded",async()=>evaluate('document.getElementById("view-verify")?.textContent==="4"'));
  await evaluate('document.querySelector("[data-view=verify]").click()');
  assert.match(await evaluate('document.getElementById("verify-summary").textContent'),/Всего: 4.*Не проверялись: 1.*Возвращены на проверку: 0.*Ожидают сортировки: 3/);
  assert.equal(await evaluate('document.querySelectorAll("#items .item").length'),4);
  assert.equal(await evaluate('document.getElementById("normal-cleanup").hidden'),true);
  await evaluate('(()=>{const f=document.getElementById("verify-filter");f.value="ready";f.dispatchEvent(new Event("change"))})()');
  assert.equal(await evaluate('document.querySelectorAll("#items .item").length'),3);
  await evaluate('document.querySelectorAll("#items details").forEach(d=>d.open=true)');
  assert.match(await evaluate('document.querySelector("#items").textContent'),/Подтверждённый источник/);
  assert.match(await evaluate('document.querySelector("#items").textContent'),/Прототип не является продуктом/);
  assert.match(await evaluate('document.querySelector("#items").textContent'),/Смысловой дубль: #2/);
  await mkdir("test-artifacts",{recursive:true});
  await writeFile("test-artifacts/verification-desktop.png",Buffer.from((await call("Page.captureScreenshot",{format:"png"})).data,"base64"));
  await call("Emulation.setDeviceMetricsOverride",{width:390,height:844,deviceScaleFactor:1,mobile:false});
  await until("mobile layout",async()=>evaluate('window.innerWidth===390&&document.documentElement.scrollWidth<=390'));
  await writeFile("test-artifacts/verification-mobile.png",Buffer.from((await call("Page.captureScreenshot",{format:"png"})).data,"base64"));
  assert.equal(await evaluate('document.querySelectorAll("#items input[type=checkbox]").length'),0);
  assert.equal(await evaluate('document.getElementById("verify-batch")'),null);
  assert.equal(await evaluate('!!window.sentVerification'),false);
  assert.doesNotMatch(await evaluate('document.querySelector("#items").textContent'),/Утвердить|Своё решение/);
  console.log("PASS: quarantine counters, old manual waiting, factual evidence, mobile width, no route approvals");
}finally{
  ws?.close();chrome.kill();server.close();
  await sleep(250);
  await rm(profile,{recursive:true,force:true,maxRetries:5,retryDelay:100});
}

