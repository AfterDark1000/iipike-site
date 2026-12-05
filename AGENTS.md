# Production safety — HPII

For a correction to the title, lead/summary, or other catalog metadata of an existing published article, do not write directly to main. Use a separate branch and a PR. Update the approved source and its news.json row consistently, then regenerate the article and all affected derived outputs using their canonical renderers. Do not change the original publication time, ID, or RSS GUID or re-release the article.

Before committing, run:
- `python3 scripts/sync_archive_pages.py --write`
- `python3 scripts/sync_archive_pages.py --check`
- `python3 scripts/build_home_published.py --check`
- `python3 scripts/build_rubrics.py --check`
- `python3 -m unittest discover -s tests -p 'test_approved_publisher.py' -v`

Review the complete diff, including every paginated archive and rubric page. Include generated changes in the same PR and merge only after passing CI. Also check affected feeds, topic/entity/dossier pages, and the original article; the archive helper deliberately does not write those. Do not weaken existing publication or editorial validation. A scheduled publisher may reconcile only canonical archive/rubric listing drift after its existing safety tests, without changing the source catalog or queue.

If an owner-approved correction already exists in editorial-intake and the current published approved source, verify both against each other and synchronize any stale main editorial_inbox/stories mirror in the same PR. Preserve original revisions in Git history; never silently alter intake records or bypass the published-inbox audit.
