(function(){
"use strict";
const $=id=>document.getElementById(id);
const id=new URLSearchParams(location.search).get("id");
const validId=x=>typeof x==="string"&&/^[a-z0-9]+(?:-[a-z0-9]+)*$/.test(x)&&x.length<=72;
let state=null,busy=false,dirty=false,rows=[],version=0,uploads=[],imagePosition=0,coverUpload=null;
const RAW="https://raw.githubusercontent.com/AfterDark1000/iipike-site/";
function inboxAsset(path){return RAW+state.inbox_ref+"/editorial_inbox/"+path}
function imageURL(name){
 const upload=uploads.find(x=>x.name===name);if(upload)return upload.url;
 if(state.pending_illustration===name||state.pending_illustrations?.includes(name))return RAW+"main/data/article_edits/uploads/"+state.id+"/"+name;
 return state.target==="inbox"?inboxAsset("illustrations/"+state.id+"/"+name):"/assets/editorial/inline/"+state.id+"/"+name;
}
function clearCover(){if(coverUpload)URL.revokeObjectURL(coverUpload.url);coverUpload=null;$("coverPreview").hidden=true;$("cancelCover").hidden=true;$("coverFile").value="";}
function clearUpload(){clearCover();for(const upload of uploads)URL.revokeObjectURL(upload.url);uploads=[];$("imageFile").value="";$("imageStatus").hidden=true;$("imageStatus").textContent=""}
// A cut or undo can temporarily remove a Markdown line. Keep the bytes and
// object URL until the editing session ends; only referenced files count or save.
function activeUploads(){
 if(!state)return [];
 const lines=imageLines(left.value);
 return uploads.filter(u=>lines.some(l=>l.endsWith("](illustrations/"+state.id+"/"+u.name+")")));
}
function imageLines(text){return text.split("\n").map(x=>x.trim()).filter(x=>/^!\[[^\]]*\]\(illustrations\//.test(x))}
function node(tag,value){const e=document.createElement(tag);if(value!==undefined)e.textContent=value;return e}
function status(value,error=false){$("status").textContent=value;$("status").classList.toggle("error",error)}
function imageStatus(value,error=false){const e=$("imageStatus");e.textContent=value;e.classList.toggle("error",error);e.hidden=false;status(value,error)}
function setDirty(){dirty=!!state&&$("body").value!==state.markdown;controls()}
function controls(){
 $("replaceCover").hidden=!state||state.target==="inbox";
 $("replaceCover").disabled=!state||busy||state.pending||dirty||!!coverUpload;
 $("saveCover").disabled=!coverUpload||busy||state?.pending||dirty;
 $("cancelCover").disabled=busy||state?.pending;
 $("body").disabled=!state||busy||state.pending||!!coverUpload;
 $("save").disabled=!state||busy||state.pending||!dirty||!!coverUpload;
 $("reload").disabled=busy;
 $("restore").disabled=!state||busy||state.pending||!!coverUpload||(state&&JSON.stringify(imageLines(state.markdown))!==JSON.stringify(imageLines(state.original)));
 $("restore").title=$("restore").disabled&&state&&!busy&&!state.pending?"Первоначальный текст не содержит добавленных иллюстраций. Их нельзя удалить при восстановлении.":"";
 const count=activeUploads().length;
 $("addImage").disabled=!state||busy||state.pending||!!coverUpload||count>=8||imageLines(left.value).length>=24;
 $("addImage").textContent="＋ Картинки"+(count?" ("+count+"/8)":"");
 for(const b of document.querySelectorAll("[data-wrap],#paragraph,#heading"))b.disabled=$("body").disabled;
 $("saveHint").textContent=state?.pending?"Правка в обработке. Старая статья пока сохранена.":dirty?"Есть несохранённые изменения":"";
}
function inline(parent,value,links=true,depth=0){
 if(depth>=3){parent.append(document.createTextNode(value));return}
 const re=/\[([^\]\n]+)\]\((https:\/\/[^)\s]+)\)|\*\*([^*\n]+)\*\*|\*([^*\n]+)\*|(?<!~)~~([^~\n]{1,3000})~~(?!~)/g;
 let last=0,m;
 while((m=re.exec(value))){
  parent.append(document.createTextNode(value.slice(last,m.index)));
  if(m[1]!==undefined){
   let safe=false;try{const u=new URL(m[2]);safe=u.protocol==="https:"&&!u.username&&!u.password&&(!u.port||u.port==="443")}catch(_){}
   if(safe&&links){const a=node("a");inline(a,m[1],false,depth+1);a.href=m[2];a.target="_blank";a.rel="noopener noreferrer";parent.append(a)}
   else parent.append(document.createTextNode(m[0]));
  }else{const e=node(m[3]!==undefined?"strong":m[4]!==undefined?"em":"del");inline(e,m[3]??m[4]??m[5],links,depth+1);parent.append(e)}
  last=re.lastIndex;
 }
 parent.append(document.createTextNode(value.slice(last)));
}
// The textarea's invisible mirror uses its real wrap width and typography.
// Match source character offsets to rendered block offsets, rather than
// assuming a photo, table or heading has the same height in both columns.
const left=$("body"),right=$("previewPane"),mirror=$("sourceMirror"),sync=$("syncScroll");
let anchors=[],mapping=[],expected=new WeakMap(),active=left,refreshFrame=0;
function enabled(){return sync.checked&&matchMedia("(min-width:851px)").matches&&!!state&&!$("editor").hidden}
function measure(){
 if(!enabled()||!left.clientWidth||!right.clientHeight){mapping=[];return}
 const style=getComputedStyle(left);
 for(const k of ["font","lineHeight","letterSpacing","wordSpacing","tabSize","padding","whiteSpace","overflowWrap","wordBreak","textAlign","textIndent"])mirror.style[k]=style[k];
 mirror.style.width=left.clientWidth+"px";
 mirror.replaceChildren();
 let last=0;const spans=[];
 for(const anchor of anchors){
  mirror.append(document.createTextNode(left.value.slice(last,anchor.offset)));
  const span=node("span");mirror.append(span);spans.push(span);last=anchor.offset;
 }
 mirror.append(document.createTextNode(left.value.slice(last)+"\n"));
 const ltop=mirror.getBoundingClientRect().top+parseFloat(style.paddingTop);
 const rtop=right.getBoundingClientRect().top+right.clientTop+parseFloat(getComputedStyle(right).paddingTop)-right.scrollTop;
 const lmax=Math.max(0,left.scrollHeight-left.clientHeight),rmax=Math.max(0,right.scrollHeight-right.clientHeight);
 const pairs=[[0,0]];
 for(let i=0;i<anchors.length;i++){
  const x=Math.max(0,spans[i].getBoundingClientRect().top-ltop);
  const y=Math.max(0,anchors[i].element.getBoundingClientRect().top-rtop);
  const prev=pairs.at(-1);
  if(x>prev[0]+1&&y>prev[1]+1&&x<lmax&&y<rmax)pairs.push([x,y]);
 }
 if(lmax>0&&rmax>0)pairs.push([lmax,rmax]);
 mapping=pairs;
}
function translate(pos,from,to){
 const a=from===left?0:1,b=1-a;
 if(mapping.length<2)return 0;
 for(let i=1;i<mapping.length;i++){
  const lo=mapping[i-1],hi=mapping[i];
  if(pos<=hi[a])return lo[b]+(hi[b]-lo[b])*Math.max(0,(pos-lo[a])/(hi[a]-lo[a]));
 }
 return mapping.at(-1)[b];
}
function follow(from){
 if(!enabled()||mapping.length<2)return;
 const to=from===left?right:left;
 const y=Math.round(translate(from.scrollTop,from,to));
 if(Math.abs(to.scrollTop-y)<=1)return;
 to.scrollTop=y;expected.set(to,to.scrollTop);
}
function scrolled(from){
 const wanted=expected.get(from);expected.delete(from);
 if(wanted!==undefined&&Math.abs(from.scrollTop-wanted)<=1)return;
 active=from;follow(from);
}
left.addEventListener("scroll",()=>scrolled(left),{passive:true});
right.addEventListener("scroll",()=>scrolled(right),{passive:true});
for(const pane of [left,right])for(const type of ["wheel","pointerdown","touchstart","keydown"])pane.addEventListener(type,()=>{expected.delete(pane);active=pane},{passive:true});
function refreshMapping(){
 cancelAnimationFrame(refreshFrame);
 refreshFrame=requestAnimationFrame(()=>{measure();follow(active)});
}
sync.addEventListener("change",()=>{expected=new WeakMap();active=left;refreshMapping()});
window.addEventListener("resize",refreshMapping);
if(typeof ResizeObserver!=="undefined"){
 const observer=new ResizeObserver(refreshMapping);
 observer.observe(left);observer.observe(right);observer.observe($("preview"));
}
function render(){
 const host=$("preview");host.replaceChildren();anchors=[];
 if(!state)return;
 const body=left.value;
 const parsed=window.HpiiDzenTables?HpiiDzenTables.splitMarkdown(body):{parts:[{kind:"text",text:body}],errors:[]};
 let cursor=0;
 function append(element,offset){host.append(element);anchors.push({element,offset})}
 for(const part of parsed.parts){
  const raw=part.kind==="table"?part.raw:part.text;
  let start=body.indexOf(raw,cursor);if(start<0)start=cursor;
  cursor=start+raw.length;
  if(part.kind==="table"){
   const wrap=node("div");wrap.className="table-wrap";const table=node("table");
   const head=node("thead"),tr=node("tr");
   for(const [i,cell] of part.headers.entries()){const th=node("th");th.style.textAlign=part.align[i];inline(th,cell);tr.append(th)}
   head.append(tr);table.append(head);const tbody=node("tbody");
   for(const row of part.rows){const line=node("tr");for(const [i,cell] of row.entries()){const td=node("td");td.style.textAlign=part.align[i];inline(td,cell);line.append(td)}tbody.append(line)}
   table.append(tbody);wrap.append(table);append(wrap,start);continue;
  }
  const lines=raw.split("\n"),offsets=[];let at=start;
  for(const l of lines){offsets.push(at);at+=l.length+1}
  let para=[],paraStart=0;
  const flush=()=>{if(para.length){const p=node("p");inline(p,para.join(" "));append(p,paraStart);para=[]}};
  for(let i=0;i<lines.length;i++){
   const l=lines[i].trim(),offset=offsets[i];
   if(!l){flush();continue}
   const image=/^!\[([^\]]*)\]\(illustrations\/([a-z0-9-]+)\/([a-z0-9][a-z0-9_-]*\.(?:png|webp|jpg|jpeg))\)$/.exec(l);
   if(image&&image[2]===state.id){flush();const img=node("img");img.src=imageURL(image[3]);img.alt=image[1];img.loading="eager";img.addEventListener("load",refreshMapping);append(img,offset);continue}
   if(/^#{2,3} /.test(l)){flush();const h=node(l.startsWith("### ")?"h3":"h2");inline(h,l.replace(/^#{2,3} /,""));append(h,offset);continue}
   if(/^> /.test(l)){flush();const q=node("blockquote");let content=l.slice(2);while(i+1<lines.length&&/^> /.test(lines[i+1].trim()))content+=" "+lines[++i].trim().slice(2);inline(q,content);append(q,offset);continue}
   if(/^[-*] |^\d+\. /.test(l)){flush();const ordered=/^\d+\. /.test(l),pattern=ordered?/^\d+\. /:/^[-*] /,list=node(ordered?"ol":"ul");let v=l;while(true){const li=node("li");inline(li,v.replace(pattern,""));list.append(li);if(i+1>=lines.length||!pattern.test(lines[i+1].trim()))break;v=lines[++i].trim()}append(list,offset);continue}
   if(!para.length)paraStart=offset;para.push(l);
  }
  flush();
 }
 active=left;refreshMapping();
}
function findRows(){
 const q=$("search").value.trim().toLocaleLowerCase("ru-RU"),host=$("searchResults");host.replaceChildren();
 const matching=rows.filter(r=>validId(r.id)&&(!q||(r.title+" "+r.id).toLocaleLowerCase("ru-RU").includes(q)));
 for(const r of matching.slice(0,40)){const item=node("div");item.className="item";const a=node("a",r.title);a.href="/admin/article-edit/?id="+encodeURIComponent(r.id);item.append(a,node("small",r.published||""));host.append(item)}
 if(!matching.length)host.append(node("p","Материалы не найдены."));
}
async function load(){
 if(busy)return;busy=true;controls();status("Читаю текущую редакцию…");const v=++version;
 try{
  if(!validId(id)){
   const list=await window.HpiiAdminAuth.fetchApi("/api/dossier");
   if(v!==version)return;rows=list.published.slice().sort((a,b)=>String(b.published_at_utc||b.published).localeCompare(String(a.published_at_utc||a.published)));
   $("picker").hidden=false;findRows();status("Выбери статью. Редактируются материалы, опубликованные из редакционной очереди ХПИИ.");return;
  }
  const result=await window.HpiiAdminAuth.fetchApi("/api/article-edit?article_id="+encodeURIComponent(id));
  if(v!==version)return;clearUpload();state=result;dirty=false;
  $("editor").hidden=false;$("title").textContent=result.title;
  const queued=result.target==="inbox";
  const cover=$("cover");cover.hidden=!result.cover;
  if(result.cover)cover.src=queued?inboxAsset("covers/"+result.cover):"/"+result.cover;
  else cover.removeAttribute("src");
  $("body").value=result.pending?result.pending_markdown:result.markdown;
  $("publicLink").href=queued?"https://github.com/AfterDark1000/iipike-site/blob/editorial-intake/editorial_inbox/stories/"+id+".json":"/articles/"+id+"/";
  $("publicLink").textContent=queued?"Открыть исходник в очереди ↗":"Открыть опубликованную статью ↗";
  $("queueNote").hidden=!queued;$("dzenWarning").hidden=!result.dzen_published;
  const recovery=$("recoveryImage");recovery.replaceChildren();
  if(result.result?.status==="rejected"){
    const names=result.result.retained_illustrations??(result.result.retained_illustration?[result.result.retained_illustration]:[]);
    for(const [i,name] of names.entries())if(/^owner-[a-f0-9]{32}\.webp$/.test(name)){
      const a=node("a","Сохранённая картинка "+(i+1)+" ↗");a.href=RAW+"main/data/article_edits/uploads/"+id+"/"+name;a.target="_blank";a.rel="noopener";recovery.append(a,document.createTextNode(" · "));
    }
  }
  recovery.hidden=!recovery.children.length;
  left.scrollTop=0;right.scrollTop=0;expected=new WeakMap();render();
  if(result.pending)status("Правка принята и ожидает проверки. Нажми «Проверить статус» после обработки.");
  else if(result.result?.status==="rejected")status("Последняя правка отклонена: "+result.result.error+". Текст не изменён.",true);
  else if(result.result?.status==="applied")status(queued?"Правка сохранена в редакционной очереди. При выпуске будут использованы новый текст и картинки.":"Правка сохранена в источнике сайта и RSS. Публичная страница и текст для Дзена обновляются отдельными сборками.");
  else status("Можно редактировать.");
 }catch(e){status("Не удалось открыть: "+e.message,true)}
 finally{busy=false;controls()}
}
function insert(value,start,end){
 const t=$("body");t.setRangeText(value,start,end,"end");t.focus();setDirty();render();
}
$("body").addEventListener("input",()=>{
 setDirty();render()
});
$("addImage").addEventListener("click",()=>{
 if(!state||busy||state.pending||activeUploads().length>=8)return;
 const t=$("body");
 const end=t.value.indexOf("\n\n",t.selectionEnd);
 imagePosition=end<0?t.value.length:end;
 if(imagePosition===0)imagePosition=t.value.indexOf("\n\n",1);
 if(imagePosition<0)imagePosition=t.value.length;
 $("imageFile").click();
});
async function prepareImage(file,alt,queued,story,asCover=false){
 let bitmap;
 try{
  if(!/\.(png|jpe?g|jfif|webp)$/i.test(file.name)||file.size>20000000)throw Error("Выбери PNG, JPEG, JFIF или WebP до 20 МБ.");
  // JFIF is JPEG; some systems label it image/pjpeg or leave MIME empty.
  const input=/\.jfif$/i.test(file.name)?file.slice(0,file.size,"image/jpeg"):file;
  bitmap=await createImageBitmap(input);
  if(bitmap.width*bitmap.height>40000000||bitmap.width<100||bitmap.height<100)throw Error("Слишком маленькое или большое изображение.");
  if(asCover&&(bitmap.width<640||bitmap.height<360||Math.abs(bitmap.width/bitmap.height-16/9)>.02))throw Error("Нужна обложка 16:9, минимум 640×360.");
  const scale=Math.min(1,1600/Math.max(bitmap.width,bitmap.height));
  const w=Math.max(700,Math.round(bitmap.width*scale));
  const h=Math.round(w*bitmap.height/bitmap.width);
  if(h<100||h>2000||w*h>4000000)throw Error("После масштабирования изображение должно иметь высоту от 100 до 2000 пикселей и не более 4 млн пикселей. Выбери более крупный исходник.");
  const canvas=document.createElement("canvas");canvas.width=w;canvas.height=h;
  const ctx=canvas.getContext("2d",{alpha:false});if(!ctx)throw Error("Не удалось подготовить изображение.");
  ctx.fillStyle="#fff";ctx.fillRect(0,0,w,h);ctx.drawImage(bitmap,0,0,w,h);
  let result;
  for(const q of [.9,.85,.8,.72,.64,.55,.45]){
   const blob=await new Promise(ok=>canvas.toBlob(ok,"image/webp",q));
   if(!blob||blob.type!=="image/webp")throw Error("Браузер не поддерживает WebP.");
   if(blob.size<=450000){result=blob;break}
  }
  if(!result)throw Error("Не удалось сжать изображение до 450 КБ.");
  if(asCover&&result.size<1024)throw Error("Некорректная обложка: файл слишком маленький.");
  if(queued&&result.size<5000)throw Error("Для очереди требуется изображение от 5 КБ. Выбери более подробную картинку.");
  const bytes=new Uint8Array(await result.arrayBuffer());let binary="";
  for(let n=0;n<bytes.length;n+=8192)binary+=String.fromCharCode(...bytes.subarray(n,n+8192));

  const name="owner-"+Array.from(crypto.getRandomValues(new Uint8Array(16)),x=>x.toString(16).padStart(2,"0")).join("")+".webp";
  return {name,base64:btoa(binary),url:URL.createObjectURL(result),line:"!["+alt+"](illustrations/"+story+"/"+name+")"};
 }finally{bitmap?.close()}
}
$("replaceCover").addEventListener("click",()=>$("coverFile").click());
$("cancelCover").addEventListener("click",()=>{clearCover();controls();status("Замена обложки отменена.")});
$("coverFile").addEventListener("change",async()=>{
 const file=$("coverFile").files?.[0];$("coverFile").value="";
 if(!file||!state||state.target==="inbox"||busy||state.pending||dirty)return;
 busy=true;controls();const rev=version;
 try{
  const prepared=await prepareImage(file,"",false,state.id,true);
  if(rev!==version||!state){URL.revokeObjectURL(prepared.url);return}
  clearCover();coverUpload=prepared;$("newCover").src=prepared.url;
  $("coverPreview").hidden=false;$("cancelCover").hidden=false;
  status("Проверь новую обложку и нажми «Сохранить новую обложку».");
 }catch(e){status(e.message,true)}finally{busy=false;controls()}
});
$("saveCover").addEventListener("click",async()=>{
 if(!state||state.target==="inbox"||!coverUpload||busy||dirty||state.pending)return;
 if(!confirm("Заменить обложку на сайте и в источнике для Дзена? Уже импортированная в Дзен статья не изменится автоматически."))return;
 busy=true;controls();
 try{
  const {name,base64}=coverUpload;
  const r=await window.HpiiAdminAuth.fetchApi("/api/article-edit",{method:"POST",headers:{"content-type":"application/json"},body:JSON.stringify({article_id:state.id,base_sha:state.base_sha,article_markdown:state.markdown,cover_replacement:{name,base64}})});
  if(r.status!=="queued")throw Error("Заявка не подтверждена");
  clearCover();state.pending=true;status("Замена принята. После обработки нажми «Проверить статус / обновить».");
 }catch(e){status("Замена не подтверждена: "+e.message,true)}finally{busy=false;controls()}
});
$("imageFile").addEventListener("change",async()=>{
 const files=Array.from($("imageFile").files||[]);$("imageFile").value="";
 if(!files.length)return;
 if(!state||busy||state.pending){imageStatus("Редактор занят. Дождись завершения операции и выбери файлы снова.",true);return}
 const room=Math.min(8-activeUploads().length,24-imageLines(left.value).length);
 if(files.length>room){imageStatus("Можно добавить ещё "+Math.max(0,room)+" изображений. До 8 новых за сохранение, до 24 в статье. Выбери меньше файлов.",true);return}
 busy=true;controls();const rev=version,story=state.id,queued=state.target==="inbox",batch=[],errors=[];
 try{
  for(const [i,file] of files.entries()){
   imageStatus("Подготовка "+(i+1)+"/"+files.length+": "+file.name);
   try{
    // Optional captions are edited in the Markdown, never requested by a
    // modal prompt (the browser can suppress repeated prompts).
    const prepared=await prepareImage(file,"",queued,story);
    if(rev!==version||!state){URL.revokeObjectURL(prepared.url);throw Error("Редактор был закрыт.")}
    batch.push(prepared);
   }catch(e){
    if(rev!==version||!state)throw e;
    errors.push(file.name+": "+e.message);
   }
  }
  if(batch.length){
   const pos=Math.min(imagePosition,left.value.length);
   uploads.push(...batch);
   const lines=batch.map(x=>x.line);batch.length=0;
   insert("\n\n"+lines.join("\n\n")+"\n\n",pos,pos);
   const added=lines.length;
   imageStatus("Добавлено "+added+" из "+files.length+". Новых картинок: "+activeUploads().length+"/8. "+(errors.length?"Не добавлены: "+errors.join("; "):"Подпись можно вписать между ![ и ]."),errors.length>0);
  }else imageStatus("Ни одна картинка не добавлена. "+errors.join("; "),true);
 }catch(e){for(const u of batch)URL.revokeObjectURL(u.url);imageStatus(e.message,true)}
 finally{busy=false;controls()}
});
for(const b of document.querySelectorAll("[data-wrap]"))b.addEventListener("click",()=>{const t=$("body"),a=t.selectionStart,z=t.selectionEnd,m=b.dataset.wrap;if(a===z)return;const s=t.value.slice(a,z);insert(s.startsWith(m)&&s.endsWith(m)?s.slice(m.length,-m.length):m+s+m,a,z)});
$("paragraph").addEventListener("click",()=>{const t=$("body");insert("\n\n",t.selectionStart,t.selectionStart)});
$("heading").addEventListener("click",()=>{const t=$("body"),a=t.value.lastIndexOf("\n",Math.max(0,t.selectionStart-1))+1;insert("## ",a,a)});
$("restore").addEventListener("click",()=>{if(state&&confirm("Вернуть первоначальный текст в редактор? Публичная статья изменится только после сохранения.")){clearUpload();$("body").value=state.original;setDirty();render()}});
$("reload").addEventListener("click",()=>{if((!dirty&&!coverUpload)||confirm("Отменить несохранённые изменения и прочитать текущую редакцию?"))void load()});
$("search").addEventListener("input",findRows);
$("save").addEventListener("click",async()=>{
 if(!state||busy||state.pending||!dirty)return;
 const referenced=activeUploads();
 if(referenced.length>8||imageLines(left.value).length>24){imageStatus("До 8 новых изображений за сохранение, до 24 в статье. Удали лишние строки.",true);return}
 if(!confirm(state.target==="inbox"?"Сохранить изменения в редакционной очереди?":"Сохранить изменения на сайте и в источнике для Дзена?"))return;
 busy=true;controls();status("Отправляю исправление на проверку…");
 try{
  const r=await window.HpiiAdminAuth.fetchApi("/api/article-edit",{method:"POST",headers:{"content-type":"application/json"},body:JSON.stringify({article_id:state.id,base_sha:state.base_sha,article_markdown:$("body").value,...(state.target==="inbox"?{target:"inbox"}:{}),...(referenced.length?{illustrations:referenced.map(({name,base64})=>({name,base64}))}:{})})});
  if(r.status==="queued"){state.pending=true;dirty=false;status(state.target==="inbox"?"Правка принята. Изменения сохранены в заявке. Нажми «Проверить статус» после обработки.":"Правка принята. Сайт ещё не изменён. Нажми «Проверить статус» после обработки.")}
  else if(r.status==="unchanged"){dirty=false;status("Текст уже совпадает с сохранённым.")}
 }catch(e){status("Сохранение не подтверждено: "+e.message+". Текст и выбранная картинка остались в редакторе. При конфликте попробуй сохранить ещё раз; перед обновлением вкладки сохрани картинку из предпросмотра.",true)}
 finally{busy=false;controls()}
});
window.addEventListener("beforeunload",e=>{if(dirty||coverUpload){e.preventDefault();e.returnValue=""}});
window.addEventListener("hpii-admin-authorized",load);
window.addEventListener("hpii-admin-signout",()=>{version++;clearUpload();state=null;dirty=false;$("body").value="";$("editor").hidden=true;$("picker").hidden=true;controls()});
if(document.documentElement.classList.contains("hpii-authorized"))void load();
})();