"""Safety checks for the read-only editorial overview on GitHub Pages."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
ADMIN = ROOT / "admin" / "index.html"


class AdminOverviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = ADMIN.read_text(encoding="utf-8")

    def test_published_queue_uses_current_journal_heading(self):
        import subprocess
        import re
        script = re.search(r'function section\(md,from\).*?\n', self.html).group(0)
        script += re.search(r'function siteRows\(md,mode\).*?\n', self.html).group(0)
        # The first line of siteRows selects the journal section.
        script += 'return seg;}\n'
        script += """
const assert = require('node:assert/strict');
for (const heading of ['## Опубликованы через site-first — новые сверху', '## Уже опубликованы']) {
  const md = '## Следующие выпуски\\nold\\n' + heading + '\\narticle\\n## Что означают статусы\\nend';
  assert.equal(siteRows(md, 'done'), heading + '\\narticle');
}
"""
        subprocess.run(['node', '-'], input=script, text=True, check=True)

    def test_dzen_rich_copy_strikethrough_and_safe_links(self):
        import subprocess
        script = self.html[self.html.index("function escapeHtml(s)"):self.html.index("function textBlocks(s)")]
        script += """
const assert = require('node:assert/strict');
assert.equal(inlines('После этого ~~карета опять превратится в тыкву~~ новое'), 'После этого <del>карета опять превратится в тыкву</del> новое');
assert.equal(inlines('~~<script> **старое**~~'), '<del>&lt;script&gt; <strong>старое</strong></del>');
assert.ok(inlines('[ссылка](https://example.org/~~keep~~?a=1&b=2)').includes('href="https://example.org/~~keep~~?a=1&amp;b=2"'));
assert.ok(!inlines('[ссылка](javascript:alert(1))').includes('<a '));
"""
        subprocess.run(["node", "-"], input=script, text=True, check=True)
        editor = (ROOT / "admin/article-edit/index.html").read_text(encoding="utf-8")
        self.assertIn('data-wrap="~~"', editor)

    def test_dashboard_has_real_git_sources(self):
        self.assertIn("raw.githubusercontent.com/AfterDark1000/iipike-site/editorial-intake/editorial_inbox/", self.html)
        self.assertIn('QUEUE_STATUS.md', self.html)
        self.assertIn('DZEN_QUEUE.md', self.html)
        self.assertIn("Публикация Дзена не подтверждена", self.html)

    def test_read_only_and_not_indexed(self):
        self.assertIn('name="robots" content="noindex,nofollow,noarchive"', self.html)
        self.assertIn('src="/admin/auth/gate.js"', self.html)
        self.assertIn("html:not(.hpii-authorized)", self.html)
        self.assertNotIn("GitHub Pages нет авторизации", self.html)
        self.assertNotIn("публичная страница по прямой ссылке", self.html)
        gate = (ROOT / "admin/auth/gate.js").read_text(encoding="utf-8")
        self.assertNotIn("Исходники сайта публичны", gate)
        self.assertNotIn("Один вход для всех разделов", gate)
        archive = (ROOT / "registry/index.html").read_text(encoding="utf-8")
        self.assertNotIn("открытая страница GitHub Pages", archive)
        self.assertNotIn('href="https://github.com/AfterDark1000/dzen-telegram-crosspost/blob/main/editorial_archive.json"', archive)
        self.assertNotIn("github_pat_", self.html)
        self.assertNotIn("api.github.com/repos/", self.html)
        self.assertNotIn('method="post"', self.html.lower())
        # Owner mutations are restricted to the authenticated gateway.
        self.assertEqual(self.html.count('method:"POST"'), 2)
        self.assertIn('window.HpiiAdminAuth.fetchApi("/api/urgent-publication"', self.html)
        self.assertIn('window.HpiiAdminAuth.fetchApi("/api/dzen-link"', self.html)
        self.assertIn("localStorage.setItem(MARKS_KEY", self.html)
        self.assertIn("Отметки для Дзена сохраняются только в текущем браузере", self.html)
        self.assertIn("https://raw.githubusercontent.com/AfterDark1000/iipike-site/editorial-intake/", self.html)
        self.assertNotIn('url.replace(/^https:', self.html)

    def test_browser_clients_use_custom_gateway(self):
        gate = (ROOT / "admin/auth/gate.js").read_text(encoding="utf-8")
        footer = (ROOT / "assets/social-footer.js").read_text(encoding="utf-8")
        self.assertIn('new HpiiAdminAuth("https://auth.iipike.ru")', gate)
        self.assertIn('new m.HpiiAdminAuth("https://auth.iipike.ru")', footer)
        for script in (gate, footer):
            self.assertNotIn("https://hpii-admin-gateway.svuktablet.workers.dev", script)

    def test_manual_cover_is_owner_only_and_uses_exact_waiting_story(self):
        self.assertIn('type==="problem"&&!o.cover', self.html)
        self.assertIn('window.HpiiManualCover.open(sid,o.title)', self.html)
        self.assertIn('id="manualCoverDialog"', self.html)
        script=(ROOT/"admin/manual-cover.js").read_text(encoding="utf-8")
        self.assertIn('canvas.toBlob',script)
        self.assertIn('id+".webp"',script)
        self.assertIn('window.HpiiAdminAuth.fetchApi("/api/manual-cover"',script)
        self.assertIn('result.status!=="cover_attached"',script)
        self.assertNotIn("api.github.com",script)
        self.assertNotIn("publish",script.split("const messages=")[0])

    def test_manual_dzen_link_uses_published_article_and_canonical_mapping(self):
        for phrase in ('id="dzenLinkDialog"', 'o.sitePublished&&o.id&&!canonicalLinks.has(o.id)',
                       'window.HpiiAdminAuth.fetchApi("/api/dzen-link"',
                       'res.status==="linked"', 'canonicalLinks.set(r.id,r.site_first_dzen_url)'):
            self.assertIn(phrase, self.html)

    def test_existing_release_files_untouched(self):
        self.assertTrue((ROOT / ".github/workflows/site-first-scheduled-release.yml").is_file())
        self.assertTrue((ROOT / ".github/workflows/dzen-reading-queue.yml").is_file())

    def test_dzen_mark_controls_and_live_catalog(self):
        for phrase in ("В отложенных", "Уже опубликована", "Вернуть в список",
                       "published_observed_in_feed", "reconcileDzenCatalog"):
            self.assertIn(phrase, self.html)

    def test_approved_editorial_updates_trigger_dzen_queue_even_without_workflow_on_intake_branch(self):
        dzen = (ROOT / ".github/workflows/dzen-reading-queue.yml").read_text(encoding="utf-8")
        self.assertIn("workflow_run:", dzen)
        self.assertIn("HPII — editorial text + cover inbox (VALIDATION + SAFE QUOTE FIX)", dzen)
        self.assertIn("HPII — approved autonomous story/cover to editorial queue (NO DIRECT PUBLICATION)", dzen)
        self.assertIn("github.event.workflow_run.head_branch == 'main'", dzen)
        self.assertIn("async function generateFromFreshHead()", dzen)
        self.assertIn("await generateFromFreshHead()", dzen)
        self.assertIn("github.event.workflow_run.conclusion == 'success'", dzen)
        self.assertIn("github.event.workflow_run.head_branch == 'editorial-intake'", dzen)
        self.assertIn("branches: [main]", dzen)
        self.assertNotIn("branches: [main, editorial-intake]", dzen)
        self.assertIn("workflow_dispatch:", dzen)

    def test_site_publication_dispatches_dzen_queue_only_after_confirmed_release(self):
        release = (ROOT / ".github/workflows/site-first-scheduled-release.yml").read_text(
            encoding="utf-8"
        )
        self.assertIn("actions: write", release)
        self.assertIn("id: release", release)
        self.assertIn("set -o pipefail", release)
        self.assertIn("ONE_RELEASE_REQUESTED:", release)
        self.assertIn("steps.release.outputs.published == 'true'", release)
        self.assertIn("steps.release.outcome == 'success'", release)
        self.assertIn("github.rest.actions.createWorkflowDispatch", release)
        self.assertIn("workflow_id: 'dzen-reading-queue.yml'", release)

    def test_owner_urgent_publication_controls(self):
        self.assertIn("Сайт сейчас", self.html)
        self.assertIn("Сайт + Дзен сейчас", self.html)
        self.assertIn('"site_dzen_now"', self.html)
        self.assertIn("dzen_requested_site_failed", self.html)
        self.assertIn(".item-queue,.item-problem,.item-done{grid-template-columns:minmax(0,1fr) minmax(0,auto)", self.html)
        self.assertIn("max-width:min(520px,46vw)", self.html)
        self.assertIn("Дзен без 12 ч", self.html)
        self.assertIn('/api/urgent-publication', self.html)
        self.assertIn('window.confirm(prompt+', self.html)

    def test_dzen_tools_present(self):
        for label in ("Копировать заголовок", "Копировать текст с оформлением",
                      "Скачать выбранные обложки ZIP"):
            self.assertIn(label, self.html)
        for removed_id in ('id="copySelected"', 'id="copyPlain"'):
            self.assertNotIn(removed_id, self.html)

    def test_dzen_table_downloads_are_local_and_separate_from_clipboard(self):
        for phrase in ('src="/admin/dzen-tables.js"', 'id="tableDownloads"',
                       "Скачать таблицу ", "Скачать все таблицы ZIP",
                       "HpiiDzenTables.splitMarkdown", "HpiiDzenTables.pngFiles",
                       "showTableDownloads(activeStory)", "HpiiDzenTables.tableHtml"):
            self.assertIn(phrase, self.html)
        renderer = (ROOT / "admin/dzen-tables.js").read_text(encoding="utf-8")
        self.assertIn('canvas.toBlob', renderer)
        self.assertIn('"image/png"', renderer)
        self.assertNotIn("fetch(", renderer)
        self.assertNotIn("http://", renderer)
        self.assertNotIn("https://", renderer)

    def test_dzen_inline_illustrations_are_separate_from_cover(self):
        for phrase in ("Иллюстрации ↓", "ДОПОЛНИТЕЛЬНЫЕ ИЛЛЮСТРАЦИИ · БЕЗ ОБЛОЖКИ",
                       "Скачать все иллюстрации ZIP", ".article-text img[src]",
                       "/assets/editorial/inline/", "downloadIllustrationsZip",
                       "sitePublished:num===1||num===3",
                       "Обложка в этот список не входит"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.html)
        self.assertIn("if(o.sitePublished)", self.html)
        self.assertIn("main/articles/", self.html)
        self.assertIn("Опубликованная HTML-страница статьи пока не найдена", self.html)

    def test_dzen_controls_are_grouped_and_illustration_gallery_is_compact(self):
        for phrase in ('" item-dzen"', '"action-status"', '"action-primary"',
                       '"action-assets"', '"action-link"', 'Текст для Дзена',
                       'repeat(5,minmax(0,1fr))', 'height:104px',
                       'padding:12px 16px', 'max-width:min(1160px,96vw)',
                       '@media(max-width:900px)', '@media(max-width:560px)'):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.html)
        self.assertIn('el("button","small primary","Текст для Дзена")', self.html)
        self.assertIn('background:#f1f7f5', self.html)
        self.assertIn('border-right:1px solid var(--line)', self.html)

    def test_copyeditor_handoff_opens_the_exact_revision_and_previews_markdown(self):
        corrector = (ROOT / "admin" / "auto-corrector" / "index.html").read_text(encoding="utf-8")
        editor = (ROOT / "admin" / "auto-editor" / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="main-editor-link"', corrector)
        self.assertIn('"/admin/auto-editor/?article="+encodeURIComponent(item.article_id)', corrector)
        self.assertIn('if(key==="article_markdown")', corrector)
        self.assertIn('function rich(parent,content)', corrector)
        self.assertIn('function safeUrl(value)', corrector)
        self.assertNotIn("innerHTML", corrector)
        self.assertIn('new URLSearchParams(window.location.search).get("article")', editor)
        self.assertIn('rows.find(x=>x.doc?.article_id===requestedArticle', editor)
        self.assertIn('if(requestedRow)void choose(requestedRow.name)', editor)

    def test_mobile_rich_copy_has_honest_fallback_and_accessible_feedback(self):


        for phrase in ('id="copyFeedback"',
                       'role="status"', 'aria-live="polite"',
                       'function copyFormattedSelection()', 'document.execCommand("copy")',
                       '"text/html":new Blob([activeStory.html]',
                       '"text/plain":new Blob([plain]',
                       'function plainPreview()', 'var method=await copyArticleRich()',
                       'Скопирован только обычный текст',
                       'Сохранит ли Дзен оформление'):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.html)
        self.assertNotIn('await copy(activeStory.markdown,activeStory.html)', self.html)
        self.assertNotIn('await navigator.clipboard.writeText(text)}', self.html)


class AdminEditorialGatewayTests(unittest.TestCase):
    def test_editorial_panels_do_not_use_the_anonymous_github_api(self):
        editor = (ROOT / "admin" / "auto-editor" / "index.html").read_text(encoding="utf-8")
        corrector = (ROOT / "admin" / "auto-corrector" / "index.html").read_text(encoding="utf-8")
        client = (ROOT / "admin" / "auth" / "hpii-auth-client.js").read_text(encoding="utf-8")
        worker = (ROOT / "admin-auth-worker" / "src" / "index.mjs").read_text(encoding="utf-8")

        self.assertNotIn("api.github.com/repos/", editor)
        self.assertNotIn("api.github.com/repos/", corrector)
        self.assertIn('listEditorialFiles("drafts")', editor)
        self.assertIn('listEditorialFiles("copyedits")', corrector)
        self.assertIn('addEventListener("hpii-admin-authorized",loadCandidates)', corrector)
        self.assertIn("async listEditorialFiles(kind)", client)
        self.assertIn("async readEditorialRecord(path)", client)
        self.assertIn('url.pathname==="/api/editorial-files"', worker)
        self.assertIn('url.pathname==="/api/editorial-record"', worker)
        self.assertIn('githubJson("/contents/"+config.path+"?ref=editorial-intake",env)', worker)
        self.assertIn('EDITORIAL_RECORD_FOLDERS.has(match[1])', worker)


    def test_cover_queue_positions_require_new_journal_format(self):
        html = ADMIN.read_text(encoding="utf-8")
        self.assertIn('coverOrderKnown:section(md[0],"## Требуют внимания").includes',html)
        self.assertIn('coverPosition:ordered&&isWaiting?++coverNo:null',html)
        self.assertIn('Поступление текста:',html)
        self.assertIn('№ 1 — первая',html)
        self.assertIn('порядок обложек пока не подтверждён',html)
        self.assertIn('if(mode==="attention"&&!seg.includes',html)


if __name__ == "__main__":
    unittest.main()
