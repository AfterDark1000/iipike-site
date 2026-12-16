// Read-only server-side proxy. The browser never receives the upstream token.
const URL_STATS="https://hpii-prognoznik-downloads.svuktablet.workers.dev/stats";
const bad=(status,error)=>({status,error});
export async function readPrognoznik(env){
  if(typeof env.PROGNOZNIK_PROD_STATS_TOKEN!=="string"||!env.PROGNOZNIK_PROD_STATS_TOKEN)return bad(503,"prognoznik_not_configured");
  try{
    const r=await fetch(URL_STATS,{method:"GET",redirect:"manual",signal:AbortSignal.timeout(8000),headers:{
      Authorization:"Bearer "+env.PROGNOZNIK_PROD_STATS_TOKEN,Accept:"application/json","Cache-Control":"no-cache","User-Agent":"HPII-Admin-Stats/1.0"
    }});
    if(r.status!==200)return bad(502,"prognoznik_upstream");
    const raw=await r.text();
    if(raw.length>2000000)return bad(502,"prognoznik_invalid");
    const d=JSON.parse(raw);
    if(d.metric!=="download_requests"||d.timezone!=="UTC+05:00"||!Number.isSafeInteger(d.total)||d.total<0||!Array.isArray(d.rows))return bad(502,"prognoznik_invalid");
    const rows=[],seen=new Set();let sum=0;
    for(const row of d.rows){
      if(!row||typeof row.day!=="string"||!/^\d{4}-\d{2}-\d{2}$/.test(row.day)||!["chromium","firefox"].includes(row.platform)||typeof row.version!=="string"||!/^\d+\.\d+\.\d+$/.test(row.version)||!Number.isSafeInteger(row.requests)||row.requests<1)return bad(502,"prognoznik_invalid");
      const key=[row.day,row.platform,row.version].join("/");
      if(seen.has(key))return bad(502,"prognoznik_invalid");
      seen.add(key);sum+=row.requests;
      if(!Number.isSafeInteger(sum))return bad(502,"prognoznik_invalid");
      rows.push({day:row.day,platform:row.platform,version:row.version,requests:row.requests});
    }
    if(sum!==d.total)return bad(502,"prognoznik_invalid");
    return {status:200,data:{metric:"download_requests",timezone:"UTC+05:00",total:d.total,rows}};
  }catch{return bad(502,"prognoznik_unavailable")}
}
