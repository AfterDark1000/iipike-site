import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync, existsSync } from "node:fs";
import worker from "../src/index.mjs";

const origin="https://hpii-prognoznik-downloads.svuktablet.workers.dev";
const root=new URL("../../",import.meta.url);
for (const [page,platforms] of [
  ["tools/prognoznik/index.html",["chromium","firefox"]],
  ["tools/prognoznik/android/index.html",["chromium","chromium"]]
]) {
  test(page+" uses valid counted routes with visible direct ZIP fallback",async()=>{
    const url=new URL(page,root), html=readFileSync(url,"utf8");
    const pairs=[...html.matchAll(/<a class="(?:guide-download|primary-download|android-inline-download)" href="([^"]+)" rel="noreferrer">[^<]+<\/a><p class="small">[^<]+<a href="([^"]+)" download>Повторить загрузку<\/a>\.<\/p>/g)];
    assert.equal(pairs.length,platforms.length);
    for (const [i,pair] of pairs.entries()) {
      const counted=new URL(pair[1]);
      assert.equal(counted.origin,origin);
      assert.match(counted.pathname,new RegExp("^/download/"+platforms[i]+"/[0-9]+[.][0-9]+[.][0-9]+$"));
      const direct=new URL(pair[2],url);
      assert.equal(direct.protocol,"file:");
      assert.ok(existsSync(direct),"Direct ZIP exists");
      const response=await worker.fetch(new Request(counted,{method:"HEAD"}),{}, {waitUntil(){throw Error("HEAD must not count");}});
      assert.equal(response.status,302);
      assert.equal(response.headers.get("location"),"https://iipike.ru/"+direct.pathname.slice(root.pathname.length));
    }
  });
}
