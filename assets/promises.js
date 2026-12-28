(() => {
  "use strict";
  const root = document.getElementById("promises-entries");
  const message = document.getElementById("promises-message");
  if (!root || !message) return;
  const statuses = Object.freeze({waiting:"Ждём",fulfilled:"Сбылось",partial:"Частично",missed:"Не сбылось",fulfilled_late:"Сбылось позже",unverifiable:"Непроверяемо"});
  const string = value => typeof value === "string" ? value.trim() : "";
  const dates = new Intl.DateTimeFormat("ru-RU",{day:"numeric",month:"long",year:"numeric",timeZone:"UTC"});
  function date(value) {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(string(value))) return "";
    const d = new Date(value+"T00:00:00Z");
    return Number.isFinite(+d) && d.toISOString().slice(0,10)===value ? dates.format(d) : "";
  }
  function el(tag, value, cls) {
    const node=document.createElement(tag);
    if (cls) node.className=cls;
    if (string(value)) node.textContent=value;
    return node;
  }
  function add(parent,tag,value,cls) {
    if (string(value)) parent.append(el(tag,value,cls));
  }
  function safeLink(value,label) {
    try {
      const url=new URL(string(value));
      if (!["https:","http:"].includes(url.protocol)||url.username||url.password) return null;
      const a=el("a",label || url.hostname);
      a.href=url.href;a.rel="noopener noreferrer";
      return a;
    } catch {return null;}
  }
  function links(parent,values) {
    if (!Array.isArray(values)) return;
    const list=el("ul");
    for(const value of new Set(values)){
      const a=safeLink(value,string(value));
      if(a){const li=el("li");li.append(a);list.append(li);}
    }
    if(list.childElementCount) parent.append(list);
  }
  function field(dl,label,value) {
    if(!string(value)) return;
    dl.append(el("dt",label),el("dd",value));
  }
  function card(entry) {
    const {author={},source={},horizon={},assessment={},quote,history}=entry;
    const candidate=entry.record_type==="candidate", retrospective=entry.record_type==="retrospective_statement";
    const article=el("article",null,"promises-entry");
    article.id=entry.id;
    const head=el("div",null,"promises-entry-head");
    add(head,"span",date(entry.statement_date),"promises-date");
    const status=!candidate&&!retrospective&&Object.hasOwn(statuses,assessment?.status)?assessment.status:null;
    head.append(el("span",candidate?"На проверке":retrospective?"Заявление, не прогноз":statuses[status]||"Статус не указан","promises-status"+(status?" promises-status-"+status:"")));
    article.append(head,el("h3",entry.title));
    add(article,"p",author?.name,"promises-author");add(article,"p",author?.role,"promises-role");
    if(candidate) add(article,"p","Точная цитата и формулировка пока не подтверждены. Это материал для проверки, а не установленное обещание.");
    else if(string(quote?.text)){
      article.append(el("blockquote",string(quote.translation_ru)||quote.text));
      if(string(quote.translation_ru)&&quote.translation_ru!==quote.text) {
        const original=el("details");original.append(el("summary","Цитата на языке оригинала"),el("p",quote.text));article.append(original);
      }
    } else add(article,"p","Точная цитата отсутствует.");
    add(article,"p",entry.context);
    const dl=el("dl");
    field(dl,"Тип записи",candidate?"Кандидат":retrospective?"Громкое заявление":entry.record_type==="promise"?"Обещание":"Прогноз");
    field(dl,"Срок, как заявлено",horizon?.as_stated);
    field(dl,"Расчётный ориентир",date(horizon?.reference_date));
    field(dl,"Уточнение срока",horizon?.note);
    field(dl,"Следующая проверка",date(assessment?.next_review_on));
    field(dl,"Дата публикации оригинала",date(source?.original_published_on));
    article.append(dl);
    const a=safeLink(source?.original_url,source?.access==="official_context_only"?"Официальный контекст":"Первоисточник");
    if(a){const p=el("p");p.append(a);article.append(p);}
    if(source?.access==="mirror_verified") add(article,"p","Цитата сверена по архивной копии.","promises-role");
    add(article,"p",source?.note,"promises-role");
    const details=el("details");details.append(el("summary","Критерии, источники и история проверки"));
    add(details,"p",assessment?.criterion);
    links(details,source?.evidence_urls);
    if(Array.isArray(history)&&history.length){
      details.append(el("h4","История"));
      const list=el("ol");
      for(const item of history){if(!item||typeof item!=="object") continue;
        const li=el("li");add(li,"strong",date(item.on));
        add(li,"p",item.note);
        if(Object.hasOwn(statuses,item.status)) add(li,"p","Статус: "+statuses[item.status]);
        links(li,item.evidence_urls);links(li,item.sources);
        list.append(li);
      }
      details.append(list);
    }
    article.append(details);
    return article;
  }
  async function load(){
    try {
      const response=await fetch("../data/promises_registry.json",{cache:"no-cache"});
      if(!response.ok)throw Error("HTTP "+response.status);
      const doc=await response.json();
      if(doc?.schema_version!==1||!Array.isArray(doc.entries))throw Error("registry schema");
      const seen=new Set();
      for(const row of doc.entries){
        if(!row||!["forecast","promise","candidate","retrospective_statement"].includes(row.record_type)||
           !/^[a-z0-9-]+$/.test(string(row.id))||seen.has(row.id)||!string(row.title))throw Error("registry entry");
        seen.add(row.id);
      }
      const rows=[...doc.entries].sort((a,b)=>string(b.statement_date).localeCompare(string(a.statement_date))||a.id.localeCompare(b.id));
      const fragment=document.createDocumentFragment();
      const groups=[
        ["Прогнозы и обещания",e=>["forecast","promise"].includes(e.record_type)],
        ["Громкие заявления",e=>e.record_type==="retrospective_statement"],
        ["На проверке",e=>e.record_type==="candidate"]
      ];
      for(const [name,match] of groups){
        const group=rows.filter(match);
        if(!group.length)continue;
        const section=el("section",null,"promises-section");
        section.append(el("h2",name),...group.map(card));fragment.append(section);
      }
      root.replaceChildren(fragment);
      message.textContent=rows.length?"Последнее обновление реестра: "+(date(doc.updated_on)||"дата не указана"):"В книге пока нет записей.";
    }catch(error){
      root.replaceChildren();
      message.textContent="Не удалось загрузить книгу обещаний. Обновите страницу или откройте реестр: ";
      const a=el("a","Исходный реестр");a.href="../data/promises_registry.json";message.append(a);
    }
  }
  load();
})();
