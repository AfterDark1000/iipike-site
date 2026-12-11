import {readFile,writeFile} from "node:fs/promises";
import {resolve} from "node:path";
import {makeCatalog} from "./editorial.mjs";
import {recommendations} from "./advice.mjs";

export function reportFromInputs(data,news,registry,approved,released){
 if(!/^\d{4}-\d{2}-\d{2}$/.test(data?.end)||!data.scopes?.all_web||!data.scopes?.generativeAi)throw Error("Invalid Radar payload");
 if(!Array.isArray(news)||!Array.isArray(registry?.companies)||!Array.isArray(registry?.products)||!Array.isArray(approved?.items)||!Array.isArray(released?.items))throw Error("Invalid published catalog");
 const catalog=makeCatalog(news,registry,approved,released);
 if(!catalog.map.size)throw Error("Empty published catalog");
 const days=[];
 for(let n=27;n>=0;n--){const d=new Date(data.end+"T00:00:00Z");d.setUTCDate(d.getUTCDate()-n);days.push(d.toISOString().slice(0,10))}
 const report=recommendations(data,days,catalog);
 report.catalog_materials=catalog.map.size;
 report.coverage=Object.fromEntries(["all_web","generativeAi"].map(scope=>[scope,{days_requested:days.length,days_with_total:days.filter(day=>data.scopes[scope][day]?.total!=null).length}]));
 return report;
}
export function extractPayload(html){
 const marker='<script type="application/json" id="data">',start=html.indexOf(marker),end=html.indexOf("</script>",start+marker.length);
 if(start<0||end<0||html.indexOf(marker,start+marker.length)>=0)throw Error("Invalid dashboard payload block");
 return JSON.parse(html.slice(start+marker.length,end));
}
async function main(){
 const [dashboard,site,output]=process.argv.slice(2);
 if(!dashboard||!site||!output)throw Error("Usage: node build-report.mjs dashboard/index.html SITE_ROOT OUTPUT.json");
 const data=extractPayload(await readFile(dashboard,"utf8"));
 const files=["news.json","data/entity_registry.json","data/briefs/approved.json","data/briefs/released.json"];
 const inputs=await Promise.all(files.map(async name=>JSON.parse(await readFile(resolve(site,name),"utf8"))));
 await writeFile(output,JSON.stringify(reportFromInputs(data,...inputs),null,2)+"\n",{mode:0o600});
}
if(process.argv[1]&&new URL(import.meta.url).pathname===resolve(process.argv[1]))main().catch(()=>{console.error("Radar report generation failed");process.exitCode=1});
