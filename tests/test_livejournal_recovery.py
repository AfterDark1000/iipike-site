import json
import tempfile
import unittest
from pathlib import Path
from contextlib import closing
from unittest.mock import Mock, patch
from scripts.livejournal_worker import Queue, send, main
from scripts.livejournal_health import monitor, atomic_json


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name) / 'state'
        self.state.mkdir(mode=0o700)
        self.public = Path(tmp.name) / 'public'
        self.public.mkdir()
        self.queue = Queue(self.state / 'public.sqlite')
        self.client = Mock()
        self.fields = dict(subject='News', event='<p>Body</p>', security='public')
        self.ack = dict(itemid=4, ditemid=1234, url='https://iipike.livejournal.com/1234.html')
        self.record = dict(self.fields, **self.ack)
        self.client.call.return_value = self.ack
        self.client.read.side_effect = OSError('private network diagnostic')
        send(self.client, self.queue, 'article', 'https://iipike.ru/articles/article/', self.fields)
        self.client.read.side_effect = None
        self.client.read.return_value = [self.record]
        self.client.call.reset_mock()
        self.client.read.reset_mock()

    def run_mode(self, mode):
        with patch('sys.argv', ['worker','--state',str(self.state),mode]), \
             patch('scripts.livejournal_worker.credentials', return_value=self.client), \
             patch('scripts.livejournal_worker.Snapshot') as snapshot, \
             patch('scripts.livejournal_health.webroot', return_value=self.public):
            try:
                main()
            finally:
                snapshot.assert_not_called()
                self.client.call.assert_not_called()

    def status(self):
        return json.loads((self.public / 'lj-health.json').read_text())

    def test_periodic_auto_recovers_without_post(self):
        self.run_mode('--publish-next')
        self.assertEqual(self.queue.get('article')['status'], 'PUBLISHED')
        self.client.read.assert_called_once_with(4)
        self.assertEqual(self.status()['result'], 'RECOVERED')
        self.assertEqual(self.status()['held_count'], 0)
        self.assertEqual(self.status()['last_confirmed_id'], 'article')

    def test_recover_only_no_new_post(self):
        self.run_mode('--recover-only')
        self.run_mode('--recover-only')
        self.assertEqual(self.status()['result'], 'NO_HELD')
        self.client.read.assert_called_once_with(4)

    def test_mismatch_retains_hold_and_original_time(self):
        before = self.queue.get('article')['updated']
        self.client.read.return_value = [dict(self.record, event='<p>Wrong</p>')]
        with self.assertRaises(SystemExit):
            self.run_mode('--publish-next')
        self.assertEqual(self.queue.get('article')['status'], 'HELD')
        self.assertEqual(self.status()['held_since_utc'], before)
        self.assertEqual(self.status()['consecutive_errors'], 1)
        self.assertFalse(self.queue.claim('another','https://iipike.ru/articles/another/',self.fields))

    def test_retry_network_failure_then_recovery(self):
        self.client.read.side_effect = OSError('secret')
        with self.assertRaises(SystemExit):
            self.run_mode('--publish-next')
        self.assertEqual(self.status()['result'], 'HELD')
        self.client.read.side_effect = None
        self.run_mode('--publish-next')
        self.assertEqual(self.status()['consecutive_errors'], 0)

    def test_no_ack_no_match_never_resends(self):
        with closing(self.queue.connect()) as db, db:
            db.execute('UPDATE posts SET ack=NULL WHERE slug=?', ('article',))
        self.client.recent.return_value = []
        with self.assertRaises(SystemExit):
            self.run_mode('--publish-next')
        self.client.recent.assert_called_once()
        self.assertEqual(self.status()['held_count'], 1)

    def test_no_ack_exact_match_recovers(self):
        with closing(self.queue.connect()) as db, db:
            db.execute('UPDATE posts SET ack=NULL WHERE slug=?', ('article',))
        self.client.recent.return_value = [self.record]
        self.run_mode('--publish-next')
        self.assertEqual(self.status()['result'], 'RECOVERED')

    def test_wrong_id_not_confirmed(self):
        self.client.read.return_value = [dict(self.record, itemid=99)]
        with self.assertRaises(SystemExit):
            self.run_mode('--publish-next')
        self.assertEqual(self.status()['held_count'], 1)

    def test_health_no_payload_or_secret(self):
        self.run_mode('--recover-only')
        health = self.status()
        self.assertNotIn('payload', health)
        self.assertNotIn('ack', health)
        self.assertNotIn('alert_key', health)
        self.assertNotIn('Body', json.dumps(health))
        self.assertEqual((self.public/'lj-health.json').stat().st_mode & 0o777, 0o644)
        self.assertEqual((self.state/'lj-health.json').stat().st_mode & 0o777, 0o600)

    def test_alert_dedup_and_recovery(self):
        atomic_json(self.state/'telegram-alert.json', {'bot_token':'test','chat_id':1}, 0o600)
        self.client.read.side_effect = OSError('failure')
        with patch('scripts.livejournal_health.telegram') as alert:
            for _ in range(2):
                with self.assertRaises(SystemExit):
                    self.run_mode('--publish-next')
            alert.assert_called_once()
            self.client.read.side_effect = None
            self.run_mode('--publish-next')
            self.assertEqual(alert.call_count, 2)
            self.assertIn('восстановился', alert.call_args.args[1])

    def test_failed_public_health_does_not_prevent_recovery(self):
        self.public.rmdir()
        self.run_mode('--recover-only')
        self.assertEqual(self.queue.get('article')['status'], 'PUBLISHED')
        self.assertEqual(json.loads((self.state/'lj-health.json').read_text())['result'], 'RECOVERED')

    def test_monitor_preserves_original_exception(self):
        with patch('scripts.livejournal_health.webroot', return_value=self.public):
            with self.assertRaisesRegex(RuntimeError, 'secret'):
                with monitor(self.state, self.queue):
                    raise RuntimeError('secret')
        self.assertEqual(self.status()['result'], 'ERROR')
        self.assertNotIn('secret', json.dumps(self.status()))
