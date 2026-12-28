"""Public minimal heartbeat and optional private Telegram alerts; no LJ writes."""
import datetime as dt
import json
import os
import re
import stat
import subprocess
import tempfile
from contextlib import contextmanager
from urllib.parse import urlencode
from scripts.livejournal_cover import webroot

UTC = dt.timezone.utc
OK = {'PUBLISHED', 'RECOVERED', 'RATE_WAIT', 'NO_NEW_ARTICLES', 'NO_HELD'}


def utcnow():
    return dt.datetime.now(UTC)


def atomic_json(path, data, mode):
    fd, tmp = tempfile.mkstemp(prefix='.lj-health-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, sort_keys=True)
            f.write('\n')
            f.flush()
            os.fsync(f.fileno())
            os.fchmod(f.fileno(), mode)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def private_json(path):
    if path.is_symlink() or not path.is_file() or stat.S_IMODE(path.stat().st_mode) & 0o077:
        raise ValueError('Private file required')
    if path.stat().st_size > 16000:
        raise ValueError('Invalid private file size')
    data = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(data, dict):
        raise ValueError('Invalid private JSON')
    return data


def telegram(config, message):
    token, chat_id = config.get('bot_token'), str(config.get('chat_id', ''))
    if not isinstance(token, str) or not re.fullmatch(r'[0-9]+:[A-Za-z0-9_-]{20,100}', token) or not re.fullmatch(r'-?[0-9]{1,20}', chat_id):
        raise ValueError('Invalid Telegram alert configuration')
    # Keep token out of process arguments and logs. No retry after ambiguous send.
    data = urlencode({'chat_id': chat_id, 'text': message})
    cfg = f'url = "https://api.telegram.org/bot{token}/sendMessage"\ndata = "{data}"\n'
    result = subprocess.run(['curl', '-q', '-4', '--silent', '--fail', '--proto', '=https',
                             '--connect-timeout', '10', '--max-time', '20', '--config', '-'],
                            input=cfg.encode('ascii'), stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, timeout=25, check=False)
    if result.returncode or not json.loads(result.stdout).get('ok'):
        raise OSError('Telegram alert not confirmed')


def alerts(state, health, previous):
    path = state / 'telegram-alert.json'
    if not path.exists():
        return
    old_key = previous.get('alert_key')
    old_at = previous.get('alert_at')
    health['alert_key'] = old_key
    health['alert_at'] = old_at
    problem = health['result'] not in OK or health['held_count'] > 0
    key = 'HELD:' + ','.join(health['held_ids']) if health['held_count'] else 'ERROR'
    if problem and not health['held_count'] and health['consecutive_errors'] < 2:
        return
    if not problem and not old_key:
        return
    if problem and old_key == key and old_at:
        try:
            if utcnow() - dt.datetime.fromisoformat(old_at) < dt.timedelta(hours=6):
                return
        except (ValueError, TypeError):
            pass
    message = ('ХПИИ ЖЖ: очередь заблокирована — ' + ', '.join(health['held_ids']) if health['held_count']
               else 'ХПИИ ЖЖ: повторная ошибка кросспостера' if problem
               else 'ХПИИ ЖЖ: кросспостер восстановился')
    # Save attempt before sending; even an uncertain response will not spam every 15 min.
    health['alert_key'] = key if problem else None
    health['alert_at'] = utcnow().isoformat()
    atomic_json(state / 'lj-health.json', health, 0o600)
    try:
        telegram(private_json(path), message + '\nhttps://lj-img.iipike.ru/lj-health.json')
        print('LJ_ALERT_CONFIRMED')
    except Exception as exc:
        print('LJ_ALERT_UNCONFIRMED', type(exc).__name__)


@contextmanager
def monitor(state, queue):
    """Never interfere with publication or expose payloads/credentials."""
    health = dict(schema_version=1, started_at_utc=utcnow().isoformat(), result='ERROR',
                  pending_count=None, first_pending=None)
    try:
        yield health
    finally:
        try:
            previous = {}
            try:
                previous = private_json(state / 'lj-health.json')
            except (OSError, ValueError):
                pass
            posts = queue.all()
            published = [p for p in posts if p['status'] == 'PUBLISHED']
            held = [p for p in posts if p['status'] in ('SENDING', 'HELD')]
            last = max(published, key=lambda p: p['updated']) if published else None
            health.update(checked_at_utc=utcnow().isoformat(), published_count=len(published),
                          last_confirmed_utc=last['updated'] if last else None,
                          last_confirmed_id=last['slug'] if last else None,
                          held_count=len(held), held_ids=[p['slug'] for p in held],
                          held_since_utc=min(p['updated'] for p in held) if held else None,
                          consecutive_errors=0 if health['result'] in OK and not held else
                          min(1000000, int(previous.get('consecutive_errors', 0)) + 1))
            # Public data contains only explicitly enumerated technical fields.
            # Preserve notification bookkeeping across interrupted monitoring runs.
            private = dict(health, alert_key=previous.get('alert_key'), alert_at=previous.get('alert_at'))
            atomic_json(state / 'lj-health.json', private, 0o600)
            try:
                atomic_json(webroot() / 'lj-health.json', health, 0o644)
                print('LJ_HEALTH_WRITTEN')
            except Exception as exc:
                print('LJ_HEALTH_PUBLIC_ERROR', type(exc).__name__)
            try:
                alerts(state, health, previous)
                atomic_json(state / 'lj-health.json', health, 0o600)
            except Exception as exc:
                print('LJ_ALERT_ERROR', type(exc).__name__)
        except Exception as exc:
            print('LJ_HEALTH_ERROR', type(exc).__name__)
