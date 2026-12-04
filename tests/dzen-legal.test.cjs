const {test}=require("node:test");
const assert=require("node:assert/strict");
const registry=require("../data/legal_notices.json");
const {annotate}=require("../admin/dzen-legal.js");
const mark=(html,title="",extra="")=>annotate(html,title,extra,registry);
test("legal notes preserve title, emphasis, links and existing markers",()=>{
  const input='<h2>Meta</h2><p><strong>Meta</strong> и <em>Instagram</em>. Meta. <a href="https://example.com/Facebook">ссылка</a></p><p>Facebook* и Telegram.</p>';
  const output=mark(input);
  assert.match(output,/<h2>Meta<\/h2><p><strong>Meta<\/strong>\* и <em>Instagram<\/em>\*\./);
  assert.ok(output.includes('href="https://example.com/Facebook"'));
  assert.ok(output.includes("Facebook* и Telegram"));
  assert.equal((output.match(/\*/g)||[]).length,4);
  assert.equal(mark(output),output);
});
test("exact words, contextual Threads, full Durov name and URL exclusion",()=>{
  const ordinary="<p>Moore Threads, moore Threads, MetaX, аMeta, Telegram, WhatsApp, Дуров, https://example.org/Instagram</p>";
  assert.equal(mark(ordinary),ordinary);
  assert.match(mark("<p>Социальная сеть Threads и Павел Дуров.</p>"),/Threads\* и Павел Дуров\*/);
  assert.equal(mark("<p>Threads.</p>"),"<p>Threads.</p>");
  assert.match(mark("<p>Текст.</p>","Meta"),/<p>\* Meta Platforms/);
});
test("table-only mention supplies note without altering table PNG source",()=>{
  const table="<table><tr><td>Instagram</td></tr></table>";
  assert.ok(mark(table).startsWith(table+"\n<p>* "));
  assert.ok(mark("<p>Текст.</p>","","Instagram").includes("<p>* "));
});
test("invalid registry surfaces a failure instead of inventing a note",()=>{
  assert.throws(()=>annotate("<p>Meta</p>","","",{schema_version:2}));
});
