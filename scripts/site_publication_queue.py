#!/usr/bin/env python3
"""Private, two-hour-spaced HPII site-first publication queue.

The approved article and original cover remain ONLY on editorial-intake
until selected for a public release. A GitHub cron examines the private
production branch metadata and publishes at most ONE due story per run.

No pages, RSS entries, sitemap URLs or news.json rows are created by
the mere delivery of a cover. Publication is an explicit scheduled step.
"""
import datetime as dt
import json
import os
from pathlib import Path
import re
import sys
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from scripts.site_first_release_pr import (
    COVER, IMAGE_EXTS, STABLE_ID, STORY, GH_REPO, ArticleStageRejected,
    exists_at, git, release_one, safe_git_blob_at, verified_manual_reissue,
)
from scripts.site_related import catalog_entries, validate_links, explicit_site_crosslinks
from scripts.site_rich_text import markdown_to_blocks, validate_blocks, IMAGE_SOURCE

SITE_TZ = ZoneInfo("Asia/Yekaterinburg")
INTERVAL = dt.timedelta(minutes=120)
# Automatic recovery ends at the exact Gemini article (not a backlog count).
# The one-off ordered catch-up worker can accelerate the preceding articles.
# After Gemini is in public news.json, the ordinary 120-minute cadence resumes.
RECOVERY_INTERVAL = dt.timedelta(minutes=30)
RECOVERY_TARGET = "google-gemini-for-healthcare-20261110"
RECOVERY_UNTIL = dt.datetime(2026, 11, 12, 14, 0, tzinfo=dt.timezone.utc)
QUIET_START_HOUR = 1  # Inclusive, local time in Ust-Katav / Yekaterinburg
QUIET_END_HOUR = 7    # Exclusive: automatic releases resume from 07:00
QUEUE_REF = "origin/editorial-intake"
MAIN_REF = "origin/main"


def release_interval(now, pending_count, pending_ids=()):
    """Keep recovery only while the designated Gemini article is pending."""
    if now.tzinfo is None:
        raise ValueError("Release interval needs an aware clock")
    if (now.astimezone(dt.timezone.utc) < RECOVERY_UNTIL
            and RECOVERY_TARGET in pending_ids):
        return RECOVERY_INTERVAL
    return INTERVAL


def in_quiet_hours(moment):
    """Return whether automatic publication is paused, in local site time.

    The interval is [01:00, 07:00) in Asia/Yekaterinburg, regardless of UTC
    cron timing. Human-approved urgent overrides remain an explicit exception.
    """
    if moment.tzinfo is None:
        raise ValueError("Night-window check requires an offset-aware time")
    hour = moment.astimezone(SITE_TZ).hour
    return QUIET_START_HOUR <= hour < QUIET_END_HOUR


def parse_slot(value):
    """Accept exactly an explicit Ekaterinburg local-time publication slot."""
    if not isinstance(value, str) or not re.fullmatch(
            r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+05:00", value):
        raise ValueError("site_publish_at must be YYYY-MM-DDTHH:MM:SS+05:00")
    value_dt = dt.datetime.fromisoformat(value)
    if value_dt.utcoffset() != dt.timedelta(hours=5):
        raise ValueError("site_publish_at is not in Yekaterinburg time")
    return value_dt.astimezone(dt.timezone.utc)


def _utc(value):
    stamp = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    if stamp.utcoffset() is None:
        raise ValueError("Missing timezone offset")
    return stamp.astimezone(dt.timezone.utc)


def _last_change(ref, path):
    """Stable first arrival of an editorial component, not its last correction.

    Once a story and its cover entered the queue, technical fixes must not
    silently move the article behind newer material. Kept as _last_change
    for compatibility with existing queue-order tests and imports.
    """
    history = git("log", "--diff-filter=A", "--reverse",
                  "--format=%cI", ref, "--", path).stdout.strip()
    if history:
        return _utc(history.splitlines()[0])
    # Defensive fallback for unusual histories where the file addition has
    # been squashed away; fail closed if there is no history at all.
    last = git("log", "-1", "--format=%cI", ref, "--", path).stdout.strip()
    if not last:
        raise ValueError("Could not determine first arrival of " + path)
    return _utc(last)


def latest_site_first_publication(rows, *, main_ref=MAIN_REF):
    """Return last QUEUED release; fixed-time releases never reset this clock.

    Legacy site-first records without a mode remain standard queue releases.
    """
    latest = None
    for row in rows:
        sid = row.get("id", "")
        if not isinstance(sid, str) or not STABLE_ID.fullmatch(sid):
            continue
        # Timed articles publish independently and must not delay the next
        # ordinary/priority two-hour release. Legacy rows count as standard.
        if row.get("site_release_mode") == "timed":
            continue
        # The original historical imports have content/approved sources,
        # but only new site-first stories have an editorial_inbox source in main.
        if not exists_at(main_ref, f"editorial_inbox/stories/{sid}.json"):
            continue
        stamp = row.get("published_at_utc")
        if not isinstance(stamp, str) or not stamp:
            continue
        time = _utc(stamp)
        if latest is None or time > latest:
            latest = time
    return latest


def ready_items(ref=QUEUE_REF, *, main_ref=MAIN_REF):
    """Read the Git tree, not webhook file arrays or arbitrary user-supplied IDs."""
    tree = git("ls-tree", "-r", "--name-only", ref, "--",
               "editorial_inbox/stories", "editorial_inbox/covers",
               "editorial_inbox/illustrations").stdout
    available = set(tree.splitlines())
    stories, covers = set(), {}
    for path in tree.splitlines():
        st = STORY.fullmatch(path)
        im = COVER.fullmatch(path)
        if st:
            stories.add(st[1])
        elif im:
            covers.setdefault(im[1], []).append(path)
    ready = []
    for sid in sorted(stories):
        try:
            source = f"editorial_inbox/stories/{sid}.json"
            # A public page normally means the article is already released.
            # The only exception is the one human-approved replacement of
            # the withdrawn counterintelligence story. The publisher verifies
            # the same historical blobs again before touching any public file.
            if (exists_at(main_ref, f"articles/{sid}/index.html")
                    and not verified_manual_reissue(sid, ref, main_ref)):
                continue
            matched = covers.get(sid, [])
            if not matched:
                print("AWAITING_COVER:", sid, flush=True)
                continue
            if len(matched) != 1:
                raise ValueError("Multiple covers for " + sid)
            raw = safe_git_blob_at(ref, source)
            if len(raw) > 128_000:
                raise ValueError("Overlarge pending editorial story: " + sid)
            story = json.loads(raw)
            if (not isinstance(story, dict) or story.get("id") != sid or
                    story.get("status") != "editor_approved" or
                    story.get("approved_by") != "human_editor"):
                raise ValueError("Unapproved or inconsistent pending story: " + sid)
            # A malformed approved Markdown article must not repeatedly block
            # every other ready story at each scheduled run. The full publisher
            # still revalidates the selected article before any publication.
            try:
                blocks = (markdown_to_blocks(story["article_markdown"])
                          if "article_markdown" in story else story.get("paragraphs", []))
            except (ValueError, TypeError) as exc:
                print("BLOCKED_INVALID_MARKDOWN:", sid, str(exc), flush=True)
                continue
            illustrations = []
            for block in blocks:
                if block["type"] != "image":
                    continue
                image_path = block["src"]
                match = IMAGE_SOURCE.fullmatch(image_path)
                if match is None or match.group("story") != sid:
                    raise ValueError("Illustration ID mismatch in " + sid)
                illustrations.append("editorial_inbox/" + image_path)
            missing = [name for name in illustrations if name not in available]
            if missing:
                print("AWAITING_ILLUSTRATIONS:", sid, ", ".join(missing), flush=True)
                continue
            # Do not let one stale optional Dzen crosslink stop the entire queue.
            # This is only a scheduling filter, NOT a waiver of publication checks:
            # the approved publisher still validates every related reference.
            related = story.get("related_dzen_ids", [])
            if related or story.get("site_crosslinks"):
                try:
                    # Published site records, not guessed Dzen publication IDs,
                    # authorize site-only link translations.
                    links = explicit_site_crosslinks(
                        story, json.loads(safe_git_blob_at(main_ref, "news.json"))
                    )
                    validate_links(related, catalog_entries(ROOT),
                                   site_crosslinks=links)
                except ValueError as exc:
                    if not str(exc).startswith("Unverified Dzen article reference: "):
                        raise
                    print("BLOCKED_UNVERIFIED_DZEN_REFERENCE:", sid, str(exc), flush=True)
                    continue
            if "site_queue" in story and story["site_queue"] != "priority":
                raise ValueError("site_queue must be priority or absent")
            if "site_queue" in story and "site_publish_at" in story:
                raise ValueError("Choose priority or fixed-time release, not both")
            earliest = parse_slot(story["site_publish_at"]) if "site_publish_at" in story else None
            lane = ("timed" if earliest else
                    "priority" if story.get("site_queue") == "priority" else "standard")
            ready_at = max(_last_change(ref, path) for path in
                           [source, matched[0], *illustrations])
            ready.append({
                "id": sid, "ready_at": ready_at, "not_before": earliest,
                "cover": matched[0], "lane": lane,
            })
        except (ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
            print("BLOCKED_INVALID_STORY:", sid,
                  " ".join(str(exc).split())[:350], flush=True)
            continue
    return sorted(ready, key=lambda x: (x["ready_at"], x["id"]))



def published_collision(story, published):
    """Return an article with the same identity or headline, not the source.

    Multiple independent stories can legitimately cite ONE press release.
    Source reuse is never a duplicate signal on its own. This mirrors the
    strict publisher guard without weakening ID/headline protection.
    """
    if not isinstance(story, dict):
        raise ValueError("Expected editorial story object, not a list")
    title = story.get("title")
    sid = story.get("id")
    for row in published:
        if sid and row.get("id") == sid:
            return row
        if (isinstance(title, str) and isinstance(row.get("title"), str)
                and row["title"].casefold() == title.casefold()):
            return row
    return None


def without_published_collisions(items, published, *, source_ref):
    """Exclude editorial items that the publisher would reject as duplicates.

    Leave the immutable editorial originals untouched and show a diagnostic
    so a single bad head item cannot stall every later approved release.
    """
    eligible = []
    for item in items:
        story_path = f"editorial_inbox/stories/{item['id']}.json"
        story = json.loads(safe_git_blob_at(source_ref, story_path))
        duplicate = published_collision(story, published)
        if duplicate:
            print("BLOCKED_ALREADY_PUBLISHED_DUPLICATE:",
                  item["id"], "matches", duplicate.get("id"), flush=True)
            continue
        eligible.append(item)
    return eligible


def select_publishable_item(items, rows, now, *, source_ref,
                            target=None, urgent=False):
    """Skip/record article-specific preflight defects; release at most ONE.

    Source and cover remain immutable in editorial-intake. A quarantine
    marker blocks the same broken version on future cycles and becomes stale
    automatically when editorial content or validator code changes.
    Infrastructure errors are never treated as bad articles.
    """
    from scripts.site_release_quarantine import (
        existing_error, preflight_article, record_article_error)
    remaining = list(items)
    while remaining:
        item = select_one(remaining, rows, now, target=target, urgent=urgent)
        if item is None:
            return None
        problem = existing_error(source_ref, item)
        if problem is not None:
            print("BLOCKED_ARTICLE_ERROR:", item["id"],
                  problem.get("reason", "Already quarantined"), flush=True)
        else:
            try:
                preflight_article(source_ref, item, rows)
            except (ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
                # Persist first, so a failed API operation cannot quietly
                # drop an article from the queue without a visible incident.
                reason = " ".join(str(exc).split())[:350]
                record_article_error(source_ref, item, exc)
                print("BLOCKED_ARTICLE_ERROR:", item["id"], reason, flush=True)
            else:
                return item
        if target:
            raise ValueError("Requested article is blocked by validation; "
                             "no unrelated article released")
        remaining = [x for x in remaining if x["id"] != item["id"]]
    return None


def select_one(items, rows, now, *, target=None, urgent=False):
    """Three independent lanes: timed > priority > standard.

    A timed release has an independent clock. Priority and standard share
    one 120-minute publication clock; priority wins their next common slot.
    Every lane remains strictly approval+cover validated before selection.
    """
    if now.tzinfo is None:
        raise ValueError("Scheduled check needs an offset-aware time")
    now = now.astimezone(dt.timezone.utc)
    if urgent and not target:
        raise ValueError("Urgent override requires an exact editorial story ID")
    if target and (not isinstance(target, str) or len(target) > 72 or
                   not STABLE_ID.fullmatch(target)):
        raise ValueError("Invalid exact story ID")
    if target and not any(item["id"] == target for item in items):
        raise ValueError("Requested story is not approved, cover-ready and unpublished")

    if urgent:
        # Historical owner-confirmed force-now remains available, independent
        # from the *new* priority queue. Only exact-ID verified requests use it.
        return next(item for item in items if item["id"] == target)

    eligible = [item for item in items if now >= item["ready_at"]]
    # Fixed-time articles do not wait for the queue interval OR its night
    # pause. They become due as soon as their requested moment has passed.
    due_timed = sorted(
        (item for item in eligible
         if item.get("lane", "timed" if item.get("not_before") else "standard") == "timed"
         and item.get("not_before") and item["not_before"] <= now),
        key=lambda item: (item["not_before"], item["ready_at"], item["id"]),
    )
    if due_timed:
        chosen = due_timed[0]
        if target and chosen["id"] != target:
            raise ValueError(
                "Nonurgent exact-ID request cannot bypass the next due "
                "fixed-time article: " + chosen["id"])
        return chosen

    if in_quiet_hours(now):
        print("QUIET_HOURS_WAIT: Standard and priority queues paused "
              "01:00–07:00 Asia/Yekaterinburg; timed releases remain eligible",
              flush=True)
        return None

    # Queues (priority + standard) share one clock, unaffected by timed posts.
    queued = [
        item for item in eligible
        if item.get("lane", "timed" if item.get("not_before") else "standard")
        in ("priority", "standard")
    ]
    queued.sort(key=lambda item: (
        0 if item.get("lane", "standard") == "priority" else 1,
        item["ready_at"], item["id"],
    ))
    if not queued:
        return None
    last = latest_site_first_publication(rows)
    spacing = release_interval(now, len(queued), [i["id"] for i in queued])
    if last and now < last + spacing:
        print("SPACING_WAIT until", (last + spacing).isoformat(),
              "recovery=" + str(spacing == RECOVERY_INTERVAL), flush=True)
        return None
    chosen = queued[0]
    if target and chosen["id"] != target:
        raise ValueError(
            "Nonurgent exact-ID request cannot bypass the next due "
            "queue article: " + chosen["id"] + " (requested " + target + ")"
        )
    return chosen


def main():
    if os.environ.get("GITHUB_REPOSITORY") != GH_REPO:
        raise ValueError("Unexpected repository for scheduled site release")
    # Only this dedicated workflow has permission to publish. A cover
    # event is read-only and cannot call this command with this token.
    if os.environ.get("HPII_SITE_FIRST_SCHEDULER") != "1" or \
            os.environ.get("HPII_SITE_FIRST_AUTOPUBLISH") != "1":
        raise ValueError("Scheduled publisher is not explicitly authorized")
    target = os.environ.get("HPII_TARGET_STORY_ID", "").strip() or None
    urgent = os.environ.get("HPII_URGENT_STORY", "false").lower() == "true"
    inspect_only = os.environ.get("HPII_QUEUE_INSPECT_ONLY", "false").lower() == "true"
    if inspect_only and os.environ.get("GITHUB_EVENT_NAME") != "workflow_dispatch":
        raise ValueError("Read-only inspection may only be selected manually")
    if urgent and inspect_only:
        raise ValueError("Cannot combine urgent release and read-only inspection")
    if urgent and os.environ.get("GITHUB_EVENT_NAME") != "workflow_dispatch":
        if (os.environ.get("GITHUB_EVENT_NAME") != "push" or
                os.environ.get("HPII_VERIFIED_PUSH_URGENT") != "true" or
                not target):
            raise ValueError(
                "Urgency override requires manual workflow dispatch or "
                "a verified owner-authored, exact-ID urgent push")
    git("fetch", "origin", "editorial-intake", "main")
    source_ref = git("rev-parse", QUEUE_REF).stdout.strip()
    rows = json.loads(Path("news.json").read_text(encoding="utf-8"))
    # Refresh the live production index, not the potentially stale local main.
    live = json.loads(safe_git_blob_at(MAIN_REF, "news.json"))
    pending = without_published_collisions(ready_items(source_ref), live,
                                           source_ref=source_ref)
    now = dt.datetime.now(dt.timezone.utc)
    print("QUEUE_READY:", len(pending), "IDs:",
          [x["id"] for x in pending], flush=True)
    print("RELEASE_INTERVAL_MINUTES:", int(release_interval(
        now, len(pending), [i["id"] for i in pending]).total_seconds() // 60),
          "RECOVERY_TARGET:", RECOVERY_TARGET,
          "RECOVERY_EXPIRY_UTC:", RECOVERY_UNTIL.isoformat(), flush=True)
    if inspect_only:
        print("INSPECTION_ONLY: queue checked, no release allowed", flush=True)
        return
    # A review branch can survive a failed, pre-merge release. It may
    # contain the fully built site and is NOT safe to overwrite/delete.
    # In an ordinary queue run, isolate only that exact story and try the
    # next eligible one without publishing more than ONE article.
    remaining = list(pending)
    blocked_by_release_branch = []
    while remaining:
        item = select_publishable_item(remaining, live, now, source_ref=source_ref,
                                       target=target, urgent=urgent)
        if not item:
            break
        git("config", "user.name", "github-actions[bot]")
        git("config", "user.email", "41898282+github-actions[bot]@users.noreply.github.com")
        print("SCHEDULED_RELEASE:", item["id"], "urgent=" + str(urgent), flush=True)
        try:
            outcome = release_one(item["id"], source_ref)
        except ArticleStageRejected as exc:
            from scripts.site_release_quarantine import record_article_error
            record_article_error(source_ref, item, exc)
            print("BLOCKED_ARTICLE_ERROR:", item["id"], str(exc), flush=True)
            if target:
                raise ValueError("Requested article rejected during final staging; no unrelated release") from exc
            remaining = [row for row in remaining if row["id"] != item["id"]]
            continue
        if outcome == "auto_published_rebuild_requested":
            print("ONE_RELEASE_REQUESTED:", item["id"], flush=True)
            print("NOTE: Public page requires a successful subsequent "
                  "GitHub Pages deployment", flush=True)
            return
        if outcome in ("exists", "deferred_moving_main"):
            # A pre-existing manual release branch remains untouched. A run
            # with repeated unrelated main updates keeps its validated attempt
            # branches for audit, and gives other due stories a chance.
            print("::warning::SITE_RELEASE_DEFERRED:", item["id"], outcome,
                  "manual review if persistent", flush=True)
            blocked_by_release_branch.append(item["id"])
            if target:
                raise ValueError(
                    "Exact requested story has an unresolved release branch "
                    "or concurrent update; refusing to publish an unrelated article")
            remaining = [row for row in remaining if row["id"] != item["id"]]
            continue
        # Generic failures and unconfirmed Pages requests remain fail-closed.
        raise ValueError("Scheduled release not confirmed: " + str(outcome))
    if blocked_by_release_branch:
        raise ValueError("No safe alternative due after existing release branch "
                         "collision(s): " + ", ".join(blocked_by_release_branch))
    print("NO_DUE_STORY: No article released", flush=True)


if __name__ == "__main__":
    main()
