import {axisTicks,makeCatalog} from "../editorial.mjs";
import {pageLabel,rangeSummary} from "./history.mjs";
let catalog=null;
const $=id=>document.getElementById(id),fmt=n=>n.toLocaleString("ru-RU",{maximumFractionDigits:2});
let version=0;
function el(tag,text,cls){const n=document.createElement(tag);if(text!==undefined)n.textContent=text;if(cls)n.className=cls;return n}
function section(title){const n=el("section",undefined,"data-section");n.append(el("h2",title));return n}
function svg(tag,attrs){const n=document.createElementNS("http://www.w3.org/2000/svg",tag);for(const [k,v] of Object.entries(attrs))n.setAttribute(k,v);return n}
function graph(title,days,values,color="#8bb5ed"){
 const box=el("div",undefined,"plot");box.append(el("h3",title));
 const w=520,h=220,l=48,r=12,t=16,b=35,root=svg("svg",{viewBox:"0 0 "+w+" "+h,role:"img","aria-label":title});
 const observed=values.filter(v=>v!==null);if(!observed.length){box.append(el("p","Нет строк за период","muted"));return box}
 const ticks=axisTicks(Math.max(1,...observed)),max=ticks.at(-1),x=i=>l+i*(w-l-r)/Math.max(1,days.length-1),y=v=>h-b-v*(h-t-b)/max;
 for(const v of ticks){root.append(svg("line",{x1:l,y1:y(v),x2:w-r,y2:y(v),stroke:"#354154"}));const text=svg("text",{x:l-5,y:y(v)+4,"text-anchor":"end"});text.textContent=fmt(v);root.append(text)}
 let path="",open=false;
 values.forEach((v,i)=>{if(v===null){open=false;return}path+=(open?" L":" M")+x(i)+" "+y(v);open=true;const dot=svg("circle",{cx:x(i),cy:y(v),r:2.7,fill:color}),tip=svg("title",{});tip.textContent=days[i]+": "+fmt(v);dot.append(tip);root.append(dot)});
 root.append(svg("path",{d:path,stroke:color,fill:"none","stroke-width":2}));
 for(const i of new Set([0,Math.floor((days.length-1)/2),days.length-1])){const text=svg("text",{x:x(i),y:h-10,"text-anchor":i===0?"start":i===days.length-1?"end":"middle"});text.textContent=days[i].slice(5);root.append(text)}
 box.append(root);return box
}
function dates(a,b){const out=[];for(let t=Date.parse(a);t<=Date.parse(b);t+=86400000)out.push(new Date(t).toISOString().slice(0,10));return out}
function table(parent,title,rows,labels,note){
 parent.append(el("h3",title));if(note)parent.append(el("p",note,"muted"));
 if(!rows.length){parent.append(el("p","Нет строк","muted"));return}
 const tab=el("table"),thead=el("thead"),h=el("tr");for(const label of labels)h.append(el("th",label));thead.append(h);tab.append(thead);const tbody=el("tbody");for(const row of rows){const tr=el("tr");for(const [i,v] of row.entries()){const td=el("td");if(i===0&&labels[0]==="Путь"){const label=pageLabel(v,catalog);if(label.title){const title=el(label.href?"a":"strong",label.title);if(label.href){title.href=label.href;title.target="_blank";title.rel="noopener noreferrer"}td.append(title,el("div",v,"muted"))}else td.textContent=v}else td.textContent=typeof v==="number"?fmt(v):v;tr.append(td)}tbody.append(tr)}tab.append(tbody);parent.append(tab)
}
function sourceStatus(r){return r.status==="ok"?"API вернул данные":r.status==="missing_credentials"?"Нет учётных данных":"Недоступен: "+(r.reason||"ошибка источника")}
function reportNote(r){return [r.sampled?"Семплирование: да":"Без семплирования",r.truncated?"Список ограничен":""] .filter(Boolean).join(" · ")}
function archivePanel(m,d){
 const sectionNode=section("История посещаемости · произвольный период");
 const a=m.daily_archive||{start:d.last_30_days_from,end:d.through_complete_day,rows:m.visits_by_day.rows.map(r=>({...r,sampled:m.visits_by_day.sampled}))};
 sectionNode.append(el("p",m.daily_archive?"Архив: "+a.start+" — "+a.end+" · до 730 дней. Используется последняя наблюдавшаяся строка каждого дня.":"Расширенный архив пока недоступен; доступны последние 30 дней.","muted"));
 const controls=el("div",undefined,"bar"),start=el("input"),end=el("input"),body=el("div");
 for(const input of [start,end]){input.type="date";input.min=a.start;input.max=a.end}
 start.value=d.last_30_days_from>=a.start?d.last_30_days_from:a.start;end.value=a.end;
 for(const [text,input] of [["С",start],["По",end]]){const label=el("label",text);label.append(input);controls.append(label)}
 const all=el("button","Весь архив");all.type="button";all.addEventListener("click",()=>{start.value=a.start;end.value=a.end;draw()});controls.append(all);sectionNode.append(controls,body);
 function draw(){
  body.replaceChildren();const v=rangeSummary(a,start.value,end.value);
  if(!v){body.append(el("p","Выберите допустимый период.","warn"));return}
  body.append(el("p","Дней со строками: "+v.observed+" из "+v.days.length+(v.sampled?" · есть семплированные данные":""),"muted"));
  const cards=el("div",undefined,"cards");
  for(const [name,value] of [["Визиты по доступным дням",v.visits],["Просмотры по доступным дням",v.views],["Уникальные посетители за период",null]]){const card=el("div",undefined,"card");card.append(el("p",name),el("div",value===null?"—":fmt(value),"num"));cards.append(card)}
  body.append(cards,el("p","Уникальных посетителей за произвольный период нельзя вычислить сложением дневных значений. Источники и топы ниже относятся только к последним 30 дням.","muted"));
  const plots=el("div",undefined,"plots");["Визиты","Посетители за день","Просмотры"].forEach((name,i)=>plots.append(graph(name,v.days,v.series[i])));body.append(plots)
 }
 start.addEventListener("change",draw);end.addEventListener("change",draw);draw();return sectionNode
}
function render(d){
 const out=$("results");out.replaceChildren();const age=Date.now()-Date.parse(d.generated_at_utc),stale=age>12*3600000||age< -300000;
 $("asof").textContent="Отчёт: "+new Date(d.generated_at_utc).toLocaleString("ru-RU",{timeZone:"Asia/Yekaterinburg"})+" (Усть-Катав) · период запрошен по "+d.through_complete_day;
 if(stale)out.append(el("p","Снимок устарел либо его время некорректно. Проверьте сборщик.","warn"));
 const m=d.metrika,w=d.webmaster;
 const source=section("Источники");source.append(el("p","Метрика: "+sourceStatus(m),m.status==="ok"&&!stale?"good":"warn"),el("p","Вебмастер: "+sourceStatus(w),w.status==="ok"&&!stale?"good":"warn"),el("p","Алиса AI: автоматический источник не подключён","muted"));out.append(source);
 if(m.status==="ok"){
  const s=section("Яндекс Метрика · посещаемость");
  for(const [name,r,start] of [["7 дней",m.last_7_days,d.last_7_days_from],["30 дней",m.last_30_days,d.last_30_days_from]]){
   s.append(el("h3",name+" · "+start+" — "+d.through_complete_day),el("p",reportNote(r),"muted"));const cards=el("div",undefined,"cards");["Визиты","Посетители","Просмотры"].forEach((label,i)=>{const card=el("div",undefined,"card");card.append(el("p",label),el("div",fmt(r.totals[i]),"num"));cards.append(card)});s.append(cards)
  }
  const days=dates(d.last_30_days_from,d.through_complete_day),daily=new Map(m.visits_by_day.rows.map(r=>[r.value,r.metrics])),plots=el("div",undefined,"plots");
  ["Визиты по дням","Посетители по дням","Просмотры по дням"].forEach((label,i)=>plots.append(graph(label,days,days.map(day=>daily.get(day)?.[i]??null))));s.append(plots,el("p",reportNote(m.visits_by_day)+" · отсутствующие дни не заменены нулями.","muted"));
  s.append(el("h3","Собственные визиты"),el("p",({active:"Фильтр «Не учитывать мои визиты» активен. Только распознаваемые браузеры и данные после включения.",inactive:"Фильтр собственных визитов не включён. Старые посещения отделить достоверно нельзя.",unknown:"Состояние фильтра собственных визитов неизвестно."})[m.owner_filter]||"Состояние фильтра неизвестно.","muted"));
  s.append(el("h3","Источники визитов · 30 дней"),el("p",reportNote(m.traffic_sources),"muted"));
  const total=m.last_30_days.totals[0];for(const r of m.traffic_sources.rows){const row=el("div",undefined,"traffic-row"),label=el("div",undefined,"traffic-label"),track=el("div",undefined,"traffic-track"),fill=el("div",undefined,"traffic-fill");label.append(el("span",r.value),el("strong",fmt(r.metrics[0])));fill.style.width=(total?Math.min(100,100*r.metrics[0]/total):0)+"%";track.append(fill);row.append(label,track);s.append(row)}
  if(m.search_engines?.status==="ok")table(s,"Поисковые системы · 30 дней",m.search_engines.rows.map(r=>[r.value,r.metrics[0]]),["Поисковая система","Визиты"],reportNote(m.search_engines));else s.append(el("p","Разбивка по поисковым системам пока недоступна.","muted"));
  table(s,"Страницы входа · топ-30",m.top_entry_pages.rows.map(r=>[r.value,r.metrics[0]]),["Путь","Визиты"],reportNote(m.top_entry_pages));
  table(s,"Просматриваемые страницы · топ-30",m.top_viewed_pages.rows.map(r=>[r.value,r.metrics[0]]),["Путь","Просмотры"],reportNote(m.top_viewed_pages));out.append(archivePanel(m,d),s)
 }
 const ws=section("Яндекс Вебмастер · поисковая статистика");
 if(w.status!=="ok")ws.append(el("p",sourceStatus(w),"warn"),el("p","Показы, клики и индексация не подтверждены. Ошибка не означает ноль.","muted"));
 else{
  const series=[["TOTAL_SHOWS","Показы"],["TOTAL_CLICKS","Клики"],["AVG_SHOW_POSITION","Средняя позиция"]].map(([k,label])=>[label,w.search_query_history[k]]);series.push(["Страниц в поиске",w.pages_in_search_history]);
  for(const [label,rows] of series){const sorted=[...rows].sort((a,b)=>b.date.localeCompare(a.date));table(ws,label,sorted.map(r=>[r.date,r.value]),["Дата","Значение"],sorted.length?"Последняя строка: "+sorted[0].date:"Недостаточно данных")}
 }
 out.append(ws)
}
function clear(){++version;catalog=null;$("results").replaceChildren();$("asof").textContent="Нет загруженных данных"}
async function load(){
 if(!document.documentElement.classList.contains("hpii-authorized"))return;
 clear();const v=version;$("asof").textContent="Загрузка закрытой статистики…";
 try{const r=await window.HpiiAdminAuth.fetchApi("/api/radar/yandex");if(v!==version||!document.documentElement.classList.contains("hpii-authorized"))return;render(r.data);
  try{const paths=["/news.json","/data/entity_registry.json","/data/briefs/approved.json","/data/briefs/released.json"];const inputs=await Promise.all(paths.map(async path=>{const response=await fetch(path,{cache:"no-cache"});if(!response.ok)throw Error("catalog");return response.json()}));if(v!==version||!document.documentElement.classList.contains("hpii-authorized"))return;catalog=makeCatalog(...inputs);render(r.data)}catch{/* keep raw paths and core data */}
 }
 catch(e){if(v!==version)return;$("asof").textContent="Статистика недоступна";$("results").append(el("p",({yandex_not_configured:"Не настроен отдельный токен чтения архива Метрики.",yandex_github_401:"GitHub отклонил токен чтения.",yandex_github_403:"GitHub запретил чтение.",yandex_github_404:"Архив не найден или нет доступа.",yandex_data_invalid:"Неожиданный формат отчёта."})[e.message]||"Не удалось загрузить данные. Проверьте шлюз.","warn"))}
}
$("reload").addEventListener("click",load);
window.addEventListener("hpii-admin-authorized",load);
window.addEventListener("hpii-admin-signout",clear);
new MutationObserver(()=>{if(!document.documentElement.classList.contains("hpii-authorized"))clear()}).observe(document.documentElement,{attributes:true,attributeFilter:["class"]});
if(document.documentElement.classList.contains("hpii-authorized"))load();
