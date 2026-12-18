import { readFileSync } from "node:fs";
import { test } from "node:test";
import assert from "node:assert/strict";
import { runInNewContext } from "node:vm";
import { File } from "node:buffer";

const source=readFileSync(new URL("../admin/manual-cover.js",import.meta.url),"utf8");
async function prepare(sizes) {
  const nodes=new Map(), calls=[];
  let converted;
  function element(id) {
    if(!nodes.has(id))nodes.set(id,{
      callbacks:{},addEventListener(type,fn){this.callbacks[type]=fn},
      showModal(){this.open=true},removeAttribute(){},value:""
    });
    return nodes.get(id);
  }
  const canvas={getContext:()=>({fillRect(){},drawImage(){}}),
    toBlob(fn,type,q){calls.push(q);assert.ok(q in sizes);fn(new Blob([new Uint8Array(sizes[q])],{type}))}};
  const window={HpiiAdminAuth:{fetchApi:async()=>({id:"story",story_sha:"sha",title:"Story"})}};
  runInNewContext(source,{
    document:{getElementById:element,createElement:()=>canvas},
    window,File,createImageBitmap:async()=>({width:1600,height:900,close(){}}),
    URL:{createObjectURL(file){converted=file;return "blob:test"},revokeObjectURL(){}}
  });
  await window.HpiiManualCover.open("story","Story");
  element("manualCoverFile").files=[{name:"cover.png",size:1000000}];
  await element("manualCoverFile").callbacks.change();
  return {calls,converted,status:element("manualCoverStatus").textContent};
}
test("manual cover uses soft target without reducing already small covers",async()=>{
  for(const [sizes,expected,calls] of [
    [{.92:300000},300000,[.92]],
    [{.92:550000,.88:390000},390000,[.92,.88]],
    [{.92:550000,.88:450000,.84:420000},550000,[.92,.88,.84]],
    [{.92:900000,.88:850000,.84:810000,.80:700000},700000,[.92,.88,.84,.80]]
  ]){
    const result=await prepare(sizes);
    assert.deepEqual(result.calls,calls);
    assert.equal(result.converted?.size,expected,result.status);
    assert.equal(result.converted?.name,"story.webp");
  }
});
