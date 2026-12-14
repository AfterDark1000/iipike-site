import {articlePath,pageInfo} from "../editorial.mjs";
const sections={"/":"Главная","/index.html":"Главная (index.html)","/articles/":"Все статьи","/briefs/":"Короткие новости","/topics/":"Темы","/entities/":"Справочник","/dossier/":"Досье"};
export function pageLabel(path,catalog){
 if(typeof path!=="string"||!/^\/(?!\/)/.test(path))return {title:null,href:null};
 const p=articlePath(path),info=p?pageInfo(catalog,path):null;
 return {title:info?.title|| (Object.hasOwn(sections,path)?sections[path]:null),href:info?"https://iipike.ru"+p:null};
}
export function rangeSummary(archive,start,end){
 if(!archive||!/^\d{4}-\d{2}-\d{2}$/.test(start)||!/^\d{4}-\d{2}-\d{2}$/.test(end)||start<archive.start||end>archive.end||start>end)return null;
 const days=[];for(let t=Date.parse(start);t<=Date.parse(end);t+=86400000)days.push(new Date(t).toISOString().slice(0,10));
 if(!days.length||days.length>730)return null;
 const map=new Map(archive.rows.map(r=>[r.value,r])),observed=days.filter(d=>map.has(d));
 const total=i=>observed.length?observed.reduce((s,d)=>s+map.get(d).metrics[i],0):null;
 return {days,series:[0,1,2].map(i=>days.map(d=>map.get(d)?.metrics[i]??null)),visits:total(0),views:total(2),observed:observed.length,sampled:observed.some(d=>map.get(d).sampled),uniqueVisitors:null};
}
