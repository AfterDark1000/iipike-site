// Advice only. No automated edits, intake or publication decisions.
import {articlePath,pageInfo,editorial} from "./editorial.mjs";
const RUBRICS={news:"Новости ИИ",skynet:"Скайнет просыпается",quotes:"Громко сказано","made-with-ai":"Сделано с ИИ","what-are-you-doing":"ИИ, ты чего творишь?"};
export const rubricLabel=key=>Object.hasOwn(RUBRICS,key)?RUBRICS[key]:key;
export function publicationLink(url,catalog){
 const path=articlePath(url);
 return path&&pageInfo(catalog,url)?"https://iipike.ru"+path:null;
}
export function leaderFree(data,scope,days,catalog){
 const v=editorial(data,scope,days,catalog),signal=v.signals.find(s=>s.kind==="concentration");
 if(!signal)return null;
 const key=articlePath(signal.url)||signal.url;
 const rows=days.map(day=>{
  const page=data.scopes[scope][day]?.page||[];
  if(!page.length)return {day,all:null,without:null};
  return {day,all:page.reduce((s,r)=>s+r[1],0),without:page.reduce((s,r)=>s+((articlePath(r[0])||r[0])===key?0:r[1]),0)};
 });
 return {url:signal.url,title:pageInfo(catalog,signal.url)?.title||signal.url,rows};
}
export function recommendations(data,days,catalog){
 const result={schema_version:1,period:{start:days[0],end:days.at(-1)},data_through:data.end,mode:"advice_only",scope_notes:"all_web includes generativeAi; page sums and tags overlap; missing rows are not zero; thresholds are pilot heuristics",signals:[],tag_review:[],themes:[],first_ai:[]};
 for(const scope of ["all_web","generativeAi"]){
  const v=editorial(data,scope,days,catalog),excluded=leaderFree(data,scope,days,catalog);
  result.signals.push(...v.signals.map(s=>({...s,scope})));
  if(scope==="generativeAi")result.first_ai=v.firstAI.map(r=>({...r,title:pageInfo(catalog,r.url)?.title||r.url}));
  const pages=new Map();
  for(const day of days)for(const [url,i,c] of data.scopes[scope][day]?.page||[]){
   const info=pageInfo(catalog,url),path=articlePath(url);
   if(!info||!path||i<=0)continue;
   const p=pages.get(path)||{path,title:info.title,info,impressions:0,clicks:0,days:new Set()};
   p.impressions+=i;p.clicks+=c;p.days.add(day);pages.set(path,p);
  }
  for(const p of pages.values()){
   const missing=["companies","products"].filter(k=>!p.info[k].length);
   if(missing.length&&p.impressions>=5)result.tag_review.push({scope,path:p.path,title:p.title,impressions:p.impressions,missing,action:"review_only; empty tags may be legitimate"});
  }
  const groups=new Map();
  for(const p of pages.values()){
   if(excluded&&p.path===articlePath(excluded.url))continue;
   for(const kind of ["rubric","companies","products"]){
    const keys=Array.isArray(p.info[kind])?p.info[kind]:[p.info[kind]];
    for(const key of keys){
     const id=kind+":"+key,g=groups.get(id)||{scope,kind,key,label:kind==="rubric"?rubricLabel(key):catalog?.labels[kind]?.get(key)||key,impressions:0,clicks:0,evidence:[]};
     g.impressions+=p.impressions;g.clicks+=p.clicks;g.evidence.push({path:p.path,title:p.title,impressions:p.impressions,clicks:p.clicks,days:p.days.size});groups.set(id,g);
    }
   }
  }
  for(const g of groups.values()){
   const enough=scope==="all_web"?g.impressions>=20&&g.clicks>=2:g.impressions>=6&&g.evidence.filter(p=>p.impressions>=2).length>=2;
   if(g.evidence.length<2||!enough)continue;
   g.evidence.sort((a,b)=>b.impressions-a.impressions);
   result.themes.push({...g,action:"research_candidate",confidence:"exploratory",excluded_leader:excluded?.url||null});
  }
 }
 result.tag_review.sort((a,b)=>b.impressions-a.impressions||a.path.localeCompare(b.path));
 result.themes.sort((a,b)=>b.impressions-a.impressions||a.key.localeCompare(b.key));
 return result;
}
