/* Render-only legal notes for the Dzen clipboard. Same JSON as the RSS renderer. */
(function (root) {
  "use strict";
  const esc = s => String(s).replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;").replace(/'/g,"&#x27;");
  const skip = new Set("script style code pre figure figcaption nav aside footer button".split(" "));
  const voids = new Set("area base br col embed hr img input link meta param source track wbr".split(" "));
  // Python's Unicode \w and two scoped case-insensitive forms in the
  // reviewed registry. Reject unknown regexp syntax instead of guessing.
  function compile(pattern, global) {
    let flags = "u" + (global ? "g" : "");
    if (pattern.startsWith("(?i:") && pattern.endsWith(")")) {
      pattern = pattern.slice(4,-1); flags += "i";
    }
    pattern = pattern.replace(/\(\?i:Moore\)/g,"[Mm][Oo][Oo][Rr][Ee]")
      .replace(/\[\\w-\]/g,"[\\p{L}\\p{N}_-]")
      .replace(/\\w/g,"[\\p{L}\\p{N}_]");
    if (pattern.includes("(?i:")) throw Error("Неподдерживаемое правило реестра");
    return new RegExp(pattern,flags);
  }
  function rules(data) {
    if (data.schema_version !== 1 || !Array.isArray(data.groups)) throw Error("Неверный реестр");
    return data.groups.flatMap(g => {
      if (!g.id || !g.note || !Array.isArray(g.entities)) throw Error("Неверная запись реестра");
      return g.entities.map(e => ({group:g.id,note:g.note,id:e.id,pattern:compile(e.pattern,true),
        context:e.context_pattern ? compile(e.context_pattern,false) : null}));
    });
  }
  // Input is HTML from the existing escaped Markdown renderer, not arbitrary web HTML.
  function runs(html) {
    const stack=[], result=[];
    const tokens=/<[^>]*>|&(?:#[0-9]+|#x[0-9a-f]+|[a-z][a-z0-9]*);|[^<&]+|[<&]/gi;
    for (const token of html.matchAll(tokens)) {
      const s=token[0], tag=/^<(\/?)([a-z][a-z0-9]*)\b/i.exec(s);
      if (tag) {
        const name=tag[2].toLowerCase();
        if (tag[1]) { for(let i=stack.length-1;i>=0;i--) if(stack[i]===name){stack.length=i;break;} }
        else if (!voids.has(name) && !s.endsWith("/>")) stack.push(name);
      } else if (!s.startsWith("<") && !/^&.*;$/.test(s) && !stack.some(t=>skip.has(t))) {
        result.push({pos:token.index,text:s,heading:stack.some(t=>/^h[1-6]$/.test(t)||t==="table")});
      }
    }
    return result;
  }
  function hits(text, pattern) {
    const urls=[...text.matchAll(/(?:https?:\/\/|www\.)[^\s<>]+/gi)];
    return [...text.matchAll(pattern)].filter(m=>!urls.some(u=>m.index<u.index+u[0].length&&u.index<m.index+m[0].length));
  }
  function annotate(html,title,extra,data) {
    const compiled=rules(data), known=[...new Set(compiled.map(r=>"<p>* "+esc(r.note)+"</p>"))];
    const previous=[];
    for (;;) {
      const end=html.trimEnd(), p=known.find(n=>end.endsWith(n));
      if(!p)break;
      previous.unshift(p);html=end.slice(0,-p.length).replace(/\n+$/,"");
    }
    const visible=runs(html), context=[title,extra,...visible.map(r=>r.text)].join("\n");
    const marked=new Set(),notes=new Map(),positions=new Set();
    const existing=pos=>/^(?:\*|<sup>\*<\/sup>|&#42;)/.test(html.slice(pos));
    for(const r of compiled) {
      if(r.context&&!r.context.test(context))continue;
      if(hits(title,r.pattern).length||hits(extra,r.pattern).length)notes.set(r.group,r.note);
      for(const run of visible) {
        const matches=hits(run.text,r.pattern);
        if(!matches.length)continue;
        notes.set(r.group,r.note);
        if(run.heading||marked.has(r.id))continue;
        marked.add(r.id);
        let end=run.pos+matches[0].index+matches[0][0].length;
        if(existing(end))continue;
        if(end===run.pos+run.text.length) {
          const closing=/^(?:<\/(?:strong|b|em|i)>)+/i.exec(html.slice(end));
          if(closing)end+=closing[0].length;
        }
        if(!existing(end))positions.add(end);
      }
    }
    for(const pos of [...positions].sort((a,b)=>b-a))html=html.slice(0,pos)+"*"+html.slice(pos);
    const paragraphs=[...new Set([...notes.values()].map(n=>"<p>* "+esc(n)+"</p>").concat(previous))];
    return html+(paragraphs.length?"\n"+paragraphs.join("\n"):"");
  }
  async function load() {
    const controller=new AbortController(), timeout=setTimeout(()=>controller.abort(),3500);
    try {
      const response=await fetch("/data/legal_notices.json",{cache:"no-store",signal:controller.signal});
      if(!response.ok)throw Error("HTTP "+response.status);
      const data=await response.json();rules(data);return data;
    } finally {clearTimeout(timeout);}
  }
  const api={annotate,load};
  if(typeof module==="object"&&module.exports)module.exports=api;
  else root.HpiiDzenLegal=api;
})(typeof window==="object"?window:globalThis);
