// Read-only, fixed-path access to the private Radar dashboard's data block.
const URL = "https://api.github.com/repos/AfterDark1000/hpii-radar/contents/dashboard/index.html?ref=main";
const LIMIT = 8 * 1024 * 1024;

export async function readRadar(env, fetcher=(url,options)=>fetch(url,options)) {
  if (!env.RADAR_READ_TOKEN) return {status:503,error:"radar_not_configured"};
  let stage="radar_github_network";
  try {
    const response = await fetcher(URL, {
      method:"GET", redirect:"manual", signal:AbortSignal.timeout(15000),
      headers:{authorization:"Bearer "+env.RADAR_READ_TOKEN,accept:"application/vnd.github+json",
        "x-github-api-version":"2022-11-28","user-agent":"hpii-admin-radar","cache-control":"no-cache"}
    });
    // Worker compatibility date predates redirect:error support. Never follow redirects.
    if (response.status>=300 && response.status<400) return {status:502,error:"radar_github_redirect"};
    if (!response.ok) {
      const code=({401:"radar_github_401",403:"radar_github_403",404:"radar_github_404",429:"radar_github_429"})[response.status] || "radar_github_http";
      return {status:502,error:code};
    }
    if (Number(response.headers.get("content-length"))>LIMIT)
      return {status:502,error:"radar_too_large"};
    stage="radar_github_read";
    const reader=response.body.getReader(), decoder=new TextDecoder();
    let length=0, html="";
    for (;;) {
      const {value,done}=await reader.read();
      if(done) break;
      length+=value.byteLength;
      if(length>LIMIT){await reader.cancel();return {status:502,error:"radar_too_large"}}
      html+=decoder.decode(value,{stream:true});
    }
    html+=decoder.decode();
    stage="radar_github_format";
    // Standard GitHub Contents API returns a base64 JSON envelope for small files.
    // Also accept an actual raw HTML body, but never follow a download URL.
    if (html.trimStart().startsWith("{")) {
      const file=JSON.parse(html);
      if(file.type!=="file" || file.path!=="dashboard/index.html" || file.encoding!=="base64" || typeof file.content!=="string")
        return {status:502,error:"radar_github_format"};
      const raw=atob(file.content.replace(/\s/g,""));
      if(raw.length>LIMIT)return {status:502,error:"radar_too_large"};
      html=new TextDecoder("utf-8",{fatal:true}).decode(Uint8Array.from(raw,c=>c.charCodeAt(0)));
    }
    stage="radar_data_invalid";
    const open='<script type="application/json" id="data">', close='</script>';
    const begin=html.indexOf(open), end=html.indexOf(close,begin+open.length);
    if(begin<0||end<0||html.indexOf(open,begin+open.length)!==-1)throw Error("bad data block");
    const data=JSON.parse(html.slice(begin+open.length,end));
    if(!/^\d{4}-\d{2}-\d{2}$/.test(data.end)||!data.scopes)throw Error("bad schema");
    const safe={end:data.end,scopes:{}};
    const metric=n=>typeof n==="number"&&Number.isFinite(n)&&n>=0;
    for(const scope of ["all_web","generativeAi"]){
      const records=data.scopes[scope];
      if(!records||typeof records!=="object"||Array.isArray(records))throw Error("bad scope");
      safe.scopes[scope]={};
      for(const [day,row] of Object.entries(records)){
        if(!/^\d{4}-\d{2}-\d{2}$/.test(day)||!row||typeof row!=="object")throw Error("bad day");
        const total=row.total;
        if(total!==null&&(!Array.isArray(total)||total.length!==2||!total.every(metric)))throw Error("bad total");
        const item={total};
        for(const dim of ["page","country","device"]){
          if(!Array.isArray(row[dim])||!row[dim].every(r=>Array.isArray(r)&&r.length===3&&typeof r[0]==="string"&&metric(r[1])&&metric(r[2])))throw Error("bad rows");
          item[dim]=row[dim];
        }
        safe.scopes[scope][day]=item;
      }
      if(!Object.keys(safe.scopes[scope]).length)throw Error("empty scope");
    }
    return {status:200,data:safe};
  } catch {
    return {status:502,error:stage};
  }
}
