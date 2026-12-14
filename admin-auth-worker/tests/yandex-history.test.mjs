import test from "node:test";
import assert from "node:assert/strict";
import {pageLabel,rangeSummary} from "../../admin/radar/yandex/history.mjs";
import {makeCatalog} from "../../admin/radar/editorial.mjs";
test("Metika page labels use exact catalog match, no arbitrary link",()=>{
 const cat=makeCatalog([{url:"articles/test/",title:"Заголовок"}],{},null,null);
 assert.deepEqual(pageLabel("/articles/test/",cat),{title:"Заголовок",href:"https://iipike.ru/articles/test/"});
 assert.deepEqual(pageLabel("//attacker.example/articles/test/",cat),{title:null,href:null});
 assert.deepEqual(pageLabel("/articles/unknown/",cat),{title:null,href:null});
 assert.equal(pageLabel("/",cat).title,"Главная");
});
test("Metika custom range preserves unknown days and never sums unique users",()=>{
 const archive={start:"2026-12-01",end:"2026-12-03",rows:[{value:"2026-12-01",metrics:[3,2,8],sampled:false},{value:"2026-12-03",metrics:[4,2,9],sampled:true}]};
 const r=rangeSummary(archive,archive.start,archive.end);
 assert.deepEqual(r.series,[[3,null,4],[2,null,2],[8,null,9]]);
 assert.equal(r.visits,7);assert.equal(r.views,17);assert.equal(r.uniqueVisitors,null);assert.equal(r.observed,2);assert.equal(r.sampled,true);
 assert.equal(rangeSummary(archive,"2026-11-30",archive.end),null);
 assert.equal(rangeSummary(archive,"2026-12-02","2026-12-02").visits,null);
});
