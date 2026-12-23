import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync, existsSync } from "node:fs";
import worker from "../src/index.mjs";
const name="prognoznik-hpii-0.5.21-release.zip";
for(const [page,count] of [["index.html",1],["android/index.html",2]])test(page+" links to existing release without requiring Worker deployment",()=>{
 const u=new URL("../../tools/prognoznik/"+page,import.meta.url), html=readFileSync(u,"utf8");
 const urls=[...html.matchAll(/href="((?:\.\.\/)?prognoznik-hpii-0\.5\.21-release\.zip)" download/g)];
 assert.equal(urls.length,count);
 for(const link of urls)assert.ok(existsSync(new URL(link[1],u)));
 assert.match(html,/Скачивания этой версии пока не входят в счётчик/);
});
test("both historical routes and the new eligible route remain valid",async()=>{
 for(const [path,file] of [["chromium/0.4.12","prognoznik-hpii-0.4.12-release.zip"],["firefox/0.4.12","prognoznik-hpii-0.4.12-firefox-release.zip"],["chromium/0.5.21",name]]){
 const r=await worker.fetch(new Request("https://example.com/download/"+path,{method:"HEAD"}),{},{waitUntil(){throw Error("HEAD must not count");}});
 assert.equal(r.status,302); assert.equal(r.headers.get("location"),"https://iipike.ru/tools/prognoznik/"+file);
 }
});
