import test from "node:test";
import assert from "node:assert/strict";
import {buildRows, counts, selectRows, STATUS_LABELS, DECISION_LABELS}
  from "../admin/pool/pool-data.mjs";

const sample = {
  schema_version: 1, note: "Read only", items: [
    {sequence: 1, id: "n-1", title: "Первая новость", status: "queued", priority: "normal",
      source_url: "https://example.org/1"},
    {sequence: 2, id: "n-2", title: "ИИ и нейросети", status: "queued", priority: "normal"},
    {sequence: 3, id: "n-3", title: "Короткая история", status: "queued", priority: "normal"},
    {sequence: 4, id: "n-4", title: "Отложенное", status: "queued", priority: "normal"},
    {sequence: 5, id: "n-5", title: "Короткая в работе", status: "in_review", priority: "normal"},
    {sequence: 6, id: "n-6", title: "Принятая", status: "approved", priority: "high"},
    {sequence: 7, id: "n-7", title: "Закрытая", status: "rejected", priority: "normal"},
    {sequence: 58, id: "n-58", title: "Контрразведчики OpenAI", status: "queued", priority: "high",
      article_id: "manual-rewrite"},
  ]
};
const routes = {schema_version:1, items:[
  {pool_id:"n-1",sequence:1,lane:"long",decision:"full"},
  {pool_id:"n-2",sequence:2,lane:"long",decision:"hot"},
  {pool_id:"n-3",sequence:3,lane:"short",decision:"short"},
  {pool_id:"n-4",sequence:4,lane:"hold",decision:"defer"},
  {pool_id:"n-5",sequence:5,lane:"short",decision:"short"},
  {pool_id:"n-6",sequence:6,lane:"long",decision:"hot"},
  {pool_id:"n-7",sequence:7,lane:"hold",decision:"manual"},
  {pool_id:"n-58",sequence:58,lane:"long",decision:"hot"}
]};
const ids = array => array.map(x=>x.sequence);

test("combines approved routing without modifying source data", () => {
  const frozen = JSON.stringify([sample, routes]);
  const rows = buildRows(sample, routes);
  assert.equal(rows.length, 8);
  assert.equal(rows[7].decision, "hot");
  assert.equal(rows[7].article_id, "manual-rewrite");
  assert.equal(JSON.stringify([sample,routes]), frozen);
  assert.equal(STATUS_LABELS.approved, "Согласована");
  assert.equal(DECISION_LABELS.defer, "Отложена");
});

test("separates active, completed, and sorter lanes", () => {
  const rows = buildRows(sample, routes), n = counts(rows);
  assert.deepEqual(n,{all:8,queued:5,in_review:1,approved:1,rejected:1,
    active:6,bomb:0,hot:2,review:0,full:1,short:2,hold:1});
  assert.deepEqual(ids(selectRows(rows,{view:"active"})),[2,58,1,3,5,4]);
  assert.deepEqual(ids(selectRows(rows,{view:"hot"})),[2,58]);
  assert.deepEqual(ids(selectRows(rows,{view:"short"})),[3,5]);
  assert.deepEqual(ids(selectRows(rows,{view:"hold"})),[4]);
  assert.deepEqual(ids(selectRows(rows,{view:"history"})),[6,7]);
  assert.deepEqual(ids(selectRows(rows,{view:"work"})),[5]);
});

test("supports FIFO, newest-first, sequence and Russian-language search", () => {
  const rows = buildRows(sample, routes);
  assert.deepEqual(ids(selectRows(rows,{view:"active",sort:"fifo"})),[1,2,3,4,5,58]);
  assert.deepEqual(ids(selectRows(rows,{view:"active",sort:"new"})),[58,5,4,3,2,1]);
  assert.deepEqual(ids(selectRows(rows,{view:"all",search:"#58"})),[58]);
  assert.deepEqual(ids(selectRows(rows,{view:"all",search:"контрразведчики"})),[58]);
  assert.deepEqual(ids(selectRows(rows,{view:"all",search:"MANUAL-REWRITE"})),[58]);
  assert.deepEqual(ids(selectRows(rows,{view:"all",search:"отсутствует"})),[]);
});

test("rejects malformed input and mismatched routing instead of inventing statuses", () => {
  assert.throws(()=>buildRows({}, routes), /site_news_pool/);
  assert.throws(()=>buildRows(sample, {}), /editorial_routing/);
  assert.throws(()=>buildRows(sample, {schema_version:1, items:[
    {pool_id:"n-58",sequence:999,lane:"long",decision:"hot"}
  ]}), /Несоответствие/);
  assert.throws(()=>buildRows({...sample,items:[sample.items[0],sample.items[0]]},routes),
    /Повтор новости/);
});

test("promoted linked primary stays linked and appears in hot filter", () => {
  const pool = {...sample,items:sample.items.map(x=>x.sequence===1?{...x,priority:"high"}:x)};
  const routing = {...routes,items:routes.items.map(x=>x.sequence===1?{...x,decision:"linked_primary",group:"group_a",group_primary:1}:x)};
  const rows = buildRows(pool,routing);
  assert.equal(rows[0].decision,"linked_primary");
  assert.equal(rows[0].group,"group_a");
  assert.equal(rows[0].group_primary,1);
  assert.deepEqual(ids(selectRows(rows,{view:"hot"})),[1,2,58]);
  assert.equal(counts(rows).hot,3);
});


test("bombs and ready reviews are separate, priority order is preserved", () => {
  const routing = {...routes,items:routes.items.map(x=>x.sequence===1?{...x,decision:"linked_primary",group:"review_a",group_primary:1}:x.sequence===58?{...x,decision:"bomb"}:x)};
  const rows = buildRows(sample,routing);
  assert.deepEqual(ids(selectRows(rows,{view:"active"})),[58,2,1,3,5,4]);
  assert.deepEqual(ids(selectRows(rows,{view:"bomb"})),[58]);
  assert.deepEqual(ids(selectRows(rows,{view:"review"})),[1]);
  assert.equal(counts(rows).bomb,1);
  const promoted=buildRows({...sample,items:sample.items.map(x=>x.sequence===1?{...x,priority:"bomb"}:x)},routing);
  assert.deepEqual(ids(selectRows(promoted,{view:"bomb"})),[1,58]);
  assert.equal(promoted[0].decision,"linked_primary");
});

 test("priority view uses event date rather than arrival sequence", () => {
  const pool = {...sample,items:sample.items.map(x=>({...x,added_at:"2026-12-10T06:00:00Z",...(x.sequence===2?{event_date:"2026-12-01"}:x.sequence===58?{summary:"9 декабря: новость"}:{})}))};
  assert.deepEqual(ids(selectRows(buildRows(pool,routes),{view:"hot"})),[58,2]);
});
