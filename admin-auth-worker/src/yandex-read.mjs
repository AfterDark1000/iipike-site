// Read-only owner analytics. Separate credential and fixed repository/path.
const URL="https://api.github.com/repos/AfterDark1000/iipike-analytics/contents/reports/latest.json?ref=main";
const LIMIT=512*1024;
const metric=n=>typeof n==="number"&&Number.isFinite(n)&&n>=0;
const day=s=>typeof s==="string"&&/^\d{4}-\d{2}-\d{2}$/.test(s)&&Number.isFinite(Date.parse(s))&&new Date(s).toISOString().slice(0,10)===s;
const vector=(v,n)=>Array.isArray(v)&&v.length===n&&v.every(metric);
function check(ok){if(!ok)throw Error("invalid schema")}
function status(r){
 check(r&&["ok","error","missing_credentials"].includes(r.status));
 const out={status:r.status};
 if(r.status==="error"){
  const m=typeof r.reason==="string"&&r.reason.match(/^(?:Metrica|Webmaster): HTTP [1-5]\d\d(?: \([A-Z][A-Z0-9_]{1,63}\))?$/);
  out.reason=m?m[0]:"Ошибка источника";
 }
 return out;
}
function totals(r){
 check(r&&typeof r.sampled==="boolean"&&vector(r.totals,3));
 return {sampled:r.sampled,totals:r.totals};
}
function rows(r,n,kind){
 check(r&&typeof r.sampled==="boolean"&&typeof r.truncated==="boolean"&&Array.isArray(r.rows)&&r.rows.length<=100);
 return {sampled:r.sampled,truncated:r.truncated,rows:r.rows.map(x=>{
  check(x&&typeof x.value==="string"&&x.value.length<=2048&&vector(x.metrics,n));
  if(kind==="day")check(day(x.value));
  return {value:x.value,metrics:x.metrics};
 })};
}
function history(a){
 check(Array.isArray(a)&&a.length<=1000);
 return a.map(x=>{check(x&&typeof x.date==="string"&&day(x.date.slice(0,10))&&metric(x.value));return {date:x.date.slice(0,10),value:x.value}});
}
function dailyArchive(r,end){
 check(r&&r.method==="latest_observed_daily_row"&&day(r.start)&&r.end===end&&r.start<=r.end&&Date.parse(r.end)-Date.parse(r.start)<=729*86400000&&Array.isArray(r.rows)&&r.rows.length<=730);
 const seen=new Set();
 return {method:r.method,start:r.start,end:r.end,rows:r.rows.map(x=>{
  check(x&&day(x.value)&&x.value>=r.start&&x.value<=r.end&&!seen.has(x.value)&&vector(x.metrics,3)&&typeof x.sampled==="boolean");seen.add(x.value);
  return {value:x.value,metrics:x.metrics,sampled:x.sampled};
 })};
}
export function validateYandex(x){
 check(x?.schema_version===1&&x.site==="iipike.ru"&&x.timezone==="Asia/Yekaterinburg"&&typeof x.generated_at_utc==="string"&&Number.isFinite(Date.parse(x.generated_at_utc)));
 check(day(x.through_complete_day)&&day(x.last_7_days_from)&&day(x.last_30_days_from));
 const shift=(s,n)=>new Date(Date.parse(s)+n*86400000).toISOString().slice(0,10);
 check(shift(x.through_complete_day,-6)===x.last_7_days_from&&shift(x.through_complete_day,-29)===x.last_30_days_from);
 const metrika=status(x.metrika),webmaster=status(x.webmaster);
 if(metrika.status==="ok"){
  const m=x.metrika;
  Object.assign(metrika,{last_7_days:totals(m.last_7_days),last_30_days:totals(m.last_30_days),visits_by_day:rows(m.visits_by_day,3,"day"),traffic_sources:rows(m.traffic_sources,1),top_entry_pages:rows(m.top_entry_pages,1),top_viewed_pages:rows(m.top_viewed_pages,1)});
  // Older snapshots remain valid. An optional report must not hide core statistics.
  metrika.owner_filter=["active","inactive","unknown"].includes(m.owner_filter)?m.owner_filter:"unknown";
  try{if(m.search_engines?.status==="ok")metrika.search_engines={status:"ok",...rows(m.search_engines,1)};else if(m.search_engines?.status==="error")metrika.search_engines={status:"error"}}catch{metrika.search_engines={status:"error"}}
  try{if(m.daily_archive)metrika.daily_archive=dailyArchive(m.daily_archive,x.through_complete_day)}catch{/* keep core data */}
 }
 if(webmaster.status==="ok"){
  const w=x.webmaster;
  check(w.search_query_history&&typeof w.search_query_history==="object");
  webmaster.search_query_history=Object.fromEntries(["TOTAL_SHOWS","TOTAL_CLICKS","AVG_SHOW_POSITION"].map(k=>[k,history(w.search_query_history[k])]));
  webmaster.pages_in_search_history=history(w.pages_in_search_history);
 }
 return {schema_version:1,site:x.site,timezone:x.timezone,generated_at_utc:x.generated_at_utc,through_complete_day:x.through_complete_day,last_7_days_from:x.last_7_days_from,last_30_days_from:x.last_30_days_from,metrika,webmaster};
}
export async function readYandex(env,fetcher=(url,options)=>fetch(url,options)){
 if(!env.YANDEX_ANALYTICS_READ_TOKEN)return {status:503,error:"yandex_not_configured"};
 let stage="yandex_github_network";
 try{
  const r=await fetcher(URL,{method:"GET",redirect:"manual",signal:AbortSignal.timeout(15000),headers:{authorization:"Bearer "+env.YANDEX_ANALYTICS_READ_TOKEN,accept:"application/vnd.github+json","x-github-api-version":"2022-11-28","user-agent":"hpii-admin-yandex","cache-control":"no-cache"}});
  if(r.status>=300&&r.status<400)return {status:502,error:"yandex_github_redirect"};
  if(!r.ok)return {status:502,error:([401,403,404,429].includes(r.status)?"yandex_github_"+r.status:"yandex_github_http")};
  if(Number(r.headers.get("content-length"))>LIMIT)return {status:502,error:"yandex_too_large"};
  stage="yandex_github_read";
  const reader=r.body.getReader(),decoder=new TextDecoder();let count=0,body="";
  for(;;){const {value,done}=await reader.read();if(done)break;count+=value.byteLength;if(count>LIMIT){await reader.cancel();return {status:502,error:"yandex_too_large"}}body+=decoder.decode(value,{stream:true})}
  body+=decoder.decode();stage="yandex_data_invalid";
  let x=JSON.parse(body);
  if(x.type==="file"){
   check(x.path==="reports/latest.json"&&x.encoding==="base64"&&typeof x.content==="string");
   const raw=atob(x.content.replace(/\s/g,""));check(raw.length<=LIMIT);
   x=JSON.parse(new TextDecoder("utf-8",{fatal:true}).decode(Uint8Array.from(raw,c=>c.charCodeAt(0))));
  }
  return {status:200,data:validateYandex(x)};
 }catch{return {status:502,error:stage}}
}
