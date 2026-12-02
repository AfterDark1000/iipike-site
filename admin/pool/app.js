import {buildRows, counts, selectRows, STATUS_LABELS, DECISION_LABELS}
  from "/admin/pool/pool-data.mjs";

const ROOT = "https://raw.githubusercontent.com/AfterDark1000/iipike-site/main/data/";
const GITHUB = "https://github.com/AfterDark1000/iipike-site";
const PAGE_SIZE = 40;
const state = {rows: null, view: "active", search: "", sort: "priority", shown: PAGE_SIZE,
  loadedAt: null, busy: false, selected: new Set(), cleanupBusy: false, pending: null};
const byId = id => document.getElementById(id);

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined && text !== null) node.textContent = String(text);
  return node;
}
function append(parent, node) {parent.appendChild(node); return node;}
function safeHttps(raw) {
  try {const url = new URL(raw);return url.protocol === "https:" ? url.href : null;}
  catch (_) {return null;}
}
function dateLabel(raw) {
  const stamp = Date.parse(raw);
  if (!Number.isFinite(stamp)) return "";
  return new Intl.DateTimeFormat("ru-RU", {
    timeZone: "Asia/Yekaterinburg",
    day: "2-digit", month: "2-digit", year: "numeric",
    hour: "2-digit", minute: "2-digit"
  }).format(stamp);
}
function routeLabel(row) {
  if (row.decision) return DECISION_LABELS[row.decision] || row.decision;
  return "Не распределена";
}
function tag(parent, text, className = "") {
  return append(parent, el("span", "tag " + className, text));
}
const PENDING_KEY="hpii-pool-cleanup-pending-v1";
function deletable(row){return row.status==="queued"&&row.decision!=="manual"&&!row.group&&!["linked_primary","linked_secondary"].includes(row.decision)}
function promotable(row){return row.status==="queued"&&row.decision==="linked_primary"&&row.lane==="long"&&!!row.group&&row.group_primary===row.sequence&&!row.effective_high}
function visibleRows(){return state.rows?selectRows(state.rows,state).slice(0,state.shown):[]}
function selectedRows(){return visibleRows().filter(row=>deletable(row)&&state.selected.has(row.id))}
function selectionControls(){
  const eligible=visibleRows().filter(deletable),chosen=selectedRows();
  const locked=state.cleanupBusy||!!state.pending||state.busy;
  byId("select-visible").disabled=locked||eligible.length===0;
  byId("select-visible").checked=eligible.length>0&&chosen.length===eligible.length;
  byId("select-visible").indeterminate=chosen.length>0&&chosen.length<eligible.length;
  byId("selection-count").textContent="Выбрано: "+chosen.length;
  byId("clear-selection").disabled=locked||chosen.length===0;
  byId("close-selected").disabled=locked||chosen.length===0||chosen.length>100;
  byId("move-selected").disabled=byId("close-selected").disabled;
  byId("check-cleanup").hidden=!state.pending;
  byId("check-cleanup").disabled=state.cleanupBusy;
}
function rememberPending(value){
  state.pending=value;
  try{if(value)localStorage.setItem(PENDING_KEY,JSON.stringify(value));else localStorage.removeItem(PENDING_KEY)}catch{}
}
function restorePending(){
  if(state.pending)return;
  try{const x=JSON.parse(localStorage.getItem(PENDING_KEY)||"null");
    if(x&&/^[a-f0-9]{32}$/.test(x.request_id)&&Array.isArray(x.items))state.pending=x;
  }catch{}
}
function cleanupMessage(value){byId("cleanup-status").textContent=value}
const pause=ms=>new Promise(resolve=>setTimeout(resolve,ms));
async function waitCleanup(){
  if(!state.pending)return;
  const id=state.pending.request_id,decision=state.pending.decision;
  const endpoint=state.pending.action?"/api/pool-verify":decision?"/api/pool-move":"/api/pool-close";
  for(let attempt=0;attempt<20;attempt++){
    const result=await window.HpiiAdminAuth.fetchApi(endpoint+"?request_id="+encodeURIComponent(id));
    if(result.status==="complete"){
      const rec=result.receipt;
      const applied=rec.applied||[],unchanged=rec.unchanged||[],skipped=rec.skipped||[];
      const reasons={missing_or_changed_id:"запись изменилась",already_reserved_or_closed:"уже в работе или согласована",protected_collection_or_brief:"связана с подборкой или короткой новостью",not_ready_linked_primary:"не свободная ведущая готовой группы",inconsistent_linked_group:"состав группы изменился"};
      let msg=rec.status==="rejected"?"Операция отклонена: "+(rec.error||"проверка не пройдена"):
        (decision?"Переведено: "+applied.length+" · "+DECISION_LABELS[decision]+". Без изменений: "+unchanged.length+".":"Удалено из активного пула: "+applied.length+". Уже закрыто: "+unchanged.length+".");
      if(skipped.length)msg+="\n"+(decision?"Не переведены: ":"Не удалены: ")+skipped.map(x=>"#"+x.sequence+" ("+(reasons[x.reason]||x.reason)+")").join(", ");
      const verificationAction=state.pending.action;
      rememberPending(null);state.selected.clear();verificationSelected.clear();
      if(verificationAction){cleanupMessage(rec.status==="rejected"?"Отклонено: "+rec.error:"Применено: "+applied.length+"; без изменений: "+unchanged.length+"; пропущено: "+skipped.map(x=>"#"+x.sequence+" ("+x.reason+")").join(", "));await refresh();render();return;}
      // The confirmed receipt is authoritative even if the raw CDN lags.
      const closed=new Set([...applied,...unchanged]);
      if(state.rows)state.rows=state.rows.map(r=>{
        if(!closed.has(r.sequence))return r;
        if(!decision)return {...r,status:"rejected",active:false};
        if(decision==="hot"&&r.decision==="linked_primary")return {...r,priority:"high",category:"hot",effective_high:true};
        const lane=decision==="hot"||decision==="full"?"long":decision==="short"?"short":"hold";
        const priority=decision==="hot"?"high":decision==="defer"?"low":"normal";
        return {...r,decision,lane,priority,category:decision==="hot"?"hot":lane==="long"?"full":lane,effective_high:priority==="high"};
      });
      cleanupMessage(msg);render();await refresh();return;
    }
    if(result.status!=="pending")throw Error("Неожиданный ответ сервера");
    if(attempt<19)await pause(2000);
  }
  cleanupMessage("Заявка сохранена, подтверждение ещё не получено. Нажми «Проверить операцию» позже. Повторная заявка не нужна.");
}
async function submitPending(){
  if(!state.pending||state.cleanupBusy)return;
  state.cleanupBusy=true;render();
  cleanupMessage("Сохраняю решение и проверяю актуальное состояние пула…");
  try{
    const result=await window.HpiiAdminAuth.fetchApi(state.pending.action?"/api/pool-verify":state.pending.decision?"/api/pool-move":"/api/pool-close",{method:"POST",headers:{"content-type":"application/json"},body:JSON.stringify(state.pending)});
    if(result.status!=="queued"||result.request_id!==state.pending.request_id)throw Error("Заявка не подтверждена");
    await waitCleanup();
  }catch(e){cleanupMessage("Подтверждение не получено: "+e.message+". Нажми «Проверить операцию» для безопасного повтора той же заявки.")}
  finally{state.cleanupBusy=false;render()}
}
function requestClose(rows){
  if(state.busy||state.cleanupBusy||state.pending||!rows.length||rows.length>100||!window.HpiiAdminAuth)return;
  const description=rows.length===1?"#"+rows[0].sequence+" — "+rows[0].title:rows.length+" новостей: "+rows.map(r=>"#"+r.sequence).join(", ");
  if(!window.confirm("Удалить из активного пула?\n"+description+"\nЗаписи останутся в истории со статусом «Закрыта»."))return;
  const request_id=Array.from(crypto.getRandomValues(new Uint8Array(16)),x=>x.toString(16).padStart(2,"0")).join("");
  rememberPending({request_id,items:rows.map(r=>({pool_id:r.id,sequence:r.sequence}))});
  void submitPending();
}
let moveRows=[];
function openMove(rows){
  if(state.busy||state.cleanupBusy||state.pending||!rows.length||rows.length>100)return;
  moveRows=rows.slice();
  byId("move-description").textContent=rows.length===1?"#"+rows[0].sequence+" — "+rows[0].title:"Выбрано новостей: "+rows.length;
  byId("move-decision").value=rows.length===1&&["hot","full","short","defer","manual"].includes(rows[0].decision)?rows[0].decision:"hot";
  const linked=rows.some(r=>r.decision==="linked_primary");
  for(const opt of byId("move-decision").options)opt.disabled=linked&&opt.value!=="hot";
  if(linked)byId("move-decision").value="hot";
  byId("move-dialog").showModal();
}
byId("move-cancel").addEventListener("click",()=>byId("move-dialog").close());
byId("move-dialog").addEventListener("close",()=>{moveRows=[]});
byId("move-confirm").addEventListener("click",()=>{
  if(state.busy||state.cleanupBusy||state.pending||!moveRows.length||!window.HpiiAdminAuth)return;
  const decision=byId("move-decision").value;
  if(!["hot","full","short","defer","manual"].includes(decision)||moveRows.some(r=>r.decision==="linked_primary"&&decision!=="hot"))return;
  const request_id=Array.from(crypto.getRandomValues(new Uint8Array(16)),x=>x.toString(16).padStart(2,"0")).join("");
  if(decision==="manual"){
    if(moveRows.length!==1){cleanupMessage("Для каждой новости требуется отдельная причина и задание.");return}
    const reason=prompt("Конкретная причина отправки на проверку:");
    if(!reason||reason.trim().length<12)return;
    const task=prompt("Конкретное задание Проверятору:");
    if(!task||task.trim().length<12)return;
    rememberPending({request_id,action:"verification_send",items:[{pool_id:moveRows[0].id,sequence:moveRows[0].sequence,reason:reason.trim(),task:task.trim()}]});
  }else rememberPending({request_id,items:moveRows.map(r=>({pool_id:r.id,sequence:r.sequence})),decision});
  byId("move-dialog").close();
  void submitPending();
});
function oneCard(row) {
  const card = el("article", "item");
  const content = append(card, el("div"));
  const top = append(content, el("div", "item-top"));
  append(top, el("span", "number", "#" + row.sequence));
  if(row.added_at)append(top,el("span","added-date","Добавлена "+dateLabel(row.added_at)));
  if(state.selected.has(row.id))card.classList.add("selected");
  tag(top, STATUS_LABELS[row.status], row.status === "in_review" ? "work" :
    row.status === "approved" ? "ok" :
    row.status === "rejected" ? "closed" : "");
  tag(top, routeLabel(row), row.category);
  if (row.effective_high && row.category !== "hot") tag(top, "Высокий приоритет", "hot");
  append(content, el("h3", null, row.title));
  if (row.summary) append(content, el("p", "summary", row.summary));
  const more = append(content, el("details"));
  append(more, el("summary", null, "Подробности и ID"));
  const details = append(more, el("div", "details-content"));
  const info = [
    "ID новости: " + row.id,
    "Статус: " + STATUS_LABELS[row.status],
    "Решение сортировщика: " + routeLabel(row),
    "Направление: " + (row.lane === "long" ? "Полная статья" :
      row.lane === "short" ? "Короткая новость" :
      row.lane === "hold" ? "Отложено / отдельный разбор" : "Не задано")
  ];
  if (row.article_id) info.push("ID статьи: " + row.article_id);
  if (row.group) info.push("Группа: " + row.group);
  if (row.added_at) info.push("Добавлено (Усть-Катав): " + dateLabel(row.added_at));
  if (row.origin) info.push("Откуда: " + row.origin);
  info.forEach(t => append(details, el("div", "detail-line", t)));
  if (row.note) append(details, el("p", "detail-line", "Редакторская пометка:\n" + row.note));
  if(cardFor(row))verificationDetail(details,cardFor(row));
  const actions = append(card, el("div", "actions"));
  if(deletable(row)){
    const label=append(actions,el("label","pick")),check=append(label,el("input"));
    check.type="checkbox";check.checked=state.selected.has(row.id);check.disabled=state.cleanupBusy||!!state.pending||state.busy;
    check.setAttribute("aria-label","Выбрать новость #"+row.sequence);
    append(label,el("span",null,"Выбрать"));
    check.addEventListener("change",()=>{if(check.checked)state.selected.add(row.id);else state.selected.delete(row.id);card.classList.toggle("selected",check.checked);selectionControls()});
    const move=append(actions,el("button","secondary-btn","Перевести"));
    move.type="button";move.disabled=check.disabled;
    move.addEventListener("click",()=>openMove([row]));
    const remove=append(actions,el("button","danger-btn","Удалить"));
    remove.type="button";remove.disabled=check.disabled;
    remove.addEventListener("click",()=>requestClose([row]));
  }else if(promotable(row)){
    const move=append(actions,el("button","secondary-btn","В горячие"));
    move.type="button";move.disabled=state.cleanupBusy||!!state.pending||state.busy;
    move.addEventListener("click",()=>openMove([row]));
    append(actions,el("span","note","Связи подборки сохраняются"));
  }else if(row.status==="queued")append(actions,el("span","note","В подборке · защищена"));
  const source = safeHttps(row.source_url);
  if (source) {
    const link = append(actions, el("a", null, "Первоисточник ↗"));
    link.href = source;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
  }
  return card;
}

const verificationSelected=new Set();
const verificationLabels={hot:"В горячие",full:"В полные",short:"В короткие",merge:"Объединить",manual:"Оставить на проверке",reject:"Отклонить",defer:"Отложить"};
let verificationLedger=null,verificationError="",verificationFilter="all";
function quarantine(row){return row.status==="queued"&&row.decision==="manual"&&row.lane==="hold"&&!row.group}
function cardFor(row){const c=verificationLedger?.cards?.[row.id];return c?.sequence===row.sequence?c:null}
function verificationState(c){
 if(c?.reservation)return "reserved";
 const h=c?.history?.at(-1),r=c?.resolutions?.at(-1);
 if(!h)return "new";
 if(h.decision!=="manual"&&h.revision===c.revision&&(!r||h.revision>r.revision))return "ready";
 return "unresolved";
}
function verificationRows(){return (state.rows||[]).filter(quarantine)}
function queueVerification(items,action="verification_approve"){
 if(state.busy||state.cleanupBusy||state.pending||!items.length||!window.HpiiAdminAuth)return;
 if(!confirm("Подтвердить решение по "+items.map(x=>"#"+x.sequence).join(", ")+"? Публикации не запускаются."))return;
 const request_id=Array.from(crypto.getRandomValues(new Uint8Array(16)),x=>x.toString(16).padStart(2,"0")).join("");
 rememberPending({request_id,action,items});
 void submitPending();
}
function verificationDetail(parent,c){
 if(!c){append(parent,el("p","summary","Карточка ещё не подключена. Обнови данные после квитанции переноса."));return}
 append(parent,el("p","summary","Причина: "+c.reason));
 append(parent,el("p","summary","Задание: "+c.task));
 const last=c.history.at(-1),stateName=verificationState(c);
 append(parent,el("p","summary","Попыток: "+c.history.length+" · "+({new:"Не проверялась",reserved:"Резерв Проверятора",ready:"Решение готово",unresolved:"Не разрешено"}[stateName])));
 if(last)append(parent,el("p","summary","Последняя проверка: "+dateLabel(last.checked_at)+" · "+verificationLabels[last.decision]+" — "+last.reason));
 const more=append(parent,el("details"));append(more,el("summary",null,"История, доказательства и решения"));
 const box=append(more,el("div","details-content"));
 append(box,el("p","detail-line","Направлена: "+(c.sent_at?dateLabel(c.sent_at):"неизвестно")+" · подключена "+dateLabel(c.enrolled_at)));
 for(const h of [...c.history].reverse()){
  append(box,el("h4",null,dateLabel(h.checked_at)+" · "+verificationLabels[h.decision]));
  append(box,el("p","detail-line",h.result+"\n"+h.reason));
  if(h.target)append(box,el("p","detail-line","Ведущая #"+h.target.sequence));
  for(const x of h.sources){const url=safeHttps(x.url);if(url){const a=append(box,el("a","detail-line",url));a.href=url;a.target="_blank";a.rel="noopener noreferrer"}append(box,el("p","detail-line",x.finding))}
 }
 for(const r of [...c.resolutions].reverse()){
  append(box,el("h4",null,"Утверждено: "+dateLabel(r.approved_at)+" · "+verificationLabels[r.decision]));
  append(box,el("p","detail-line",r.reason));
  for(const x of r.sources||[]){const url=safeHttps(x.url);if(url){const a=append(box,el("a","detail-line",url));a.href=url;a.target="_blank";a.rel="noopener noreferrer"}append(box,el("p","detail-line",x.finding))}
 }
}
function overrideVerification(row,c){
 const choice=prompt("Решение: hot — горячие, full — полные, short — короткие, merge — объединить, manual — оставить, reject — отклонить, defer — отложить.",c.history.at(-1)?.decision||"manual");
 if(!Object.hasOwn(verificationLabels,choice))return;
 const reason=prompt("Обоснование решения (не менее 12 символов):");if(!reason||reason.trim().length<12)return;
 const url=prompt("Проверенный источник (HTTPS):",row.source_url);if(!safeHttps(url))return;
 const finding=prompt("Что подтверждает источник / почему не подтверждает:");if(!finding||finding.trim().length<8)return;
 const item={pool_id:row.id,sequence:row.sequence,revision:c.revision,decision:choice,reason:reason.trim(),sources:[{url,finding:finding.trim()}]};
 if(choice==="merge"){
  const seq=Number(prompt("Номер свободного ведущего материала:"));
  const target=state.rows.find(x=>x.sequence===seq&&x.status==="queued"&&x.lane==="long"&&!x.group);
  if(!target||target.id===row.id){cleanupMessage("Нужен свободный ведущий без существующей группы.");return}
  item.target={pool_id:target.id,sequence:target.sequence};
 }
 queueVerification([item]);
}
function verificationCard(row){
 const card=el("article","item"),content=append(card,el("div")),top=append(content,el("div","item-top"));
 append(top,el("span","number","#"+row.sequence));append(top,el("span","added-date",dateLabel(row.added_at)));
 append(content,el("h3",null,row.title));const c=cardFor(row);verificationDetail(content,c);
 const actions=append(card,el("div","actions")),locked=state.busy||state.cleanupBusy||!!state.pending||!!c?.reservation||!!verificationError;
 if(c&&verificationState(c)==="ready"){
  const label=append(actions,el("label","pick")),check=append(label,el("input"));check.type="checkbox";check.checked=verificationSelected.has(row.id);check.disabled=locked;
  append(label,el("span",null,"Выбрать решение"));
  check.addEventListener("change",()=>{if(check.checked)verificationSelected.add(row.id);else verificationSelected.delete(row.id);byId("verify-batch").disabled=!verificationSelected.size||locked});
  const ok=append(actions,el("button","secondary-btn","Утвердить"));ok.disabled=locked;ok.onclick=()=>queueVerification([{pool_id:row.id,sequence:row.sequence,revision:c.revision}]);
 }
 if(c){const b=append(actions,el("button","secondary-btn","Своё решение"));b.disabled=locked;b.onclick=()=>overrideVerification(row,c)}
 const url=safeHttps(row.source_url);if(url){const a=append(actions,el("a",null,"Источник ↗"));a.href=url;a.target="_blank";a.rel="noopener noreferrer"}
 return card;
}
function renderVerification(){
 const all=verificationRows(),n={new:0,unresolved:0,ready:0,reserved:0};
 for(const row of all)n[verificationState(cardFor(row))]++;
 byId("view-verify").textContent=String(all.length);
 byId("verification-tools").hidden=state.view!=="verify";
 if(state.view!=="verify")return false;
 byId("verify-summary").textContent=verificationError||("Всего: "+all.length+" · Не проверялись: "+n.new+" · Не разрешены: "+n.unresolved+" · Готовые решения: "+n.ready+" · В работе: "+n.reserved);
 byId("verify-batch").disabled=state.busy||state.cleanupBusy||!!state.pending||!verificationSelected.size||!!verificationError;
 const q=state.search.trim().toLocaleLowerCase("ru-RU").replace(/^#/,"");
 const rows=all.filter(r=>(verificationFilter==="all"||verificationState(cardFor(r))===verificationFilter)&&(!q||String(r.sequence).includes(q)||r.title.toLocaleLowerCase("ru-RU").includes(q)));
 rows.sort((a,b)=>state.sort==="fifo"?a.sequence-b.sequence:b.sequence-a.sequence);
 byId("items").replaceChildren(...rows.slice(0,state.shown).map(verificationCard));
 byId("result-line").textContent="На проверке: "+rows.length+" · показано "+Math.min(rows.length,state.shown);
 byId("more").hidden=rows.length<=state.shown;
 if(!rows.length)byId("items").append(el("div","empty","Нет записей по этому фильтру."));
 return true;
}
byId("verify-filter").addEventListener("change",e=>{verificationFilter=e.target.value;verificationSelected.clear();state.shown=PAGE_SIZE;render()});
byId("verify-batch").addEventListener("click",()=>queueVerification(verificationRows().filter(r=>verificationSelected.has(r.id)&&verificationState(cardFor(r))==="ready").map(r=>({pool_id:r.id,sequence:r.sequence,revision:cardFor(r).revision}))));

function render() {
  if (!state.rows) return;
  const n = counts(state.rows);
  for (const key of ["all","queued","in_review","approved","rejected"]) {
    byId("count-" + key).textContent = String(n[key]);
  }
  for (const [view, value] of Object.entries({
    active: n.active, hot: n.hot, full: n.full,
    short: n.short, hold: n.hold, work: n.in_review,
    history: n.approved + n.rejected
  })) {
    byId("view-" + view).textContent = String(value);
  }
  document.querySelectorAll("[data-view]").forEach(button => {
    button.setAttribute("aria-pressed", button.dataset.view === state.view ? "true" : "false");
  });
  byId("normal-cleanup").hidden=state.view==="verify";
  if(renderVerification()){byId("check-verification").hidden=!state.pending;byId("check-verification").disabled=state.cleanupBusy;return;}
  const list = byId("items");
  list.replaceChildren();
  const selected = selectRows(state.rows, state);
  const visible = selected.slice(0, state.shown);
  const label = selected.length.toLocaleString("ru-RU") + " записей";
  byId("result-line").textContent = "Найдено: " + label + " · показано " + visible.length +
    ". Сортировка — для просмотра; реальный статус определяют данные GitHub.";
  if (!selected.length) {
    append(list, el("div", "empty", state.search ?
      "По запросу ничего не нашлось. Попробуй другой номер или слово." :
      "В этом разделе сейчас нет новостей."));
  } else {
    const fragment = document.createDocumentFragment();
    visible.forEach(row => append(fragment, oneCard(row)));
    list.append(fragment);
  }
  const more = byId("more");
  more.hidden = visible.length >= selected.length;
  more.textContent = "Показать ещё " + Math.min(PAGE_SIZE, selected.length - visible.length);
  selectionControls();
}
async function fetchJson(name) {
  const url = ROOT + name + "?v=" + Date.now();
  const reply = await fetch(url, {cache: "no-store"});
  if (!reply.ok) throw new Error(name + ": HTTP " + reply.status);
  return reply.json();
}
async function refresh() {
  if (state.busy) return;
  state.busy = true;
  state.selected.clear();
  render();
  const button = byId("refresh");
  button.disabled = true;
  byId("updated").textContent = "Получаю актуальный пул и маршруты из GitHub…";
  try {
    const [pool, routing, ledger] = await Promise.all([
      fetchJson("site_news_pool.json"), fetchJson("editorial_routing.json"),
      fetchJson("editorial_verification.json").catch(e=>({error:e.message}))
    ]);
    verificationError=ledger?.error||((ledger?.schema_version!==1||!ledger.cards)?"Реестр проверки недоступен":"");
    verificationLedger=verificationError?null:ledger;
    verificationSelected.clear();
    const rows = buildRows(pool, routing);
    state.rows = rows;
    state.loadedAt = new Date();
    state.shown = PAGE_SIZE;
    byId("updated").textContent = "GitHub · main · загружено " +
      dateLabel(state.loadedAt.toISOString()) + " (Усть-Катав)";
    render();
  } catch (error) {
    byId("updated").textContent = "Ошибка загрузки: " + error.message +
      (state.rows ? ". Показаны прежние данные." : "");
    if (!state.rows) {
      byId("result-line").textContent = "Пул не загружен";
      byId("items").replaceChildren(el("div", "error",
        "Не удалось прочитать GitHub. Нажми «Обновить». Данные не изменены."));
    }
  } finally {
    state.busy = false;
    button.disabled = false;
    render();
  }
}
byId("select-visible").addEventListener("change",event=>{
  state.selected.clear();
  if(event.target.checked)visibleRows().filter(deletable).forEach(r=>state.selected.add(r.id));
  render();
});
byId("clear-selection").addEventListener("click",()=>{state.selected.clear();render()});
byId("move-selected").addEventListener("click",()=>openMove(selectedRows()));
byId("close-selected").addEventListener("click",()=>requestClose(selectedRows()));
byId("check-cleanup").addEventListener("click",()=>void submitPending());
byId("check-verification").addEventListener("click",()=>void submitPending());
byId("refresh").addEventListener("click", refresh);
byId("views").addEventListener("click", event => {
  const button = event.target.closest("button[data-view]");
  if (!button || !byId("views").contains(button)) return;
  state.selected.clear();
  verificationSelected.clear();state.view = button.dataset.view;
  state.shown = PAGE_SIZE;
  render();
});
byId("search").addEventListener("input", event => {
  state.selected.clear();
  state.search = event.target.value;
  state.shown = PAGE_SIZE;
  render();
});
byId("sort").addEventListener("change", event => {
  state.selected.clear();
  state.sort = event.target.value;
  state.shown = PAGE_SIZE;
  render();
});
byId("more").addEventListener("click", () => {
  state.shown += PAGE_SIZE;
  render();
});
function onAuthorized(){
  restorePending();
  if(state.pending){cleanupMessage("Есть незавершённая операция. Нажми «Проверить операцию».");selectionControls()}
  void refresh();
}
window.addEventListener("hpii-admin-authorized", onAuthorized);
if (document.documentElement.classList.contains("hpii-authorized")) onAuthorized();
