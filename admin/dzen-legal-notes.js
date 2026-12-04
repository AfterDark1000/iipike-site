/* Offline snapshot of data/legal_notices.json; parity is enforced by CI. */
(function (root) {
  "use strict";
  const rules = [{"group":"meta","note":"Meta Platforms Inc. признана экстремистской организацией; её деятельность по реализации социальных сетей Facebook и Instagram запрещена в РФ.","id":"meta","pattern":"(?<![\\w-])Meta(?: Platforms(?: Inc\\.?)?)?(?![\\w-])","context":null},{"group":"meta","note":"Meta Platforms Inc. признана экстремистской организацией; её деятельность по реализации социальных сетей Facebook и Instagram запрещена в РФ.","id":"instagram","pattern":"(?<![\\w-])(?:Instagram|Инстаграм(?:а|е|у|ом)?)(?![\\w-])","context":null},{"group":"meta","note":"Meta Platforms Inc. признана экстремистской организацией; её деятельность по реализации социальных сетей Facebook и Instagram запрещена в РФ.","id":"facebook","pattern":"(?<![\\w-])(?:Facebook|Фейсбук(?:а|е|у|ом)?)(?![\\w-])","context":null},{"group":"threads","note":"Threads — социальная сеть компании Meta Platforms Inc., деятельность которой по реализации Facebook и Instagram запрещена в РФ.","id":"threads","pattern":"(?<![\\w-])(?<!(?i:Moore)\\s)Threads(?![\\w-])","context":"(?i:соцсет|социальн\\w+\\s+сет|\\b(?:Meta|Instagram|Facebook)\\b|микроблог)"},{"group":"durov","note":"30 июля 2026 года Павел Дуров был включён в перечень террористов и экстремистов Росфинмониторинга.","id":"durov","pattern":"(?<![\\w-])(?:Павел|Павла|Павлу|Павлом|Павле)\\s+Дуров(?:а|у|ым|е)?(?![\\w-])|(?<![\\w-])Pavel\\s+Durov(?![\\w-])","context":null}];
  function compile(source) {
    let flags = "gu";
    if (source.startsWith("(?i:") && source.endsWith(")")) {
      source = source.slice(4, -1);
      flags += "i";
    }
    source = source.replace(/\(\?i:Moore\)/g, "[Mm][Oo][Oo][Rr][Ee]")
      .replace(/\[\\w-\]/g, "[\\p{L}\\p{N}_-]")
      .replace(/\\w/g, "[\\p{L}\\p{N}_]");
    return new RegExp(source, flags);
  }
  function matches(text, pattern) {
    const urls = [...text.matchAll(/(?:https?:\/\/|www\.)[^\s<>]+/gi)];
    return [...text.matchAll(compile(pattern))].filter(m =>
      !urls.some(u => m.index < u.index + u[0].length && u.index < m.index + m[0].length));
  }
  function annotate(html, title) {
    try {
      const box = document.createElement("div");
      box.innerHTML = html;
      if (rules.some(rule => [...box.querySelectorAll("p")].some(p => p.textContent === "* " + rule.note))) return html;
      const walker = document.createTreeWalker(box, NodeFilter.SHOW_TEXT);
      const runs = [];
      while (walker.nextNode()) {
        const node = walker.currentNode, parent = node.parentElement;
        if (!parent || parent.closest("script,style,code,pre,figure,figcaption,nav,aside,footer,button")) continue;
        runs.push({node, text:node.data, skipMark:!!parent.closest("h1,h2,h3,h4,h5,h6,table")});
      }
      const context = [title, ...runs.map(r=>r.text)].join("\n");
      const notes = new Map(), marked = new Set(), edits = new Map();
      for (const rule of rules) {
        if (rule.context && !compile(rule.context).test(context)) continue;
        if (matches(title, rule.pattern).length) notes.set(rule.group, rule.note);
        for (const run of runs) {
          const hits = matches(run.text, rule.pattern);
          if (!hits.length) continue;
          notes.set(rule.group, rule.note);
          if (run.skipMark || marked.has(rule.id)) continue;
          marked.add(rule.id);
          const end = hits[0].index + hits[0][0].length;
          if (run.text[end] === "*" || (end === run.text.length && run.node.nextSibling?.textContent?.startsWith("*"))) continue;
          if (!edits.has(run.node)) edits.set(run.node, new Set());
          edits.get(run.node).add(end);
        }
      }
      if (!notes.size) return html;
      for (const [node, positions] of edits) {
        let value = node.data;
        for (const pos of [...positions].sort((a,b)=>b-a)) value = value.slice(0,pos)+"*"+value.slice(pos);
        node.data = value;
      }
      // Dzen receives literal asterisks and ordinary paragraphs, not site-only styles.
      for (const note of notes.values()) {
        const p = document.createElement("p");
        p.textContent = "* " + note;
        box.appendChild(document.createTextNode("\n"));
        box.appendChild(p);
      }
      return box.innerHTML;
    } catch (error) {
      console.warn("HPII_DZEN_LEGAL_NOTES_FAILED", error);
      return html;
    }
  }
  root.HpiiDzenLegalNotes = {annotate};
})(window);
