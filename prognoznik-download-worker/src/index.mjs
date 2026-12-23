// Aggregate download requests only. Never forward or store visitor identifiers.
const BASE = "https://iipike.ru/tools/prognoznik/";
const RELEASES = Object.freeze({
  "/download/chromium/0.5.21": {platform:"chromium",version:"0.5.21",file:"prognoznik-hpii-0.5.21-release.zip"},
  "/download/chromium/0.4.12": {platform:"chromium",version:"0.4.12",file:"prognoznik-hpii-0.4.12-release.zip"},
  "/download/firefox/0.4.12": {platform:"firefox",version:"0.4.12",file:"prognoznik-hpii-0.4.12-firefox-release.zip"}
});
const headers = {"Cache-Control":"no-store","Referrer-Policy":"no-referrer","X-Content-Type-Options":"nosniff"};
const json = (body,status=200) => new Response(JSON.stringify(body),{status,headers:{...headers,"Content-Type":"application/json; charset=utf-8"}});
export function eligible(req) {
  if(req.method !== "GET" || req.headers.has("range")) return false;
  const purpose = [req.headers.get("purpose"),req.headers.get("sec-purpose"),req.headers.get("x-purpose")].join(" ");
  if(/prefetch|prerender|preview/i.test(purpose)) return false;
  const ua = req.headers.get("user-agent") || "";
  if(!ua || /bot\b|crawler|spider|slurp|preview|curl\b|wget\b|python-requests|headless/i.test(ua)) return false;
  if(req.cf?.botManagement?.verifiedBot === true) return false;
  return true;
}
export function localDay(now=new Date()) {
  // Ust-Katav: UTC+05:00, consistent with the editorial day.
  return new Date(now.getTime()+5*60*60*1000).toISOString().slice(0,10);
}
async function internal(env,path,body) {
  const stub=env.DOWNLOADS.get(env.DOWNLOADS.idFromName("prognoznik-v1"));
  const r=await stub.fetch("https://counter.internal"+path,body?{method:"POST",body:JSON.stringify(body),headers:{"Content-Type":"application/json"}}:{method:"GET"});
  if(!r.ok) throw new Error("aggregate unavailable");
  return r.json();
}
export default {
  async fetch(req,env,ctx) {
    const url=new URL(req.url);
    if(url.pathname==="/health" && req.method==="GET") return json({ok:true,service:"prognoznik-download-counter"});
    const release=Object.hasOwn(RELEASES,url.pathname)?RELEASES[url.pathname]:null;
    if(release) {
      if(req.method!=="GET" && req.method!=="HEAD") return json({error:"method_not_allowed"},405);
      if(eligible(req)) {
        // A failed write must not prevent a download. No client headers forwarded.
        ctx.waitUntil(internal(env,"/increment",{day:localDay(),platform:release.platform,version:release.version}).catch(()=>{}));
      }
      return new Response(null,{status:302,headers:{...headers,Location:BASE+release.file}});
    }
    if(url.pathname==="/stats" && req.method==="GET") {
      if(!env.STATS_TOKEN || req.headers.get("Authorization")!=="Bearer "+env.STATS_TOKEN) return json({error:"not_found"},404);
      try {return json(await internal(env,"/stats"));} catch {return json({error:"unavailable"},503);}
    }
    if(url.pathname==="/count" && req.method==="GET") {
      if(env.PUBLIC_COUNT!=="true") return json({visible:false});
      try {
        const {total}=await internal(env,"/total");
        return json(total>=100?{visible:true,total,metric:"download_requests"}:{visible:false});
      } catch {return json({visible:false},503);}
    }
    return json({error:"not_found"},404);
  }
};
export class DownloadAggregate {
  constructor(state) {
    this.sql=state.storage.sql;
    this.sql.exec("CREATE TABLE IF NOT EXISTS downloads (day TEXT NOT NULL, platform TEXT NOT NULL, version TEXT NOT NULL, n INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (day, platform, version))");
  }
  async fetch(req) {
    const path=new URL(req.url).pathname;
    if(path==="/increment" && req.method==="POST") {
      const {day,platform,version}=await req.json();
      if(!/^\d{4}-\d{2}-\d{2}$/.test(day)||!Object.values(RELEASES).some(r=>r.platform===platform&&r.version===version)) return json({error:"invalid"},400);
      this.sql.exec("INSERT INTO downloads(day,platform,version,n) VALUES(?,?,?,1) ON CONFLICT(day,platform,version) DO UPDATE SET n=n+1",day,platform,version);
      return json({ok:true});
    }
    if(req.method==="GET" && (path==="/stats" || path==="/total")) {
      const total=this.sql.exec("SELECT COALESCE(SUM(n),0) AS total FROM downloads").toArray()[0].total;
      if(path==="/total") return json({total});
      const rows=this.sql.exec("SELECT day,platform,version,n AS requests FROM downloads ORDER BY day DESC,platform,version").toArray();
      return json({total,metric:"download_requests",timezone:"UTC+05:00",rows});
    }
    return json({error:"not_found"},404);
  }
}
