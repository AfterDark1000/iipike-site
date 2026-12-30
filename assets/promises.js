(() => {
  "use strict";
  const root = document.getElementById("promises-entries");
  const message = document.getElementById("promises-message");
  if (!root || !message) return;
  const bookURL = new URL(document.body.dataset.promisesView === "authors" ? "../" : "./", location.href);
  const authorsURL = new URL("authors/", bookURL);
  const registryURL = new URL("../data/promises_registry.json", bookURL);
  const avatarCatalogURL = new URL("../assets/promises-authors/catalog.json", bookURL);
  let avatarCatalog = Object.create(null);
  const profilePage = document.body.dataset.promisesView === "authors";
  const statuses = Object.freeze({waiting:"Ждём",fulfilled:"Сбылось",partial:"Частично",missed:"Не сбылось",fulfilled_late:"Сбылось позже",unverifiable:"Непроверяемо"});
  const kinds = Object.freeze({forecast:"Прогноз",promise:"Обещание",goal:"Цель",candidate:"Кандидат",retrospective_statement:"Ретроспектива"});
  const accessLabels = Object.freeze({direct_verified:"Источник подтверждён",mirror_verified:"Сверено по архивной копии",official_context_only:"Подтверждён только контекст"});
  // Explicit identity aliases for existing v1 records. New records should supply author.id.
  const legacyIds = new Map([["Илон Маск","elon-musk"],["Чжан Сивэй (张熙伟)","zhang-xiwei"],["Алан Д. Томпсон","alan-d-thompson"],["Solar 4RAYS","solar-4rays"],["Джек Кларк","jack-clark"]]);
  // This single existing candidate was explicitly routed to the Neurooracle by the editor.
  const legacyOracle = new Set(["p-20261227-xu-claude-2027-experiment"]);
  const string = value => typeof value === "string" ? value.trim() : "";
  const dates = new Intl.DateTimeFormat("ru-RU",{day:"numeric",month:"long",year:"numeric",timeZone:"UTC"});
  function date(value) {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(string(value))) return "";
    const d = new Date(value+"T00:00:00Z");
    return Number.isFinite(+d) && d.toISOString().slice(0,10)===value ? dates.format(d) : "";
  }
  function el(tag, value, cls) {
    const node=document.createElement(tag);
    if(cls)node.className=cls;
    if(string(value))node.textContent=value;
    return node;
  }
  function add(parent,tag,value,cls) { if(string(value))parent.append(el(tag,value,cls)); }
  function link(url,label) { const a=el("a",label);a.href=url;return a; }
  function safeLink(value,label) {
    try {
      const url=new URL(string(value));
      if(!["https:","http:"].includes(url.protocol)||url.username||url.password)return null;
      const a=link(url.href,label||url.hostname);a.rel="noopener noreferrer";return a;
    } catch {return null;}
  }
  function links(parent,values) {
    if(!Array.isArray(values))return;
    const list=el("ul");
    for(const value of new Set(values)){
      const a=safeLink(value,string(value));
      if(a){const li=el("li");li.append(a);list.append(li);}
    }
    if(list.childElementCount)parent.append(list);
  }
  function field(dl,label,value) {
    if(string(value))dl.append(el("dt",label),el("dd",value));
  }
  function oracle(entry) { return entry.track==="neurooracle"||legacyOracle.has(entry.id); }
  function authorKey(entry) {
    const name=string(entry.author?.name).normalize("NFC");
    const id=string(entry.author?.id);
    return legacyIds.get(name)||(/^[a-z0-9]+(?:-[a-z0-9]+)*$/.test(id)?id:name?"name:"+name:"");
  }
  function profileURL(id) {
    const url=new URL(authorsURL);url.searchParams.set("id",id);return url.href;
  }
  function statusKey(entry) {
    if(entry.record_type==="candidate")return "candidate";
    if(entry.record_type==="retrospective_statement")return "retrospective";
    return Object.hasOwn(statuses,entry.assessment?.status)?entry.assessment.status:"unknown";
  }
  function statusLabel(key) {
    return statuses[key]||({candidate:"На проверке",retrospective:"Заявление, не прогноз",unknown:"Статус не указан"})[key];
  }
  function objective(e) {
    return !oracle(e)&&["forecast","promise","goal"].includes(e.record_type)&&e.assessment?.mode==="numeric"&&!!string(e.assessment?.criterion)&&["direct_verified","mirror_verified"].includes(e.source?.access);
  }
  function observation(e) {
    return ["forecast","promise","goal"].includes(e.record_type)&&!objective(e)&&!oracle(e);
  }
  function statedHorizon(h={}) {
    const raw=string(h?.as_stated);
    if(string(h?.as_stated_ru))return h.as_stated_ru;
    if(raw==="within ~30 days")return "Примерно в течение 30 дней";
    const year=raw.match(/^(?:in )?(\d{4})$/i);
    if(year)return "В "+year[1]+" году";
    return raw||"Не указан";
  }
  function avatarKey(entry) {
    if(!oracle(entry))return authorKey(entry);
    const model=string(entry.oracle?.model_id);
    if(/^[a-z0-9]+(?:-[a-z0-9]+)*$/.test(model))return "model-"+model;
    return legacyOracle.has(entry.id)||/^Claude(?:\s|$)/i.test(string(entry.oracle?.model))?"model-claude":"";
  }
  function photo(key) {
    const p=Object.hasOwn(avatarCatalog,key)?avatarCatalog[key]:null;
    if(!p||p.path!=="assets/promises-authors/"+key+".webp"||
       !/^[a-z0-9]+(?:-[a-z0-9]+)*$/.test(key)||
       !string(p.credit)||!string(p.license)||!string(p.changes)||
       !safeLink(p.source_url)||!safeLink(p.license_url))return null;
    return p;
  }
  function avatar(key) {
    const box=el("span",null,"promises-avatar"), p=photo(key);
    if(p){
      const img=el("img");img.alt="";img.loading="lazy";img.width=160;img.height=160;
      img.src=new URL("../"+p.path,bookURL).href;
      box.append(img);box.title=p.credit+" · "+p.license;
      img.addEventListener("error",()=>{box.replaceChildren();box.classList.add("placeholder");},{once:true});
    }else box.classList.add("placeholder");
    box.setAttribute("aria-hidden","true");
    return box;
  }
  function credit(parent,key) {
    const p=photo(key);if(!p)return;
    const line=el("p",null,"promises-small promises-photo-credit");
    line.append("Изображение: "+p.credit+" · ",safeLink(p.source_url,"Источник")," · ",
      safeLink(p.license_url,p.license)," · "+p.changes);
    parent.append(line);
  }
  async function loadAvatars() {
    try {
      const response=await fetch(avatarCatalogURL,{cache:"no-cache"});
      if(!response.ok)return;
      const catalog=await response.json();
      if(catalog&&typeof catalog==="object"&&!Array.isArray(catalog))avatarCatalog=catalog;
    }catch{} // The book remains usable when the optional image catalog is unavailable.
  }
  function card(entry, inProfile=false) {
    const {author={},source={},horizon={},assessment={},quote,history}=entry;
    const candidate=entry.record_type==="candidate", retrospective=entry.record_type==="retrospective_statement", isOracle=oracle(entry);
    const article=el("article",null,"promises-entry");
    article.id=entry.id;
    const head=el("div",null,"promises-entry-head"), identity=el("div",null,"promises-identity"), name=el("div",null,"promises-name");
    const id=authorKey(entry);
    if(id&&!isOracle&&!inProfile)name.append(link(profileURL(id),author.name));
    else add(name,"strong",author?.name||"Автор не указан");
    add(name,"span",date(entry.statement_date),"promises-date");
    identity.append(avatar(avatarKey(entry)),name);head.append(identity);
    article.append(head);
    add(article,"p",author?.role,"promises-role");
    article.append(el("h3",entry.title));
    if(candidate)add(article,"p","Точная формулировка пока не подтверждена.","promises-small");
    else if(string(quote?.text)) article.append(el("blockquote",string(quote.translation_ru)||quote.text));
    else add(article,"p","Точная цитата отсутствует.","promises-small");
    const chips=el("div",null,"promises-chips");
    const status=statusKey(entry);
    chips.append(el("span",isOracle?"Нейрооракул":kinds[entry.record_type],"promises-type"),
      el("span",statusLabel(status),"promises-status promises-status-"+status));
    if(observation(entry))chips.append(el("span","Наблюдение · без зачёта","promises-type"));
    article.append(chips);
    const dl=el("dl",null,"promises-horizon");
    field(dl,"Заявленный срок",statedHorizon(horizon));
    article.append(dl);
    const src=safeLink(source?.original_url,source?.access==="official_context_only"?"Официальный контекст":"Первоисточник");
    const sourceLine=el("div",null,"promises-source");
    if(src)sourceLine.append(src);
    const access=Object.hasOwn(accessLabels,source?.access)?accessLabels[source.access]:null;
    add(sourceLine,"span",access||"Статус источника не указан","promises-source-status");
    article.append(sourceLine);
    const details=el("details");details.append(el("summary","Подробности"));
    add(details,"p",entry.context);
    if(string(quote?.translation_ru)&&quote.translation_ru!==quote.text){
      add(details,"h4","Цитата на языке оригинала");add(details,"p",quote.text);
    }
    const more=el("dl");
    field(more,"Срок в оригинале",horizon?.as_stated);
    field(more,"Расчётный ориентир",date(horizon?.reference_date));
    field(more,"Уточнение срока",horizon?.note);
    field(more,"Следующая проверка",date(assessment?.next_review_on));
    field(more,"Дата публикации оригинала",date(source?.original_published_on));
    if(isOracle){
      field(more,"Модель / версия",entry.oracle?.model);
      field(more,"Серия",entry.oracle?.series_id);
      if(typeof entry.oracle?.probability==="number"&&entry.oracle.probability>=0&&entry.oracle.probability<=1)
        field(more,"Заявленная вероятность",new Intl.NumberFormat("ru-RU",{style:"percent",maximumFractionDigits:2}).format(entry.oracle.probability));
    }
    if(more.childElementCount)details.append(more);
    if(retrospective||observation(entry))add(details,"p","Запись наблюдается отдельно и не учитывается как выполненное или проваленное обещание.","promises-small");
    if(string(assessment?.criterion)){add(details,"h4","Критерии проверки");add(details,"p",assessment.criterion);}
    add(details,"p",source?.note);
    if(Array.isArray(source?.evidence_urls)&&source.evidence_urls.length){add(details,"h4","Дополнительные источники");links(details,source.evidence_urls);}
    credit(details,avatarKey(entry));
    if(Array.isArray(history)&&history.length){
      details.append(el("h4","История"));const list=el("ol");
      for(const item of history){
        if(!item||typeof item!=="object")continue;
        const li=el("li");add(li,"strong",date(item.on));add(li,"p",item.note);
        if(Object.hasOwn(statuses,item.status))add(li,"p","Статус: "+statuses[item.status]);
        links(li,item.evidence_urls);links(li,item.sources);list.append(li);
      }
      details.append(list);
    }
    article.append(details);return article;
  }
  function section(title,rows,opts={}) {
    const s=el("section",null,"promises-section");if(opts.id)s.id=opts.id;
    s.append(el("h2",title));
    if(opts.description)add(s,"p",opts.description,"promises-small");
    const grid=el("div",null,"promises-grid");grid.append(...rows.map(e=>card(e,opts.profile)));s.append(grid);return s;
  }
  function groups(rows,profile=false) {
    const fragment=document.createDocumentFragment();
    for(const [title,match] of [
      ["Прогнозы, обещания и цели",objective],
      ["Качественные прогнозы и заявления",observation],
      ["Громкие заявления",e=>e.record_type==="retrospective_statement"],
      ["На проверке",e=>e.record_type==="candidate"]
    ]){
      const list=rows.filter(match);if(list.length)fragment.append(section(title,list,{profile}));
    }
    return fragment;
  }
  function authorCatalog(rows) {
    const people=new Map();
    for(const entry of rows.filter(e=>!oracle(e))){
      const id=authorKey(entry);if(!id||!string(entry.author?.name))continue;
      if(!people.has(id))people.set(id,{id,author:entry.author,rows:[]});
      people.get(id).rows.push(entry);
    }
    return [...people.values()].sort((a,b)=>a.author.name.localeCompare(b.author.name,"ru"));
  }
  function tally(rows) {
    const counts=Object.fromEntries(Object.keys(statuses).map(k=>[k,0]));
    for(const r of rows.filter(objective))if(Object.hasOwn(counts,statusKey(r)))counts[statusKey(r)]++;
    return counts;
  }
  function stats(rows) {
    const dl=el("dl",null,"promises-stats");
    const counts=tally(rows);
    for(const [key,label] of Object.entries(statuses)){const pair=el("div");field(pair,label,String(counts[key]));dl.append(pair);}
    return dl;
  }
  function profile(person) {
    const name=person.author.name;
    document.title=name+" — Книга обещаний ХПИИ";
    document.getElementById("promises-title").textContent=name;
    const identity=el("section",null,"promises-profile");
    const line=el("div",null,"promises-profile-line");
    line.append(avatar(person.id),el("p",person.author.role||""));identity.append(line);
    credit(identity,person.id);
    identity.append(el("h2","Объективно проверяемые записи"),stats(person.rows));
    add(identity,"p","В реестре: "+person.rows.length+". Качественных для наблюдения: "+person.rows.filter(observation).length+
      "; на проверке: "+person.rows.filter(e=>e.record_type==="candidate").length+
      "; ретроспективных: "+person.rows.filter(e=>e.record_type==="retrospective_statement").length+".","promises-small");
    add(identity,"p","В счётчиках — только записи с измеримым критерием; долю исполнения не вычисляем.","promises-small");
    root.replaceChildren(identity,groups(person.rows,true));
  }
  function renderCatalog(people) {
    const id=new URLSearchParams(location.search).get("id");
    if(id!==null){
      const person=people.find(p=>p.id===id);
      if(person){profile(person);return;}
      message.textContent="Прогнозист не найден.";root.append(link(authorsURL,"Вернуться в каталог"));return;
    }
    const grid=el("div",null,"promises-grid");
    for(const person of people){
      const item=el("article",null,"promises-entry promises-person"), head=el("div",null,"promises-identity"), info=el("div");
      const title=el("h2");title.append(link(profileURL(person.id),person.author.name));info.append(title);
      add(info,"p",person.author.role,"promises-role");head.append(avatar(person.id),info);item.append(head);
      add(item,"p","Записей: "+person.rows.length,"promises-small");
      item.append(stats(person.rows));credit(item,person.id);grid.append(item);
    }
    if(people.length)root.replaceChildren(grid);
    else root.replaceChildren(el("p","В каталоге пока нет прогнозистов."));
  }
  function renderBook(rows) {
    const humans=rows.filter(e=>!oracle(e)), oracles=rows.filter(oracle);
    const form=document.getElementById("promises-filters");
    const author=document.getElementById("promises-author-filter"),year=document.getElementById("promises-year-filter"),status=document.getElementById("promises-status-filter");
    const option=(select,value,label)=>{const o=el("option",label);o.value=value;select.append(o);};
    for(const p of authorCatalog(humans))option(author,p.id,p.author.name);
    for(const y of [...new Set(humans.map(e=>date(e.statement_date)?e.statement_date.slice(0,4):"").filter(Boolean))].sort().reverse())option(year,y,y);
    for(const key of [...Object.keys(statuses),"candidate","retrospective","unknown"])option(status,key,statusLabel(key));
    function render(){
      const current=humans.filter(e=>(!author.value||authorKey(e)===author.value)&&(!year.value||string(e.statement_date).slice(0,4)===year.value)&&(!status.value||statusKey(e)===status.value));
      root.replaceChildren(groups(current));
      document.getElementById("promises-filter-result").textContent="Заявления людей и организаций: "+current.length+" из "+humans.length;
      if(!current.length)root.append(el("p",humans.length?"Ничего не найдено. Измените фильтры или сбросьте их.":"В книге пока нет человеческих заявлений.","promises-empty"));
      if(oracles.length)root.append(section("Нейрооракул",oracles,{id:"neurooracle",description:"Публичные эксперименты с нейросетями. Результаты не входят в статистику людей и организаций."}));
      else {const s=el("section",null,"promises-section");s.id="neurooracle";s.append(el("h2","Нейрооракул"),el("p","Публичных экспериментов в реестре пока нет."));root.append(s);}
    }
    form.hidden=false;form.addEventListener("submit",e=>e.preventDefault());
    form.addEventListener("change",render);
    document.getElementById("promises-reset").addEventListener("click",()=>{form.reset();render();});
    render();
  }
  async function load(){
    try{
      const [response]=await Promise.all([fetch(registryURL,{cache:"no-cache"}),loadAvatars()]);
      if(!response.ok)throw Error("HTTP "+response.status);
      const doc=await response.json();
      if(doc?.schema_version!==1||!Array.isArray(doc.entries))throw Error("registry schema");
      const seen=new Set();
      for(const row of doc.entries){
        if(!row||!Object.hasOwn(kinds,row.record_type)||!/^[a-z0-9-]+$/.test(string(row.id))||seen.has(row.id)||!string(row.title))throw Error("registry entry");
        seen.add(row.id);
      }
      const rows=[...doc.entries].sort((a,b)=>string(b.statement_date).localeCompare(string(a.statement_date))||a.id.localeCompare(b.id));
      message.textContent=rows.length?"Последнее обновление реестра: "+(date(doc.updated_on)||"дата не указана"):"В книге пока нет записей.";
      if(profilePage)renderCatalog(authorCatalog(rows));else renderBook(rows);
      // Preserve existing permanent record fragments after async load.
      if(location.hash){try{document.getElementById(decodeURIComponent(location.hash.slice(1)))?.scrollIntoView();}catch{}}
    }catch(error){
      root.replaceChildren();
      message.textContent="Не удалось загрузить книгу обещаний. Обновите страницу или откройте реестр: ";
      message.append(link(registryURL,"Исходный реестр"));
    }
  }
  load();
})();
