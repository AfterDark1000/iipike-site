// Pure read-only analytics; match published catalog paths, never infer entities from slugs.
const HOST="https://iipike.ru";
export function articlePath(value){
  if(typeof value!=="string"||!value)return null;
  try{
    const u=new URL(value,HOST+"/");
    if(!["http:","https:"].includes(u.protocol)||u.hostname!=="iipike.ru"||u.username||u.password||u.port||u.search||u.hash)return null;
    const m=u.pathname.match(/^\/(articles|briefs)\/([a-z0-9-]+)\/?$/);
    return m?"/"+m[1]+"/"+m[2]+"/":null;
  }catch{return null}
}
const unique=v=>[...new Set(Array.isArray(v)?v.filter(x=>typeof x==="string"&&x):[])];
export function makeCatalog(news,registry,approved,released){
  const map=new Map(),conflicts=new Set();
  const labels={companies:new Map(),products:new Map()};
  for(const kind of Object.keys(labels)){
    for(const row of registry?.[kind]||[])if(typeof row.key==="string"&&typeof row.name==="string")labels[kind].set(row.key,row.name);
  }
  function add(path,row){
    if(!path||conflicts.has(path))return;
    if(map.has(path)){map.delete(path);conflicts.add(path);return}
    map.set(path,row);
  }
  for(const row of news||[]){
    const path=articlePath(row.url);
    if(!path?.startsWith("/articles/")||typeof row.title!=="string")continue;
    add(path,{title:row.title,format:"Статья",rubric:row.rubric||"Без рубрики",companies:unique(row.companies),products:unique(row.products)});
  }
  const published=new Set((released?.items||[]).map(r=>r.slug));
  for(const row of approved?.items||[]){
    if(!published.has(row.slug)||typeof row.headline!=="string")continue;
    const path=articlePath("/briefs/"+row.slug+"/");
    if(!path?.startsWith("/briefs/"))continue;
    add(path,{title:row.headline,format:"Короткая новость",rubric:row.topic||"Без темы",companies:unique(row.companies),products:unique(row.products)});
  }
  return {map,labels};
}
export function pageInfo(catalog,url){return catalog?.map.get(articlePath(url))||null}
export function axisTicks(max){
  const step=Math.max(1,Math.ceil(max/4));
  return Array.from({length:Math.ceil(max/step)+1},(_,i)=>i*step);
}
export function editorial(data,scope,days,catalog){
  const totals=new Map(),groups={rubric:new Map(),format:new Map(),companies:new Map(),products:new Map()};
  const records=data.scopes[scope]||{},selected=new Set(days);
  function bump(map,key,i,c,url){
    const v=map.get(key)||{key,impressions:0,clicks:0,urls:new Set()};
    v.impressions+=i;v.clicks+=c;v.urls.add(url);map.set(key,v);
  }
  let siteImpressions=0,matchedImpressions=0,unmatchedImpressions=0,returnedDays=0;
  for(const day of days){
    const record=records[day];
    if(record?.total!=null){siteImpressions+=record.total[0];returnedDays++}
    for(const [url,i,c] of record?.page||[]){
      bump(totals,url,i,c,url);
      const info=pageInfo(catalog,url);
      if(!info){unmatchedImpressions+=i;continue}
      matchedImpressions+=i;
      for(const dim of Object.keys(groups)){
        const values=Array.isArray(info[dim])?info[dim]:[info[dim]];
        for(const key of values.length?values:["Без метки"])bump(groups[dim],key,i,c,url);
      }
    }
  }
  const rank=map=>[...map.values()].map(v=>({...v,urls:v.urls.size})).sort((a,b)=>b.impressions-a.impressions||b.clicks-a.clicks||a.key.localeCompare(b.key));
  const first=new Map();
  for(const day of Object.keys(data.scopes.generativeAi||{}).sort()){
    for(const [url,i] of data.scopes.generativeAi[day].page||[]){
      if(i<=0)continue;
      const key=pageInfo(catalog,url)?articlePath(url):url;
      if(!first.has(key))first.set(key,{day,url,key});
    }
  }
  const firstAI=[...first.values()].filter(v=>selected.has(v.day)).sort((a,b)=>b.day.localeCompare(a.day)||a.key.localeCompare(b.key));
  const leaders=rank(totals),top=leaders[0],signals=[];
  // Site aggregate and page breakdown may use different aggregation bases.
  const pageSum=leaders.reduce((s,v)=>s+v.impressions,0);
  if(top&&pageSum>=50&&top.impressions/pageSum>=0.6)signals.push({kind:"concentration",url:top.key,impressions:top.impressions,share:top.impressions/pageSum});
  const sorted=[...days].sort();
  for(let index=7;index<sorted.length;index++){
    const day=sorted[index],current=records[day]?.total,baseline=sorted.slice(index-7,index).map(d=>records[d]?.total);
    if(!current||baseline.some(v=>v==null))continue;
    const mean=baseline.reduce((s,v)=>s+v[0],0)/7;
    if(current[0]>=50&&current[0]>=5*Math.max(1,mean))signals.push({kind:"spike",day,impressions:current[0],baseline:mean});
  }
  return {siteImpressions,returnedDays,matchedImpressions,unmatchedImpressions,firstAI,signals,groups:Object.fromEntries(Object.entries(groups).map(([k,v])=>[k,rank(v)]))};
}
