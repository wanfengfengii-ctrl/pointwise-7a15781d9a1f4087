import sqlite3
from contextlib import closing

from tests.support import RadioTestCase, origin


class CloseTests(RadioTestCase):
    def test_sealed_actual_mix(self):
        packets = self.standard_issue(extra_seats=('waiting',))
        self.assertEqual(self.listen('unserved', seat='waiting')['status'], 'waiting')
        other_packets = self.standard_issue(round_id='other-r', seat='other')
        self.receive(other_packets['backup'], seat='other')
        self.listen('not-in-report', seat='other')
        self.receive(packets['backup'])
        self.unplug_publisher()
        first = self.listen('z-first')
        self.assert_played(first, [6], [origin('J1', 'J', 'backup')])
        self.receive(packets['main'])
        second = self.listen('a-second')
        self.assert_played(second, [10], [origin('J1', 'J', 'main'), origin('K1', 'K', 'main')])
        report = self.post('/seal', round_id='r', report_id='shift')
        expected_playback = [
            {'sequence': first['sequence'], 'seat': 'desk', 'beat': 'b', 'request_id': 'z-first',
             'samples': [6], 'origins': [origin('J1', 'J', 'backup')]},
            {'sequence': second['sequence'], 'seat': 'desk', 'beat': 'b', 'request_id': 'a-second',
             'samples': [10], 'origins': [origin('J1', 'J', 'main'), origin('K1', 'K', 'main')]},
        ]
        self.assertGreater(second['sequence'], first['sequence'])
        self.assertEqual(report, {'status': 'sealed', 'round_id': 'r', 'report_id': 'shift', 'playback': expected_playback})
        self.restart(online=False)
        self.assertEqual(self.get('/report', report_id='shift'), report)
        self.assertEqual(self.get('/receipt', seat='desk', request_id='z-first'), first)
        self.assertEqual(self.get('/receipt', seat='desk', request_id='a-second'), second)
        self.get('/receipt', status=404, seat='waiting', request_id='unserved')
        self.get('/report', status=404, report_id='missing')

    def test_close_guard_and_atomic_write(self):
        packets = self.standard_issue()
        self.assertEqual(self.listen('pending')['status'], 'waiting')
        error = self.post('/seal', status=409, round_id='r', report_id='shift')
        self.assertEqual(error['error'], 'no_playback')
        self.get('/report', status=404, report_id='shift')
        self.assertEqual(self.get('/round', round_id='r')['status'], 'open')
        self.receive(packets['backup'])
        self.listen('pending')
        with closing(sqlite3.connect(self.seat_path)) as db, db:
            db.execute('''
                CREATE TRIGGER reject_close BEFORE UPDATE OF status ON rounds
                WHEN NEW.status = 'closed'
                BEGIN SELECT RAISE(ABORT, 'reject round close'); END
            ''')
        error = self.post('/seal', status=500, round_id='r', report_id='shift')
        self.assertEqual(error['error'], 'storage_error')
        self.get('/report', status=404, report_id='shift')
        self.assertEqual(self.get('/round', round_id='r')['status'], 'open')
        self.assert_played(self.listen('after-failure'), [6], [origin('J1', 'J', 'backup')])
        with closing(sqlite3.connect(self.seat_path)) as db, db:
            db.execute('DROP TRIGGER reject_close')
        report = self.post('/seal', round_id='r', report_id='shift')
        self.assertEqual([item['request_id'] for item in report['playback']], ['pending', 'after-failure'])
        self.assertEqual(self.get('/round', round_id='r')['status'], 'closed')

    def test_closed_round_replays_and_rejects_new_numbers(self):
        packets = self.standard_issue()
        self.open_round(round_id='other-r', seats=['other'])
        self.receive(packets['backup'])
        first = self.listen('original', ['K'])
        report = self.post('/seal', round_id='r', report_id='shift')
        self.restart(online=False)
        self.assertEqual(self.post('/seal', round_id='r', report_id='shift'), report)
        self.assertEqual(self.post('/seal', status=409, round_id='other-r', report_id='shift')['error'], 'report_conflict')
        self.assertEqual(self.post('/seal', status=409, round_id='r', report_id='replacement')['error'], 'already_sealed')
        self.assertEqual(self.listen('original', ['K']), first)
        self.assertEqual(self.listen('original', ['J'], status=409)['error'], 'listen_conflict')
        self.assertEqual(self.listen('new', status=409)['error'], 'round_closed')
        self.get('/receipt', status=404, seat='desk', request_id='new')
