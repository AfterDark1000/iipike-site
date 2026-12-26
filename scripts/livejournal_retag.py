"""Read-only plan for existing LJ tags; never issue an edit or send request."""
import argparse
import json
import os
import stat
from pathlib import Path
from scripts.livejournal_worker import Queue, credentials, identity
from scripts.livejournal_client import decode_text
from scripts.livejournal_fetch import Snapshot
from scripts.livejournal_guard import exclusive_run
from scripts.livejournal_tags import article_tags, load_registry, tag_set, OLD


def plan(client, posts, rows, registry):
    indexed = {r['id']: r for r in rows}
    for post in posts:
        if post['status'] != 'PUBLISHED':
            continue
        row = indexed.get(post['slug'])
        if not row or not post.get('ack'):
            print('SKIP_NO_SOURCE', post['slug'])
            continue
        ack = identity(json.loads(post['ack']))
        records = client.read(ack['itemid'])
        if len(records) != 1:
            print('SKIP_READBACK', post['slug'])
            continue
        r = records[0]
        if (r.get('itemid') != ack['itemid'] or r.get('ditemid', ack['ditemid']) != ack['ditemid']
                or decode_text(r.get('subject')) != row['title'] or r.get('security', 'public') != 'public'):
            print('SKIP_IDENTITY', post['slug'])
            continue
        props = r.get('props')
        current = decode_text(props.get('taglist')) if isinstance(props, dict) else None
        if not isinstance(current, str) or tag_set(current) != OLD:
            print('SKIP_CUSTOM_OR_UNKNOWN_TAGS', post['slug'])
            continue
        proposed = article_tags(row, registry)
        if not proposed:
            print('SKIP_NO_METADATA', post['slug'])
            continue
        print('RETAG_PLAN', ack['url'], row['title'], '|', proposed)


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state', type=Path, required=True)
    args = parser.parse_args()
    state = args.state
    if state.is_symlink() or not state.is_dir() or stat.S_IMODE(state.stat().st_mode) & 0o077:
        raise SystemExit('State must be private (0700)')
    if not (state / 'public.sqlite').is_file():
        raise SystemExit('Existing public database required')
    with exclusive_run(state / 'run.lock'):
        snapshot = Snapshot()
        registry = load_registry(snapshot)
        if not registry:
            raise SystemExit('Registry required for retrospective tag plan')
        plan(credentials(state), Queue(state / 'public.sqlite').all(), snapshot.index(), registry)
        print('NO_LJ_EDIT')


if __name__ == '__main__':
    main()
