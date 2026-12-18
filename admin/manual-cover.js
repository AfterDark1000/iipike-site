/* Local PNG/JPEG/WebP conversion; protected Worker accepts only a verified WebP. */
(() => {
  "use strict";
  const $=id=>document.getElementById(id);
  const dialog=$("manualCoverDialog"),file=$("manualCoverFile"),preview=$("manualCoverPreview"),
    status=$("manualCoverStatus"),submit=$("manualCoverSubmit"),close=$("manualCoverClose");
  let state=null,prepared=null,objectUrl=null,busy=false,version=0;
  const messages={
    cover_changed:"Обложка изменилась. Закрой окно и заново выбери статью.",
    cover_already_exists:"Обложка уже есть. Ничего не перезаписано.",
    article_already_published:"Статья уже опубликована. Заменять её обложку здесь нельзя.",
    story_changed:"Текст изменился. Закрой окно и заново выбери статью.",
    cover_branch_changed:"Очередь изменилась во время загрузки. Проверь статью и повтори.",
    story_not_approved:"Текст ещё не утверждён редактором.",
    story_not_found:"Статья не найдена в редакционной очереди.",
    route_not_found:"Сервер загрузки ещё не обновлён. Попробуй после развёртывания.",
    cover_saved_but_unverified:"Запись могла сохраниться, но подтверждение не получено. Обнови очередь перед повтором."
  };
  function message(text){status.textContent=text}
  function clearPreview(){prepared=null;submit.disabled=true;preview.hidden=true;preview.removeAttribute("src");if(objectUrl){URL.revokeObjectURL(objectUrl);objectUrl=null}}
  function lock(value){busy=value;close.disabled=value;file.disabled=value||!state;submit.disabled=value||!prepared||!state}
  async function convert(input,id){
    if(!/\.(png|jpe?g|webp)$/i.test(input.name)||input.size<1024||input.size>20_000_000)
      throw Error("Нужен PNG, JPEG или WebP размером до 20 МБ.");
    const bitmap=await createImageBitmap(input);
    try{
      const ratio=bitmap.width/bitmap.height,ideal=16/9;
      if(bitmap.width<780||bitmap.height<430||bitmap.width*bitmap.height>40_000_000||Math.abs(ratio-ideal)>0.04)
        throw Error("Нужна горизонтальная обложка 16:9, минимум 780×430. Вертикальную картинку не обрезаю.");
      const canvas=document.createElement("canvas");
      canvas.width=1600;canvas.height=900;
      const ctx=canvas.getContext("2d",{alpha:false});
      if(!ctx)throw Error("Браузер не поддерживает преобразование картинки.");
      ctx.fillStyle="#fff";ctx.fillRect(0,0,1600,900);
      // Fit the full composition; never trim the headline or the edges.
      const scale=Math.min(1600/bitmap.width,900/bitmap.height);
      const w=bitmap.width*scale,h=bitmap.height*scale;
      ctx.drawImage(bitmap,(1600-w)/2,(900-h)/2,w,h);
      // Prefer 400 KB at high quality; never force a detailed cover below it.
      let result=null;
      for(const quality of [.92,.88,.84,.80,.76,.70,.64,.58,.52]){
        if(result&&quality<.84)break;
        const blob=await new Promise(resolve=>canvas.toBlob(resolve,"image/webp",quality));
        if(!blob||blob.type!=="image/webp")throw Error("Этот браузер не умеет сохранять WebP.");
        if(blob.size>=15000&&blob.size<=800000){
          if(!result)result=blob;
          if(blob.size<=400000||quality<.84){result=blob;break}
        }
      }
      if(!result)throw Error("Не удалось подготовить WebP от 15 до 800 КБ.");
      return new File([result],id+".webp",{type:"image/webp"});
    }finally{bitmap.close()}
  }
  async function open(id,title,replace=false){
    if(busy||dialog.open||!window.HpiiAdminAuth)return;
    const run=++version;state=null;file.value="";clearPreview();lock(false);
    $("manualCoverTitle").textContent=title;$("manualCoverHeading").textContent=replace?"Заменить обложку":"Прикрепить обложку";submit.textContent=replace?"Заменить обложку":"Прикрепить к статье";message("Проверяю статью и обложку…");
    dialog.showModal();
    try{
      const result=await window.HpiiAdminAuth.fetchApi("/api/manual-cover?article_id="+encodeURIComponent(id)+(replace?"&replace=1":""));
      if(run!==version||!dialog.open)return;
      if(result.id!==id||typeof result.story_sha!=="string"||(replace&&!result.cover_snapshot))throw Error("Неверный ответ сервера.");
      state=result;$("manualCoverTitle").textContent=result.title;lock(false);
      message(replace?"Выбери новую обложку. После подтверждения прежняя будет заменена без отдельной копии.":"Выбери файл. До нажатия кнопки ничего не загружается.");
    }catch(e){if(run===version&&dialog.open)message(messages[e.message]||("Проверка не прошла: "+e.message))}
  }
  file.addEventListener("change",async()=>{
    if(!state||busy)return;
    const input=file.files?.[0];clearPreview();if(!input){message("Файл не выбран.");return}
    const run=++version;message("Преобразую картинку в WebP прямо в браузере…");
    try{
      const converted=await convert(input,state.id);
      if(run!==version||!dialog.open)return;
      prepared=converted;objectUrl=URL.createObjectURL(converted);preview.src=objectUrl;preview.hidden=false;
      message("Готово: 1600 × 900 · "+Math.round(converted.size/1024)+" КБ. Проверь картинку и нажми кнопку.");
      lock(false);
    }catch(e){if(run===version&&dialog.open)message(e.message)}
  });
  submit.addEventListener("click",async()=>{
    if(busy||!state||!prepared)return;
    lock(true);message("Прикрепляю обложку к статье…");
    try{
      const form=new FormData();form.set("article_id",state.id);form.set("story_sha",state.story_sha);form.set("file",prepared,prepared.name);if(state.cover_snapshot)form.set("cover_snapshot",state.cover_snapshot);
      const result=await window.HpiiAdminAuth.fetchApi("/api/manual-cover",{method:"POST",body:form});
      if(result.status!=="cover_attached"||result.article_id!==state.id||!result.commit_sha)throw Error("Подтверждение сохранения не получено.");
      state=null;prepared=null;message("✓ Обложка сохранена и проверена в GitHub. Статья поступит в обычную очередь выпуска. Публикация ещё не состоялась.");
      window.dispatchEvent(new CustomEvent("hpii-cover-attached"));
    }catch(e){state=null;prepared=null;message((messages[e.message]||("Загрузка не подтверждена: "+e.message))+" Закрой окно и обнови очередь перед повтором.")}
    finally{lock(false)}
  });
  close.addEventListener("click",()=>{if(!busy)dialog.close()});
  dialog.addEventListener("cancel",e=>{if(busy)e.preventDefault()});
  dialog.addEventListener("close",()=>{++version;state=null;file.value="";clearPreview();lock(false)});
  window.HpiiManualCover={open};
})();
