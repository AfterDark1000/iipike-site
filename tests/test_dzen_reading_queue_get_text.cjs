'use strict';
const {test} = require('node:test');
const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');

// Exercise the actual production reader embedded in the workflow.
const workflow = fs.readFileSync(path.join(__dirname, '../.github/workflows/dzen-reading-queue.yml'), 'utf8');
const match = workflow.match(/^\s*const getText = (async \(o, r, path, ref\) => \{[\s\S]*?^\s{14}\});$/m);
assert.ok(match, 'production getText not found');
const buildReader = new Function('github', 'crypto', 'return (' + match[1] + ');');
function fixture(bytes, large = false) {
  const sha = crypto.createHash('sha1').update('blob ' + bytes.length + '\0').update(bytes).digest('hex');
  const blob = {sha, size:bytes.length, encoding:'base64', content:bytes.toString('base64')};
  const meta = {type:'file', ...blob, ...(large ? {encoding:'none',content:''} : {})};
  return {meta, blob};
}
function mock(meta, blob) {
  const calls = [];
  const github = {rest:{
    repos:{getContent:async args => {calls.push(['contents',args]);return {data:meta};}},
    git:{getBlob:async args => {calls.push(['blob',args]);return {data:blob};}}
  }};
  return {read:buildReader(github,crypto), calls};
}
const readArgs = ['AfterDark1000','iipike-site','news.json','fixed-commit'];
test('small Cyrillic file uses one Contents call', async () => {
  const bytes = Buffer.from('{"title":"ХПИИ"}');
  const {meta,blob} = fixture(bytes);
  const {read,calls} = mock(meta,blob);
  assert.equal(await read(...readArgs),bytes.toString());
  assert.equal(calls.length,1);
  assert.equal(calls[0][1].ref,'fixed-commit');
  assert.equal(calls[0][1].headers.accept,'application/vnd.github.object+json');
});
test('large JSON uses immutable blob SHA, including cross-repo catalog', async () => {
  const bytes = Buffer.from(JSON.stringify({text:'Я'.repeat(540000)}));
  assert.ok(bytes.length > 1048576);
  const {meta,blob} = fixture(bytes,true);
  const {read,calls} = mock(meta,blob);
  assert.equal(JSON.parse(await read('AfterDark1000','dzen-telegram-crosspost','editorial_full_catalog.json','main')).text.length,540000);
  assert.deepEqual(calls[1],['blob',{owner:'AfterDark1000',repo:'dzen-telegram-crosspost',file_sha:meta.sha}]);
  assert.equal(calls.length,2);
});
test('empty and line-wrapped base64 are valid', async () => {
  for (const bytes of [Buffer.alloc(0),Buffer.from('Хроники')]) {
    const {meta,blob}=fixture(bytes);
    meta.content=meta.content.replace(/.{4}/g,'$&\n');
    assert.equal(await mock(meta,blob).read(...readArgs),bytes.toString());
  }
});
test('directory and malformed metadata fail closed', async () => {
  for (const meta of [[],{type:'dir'}, {type:'file',size:0,sha:'bad'}]) {
    const {read,calls}=mock(meta,null);
    await assert.rejects(read(...readArgs),/invalid file metadata/);
    assert.equal(calls.length,1);
  }
});
test('truncated or malformed content and mismatched blob identity are rejected', async () => {
  const {meta,blob}=fixture(Buffer.from('abc'),true);
  for (const [bad,reason] of [
    [{...blob,sha:'0'.repeat(40)},/blob metadata mismatch/],
    [{...blob,content:'YQ=='},/invalid or incomplete base64/],
    [{...blob,content:'!!!!'},/invalid or incomplete base64/],
    [{...blob,content:'eHl6'},/blob hash mismatch/],
    [{...blob,encoding:'none'},/unsupported content encoding/]
  ]) await assert.rejects(mock(meta,bad).read(...readArgs),reason);
});
test('invalid UTF-8 fails instead of silently replacing characters', async () => {
  const {meta,blob}=fixture(Buffer.from([0xff]));
  await assert.rejects(mock(meta,blob).read(...readArgs),{code:'ERR_ENCODING_INVALID_ENCODED_DATA'});
});
