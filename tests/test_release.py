import sqlite3
from contextlib import closing

from tests.support import RadioTestCase


class ReleaseTests(RadioTestCase):
    def test_freeze_and_issue(self):
        self.open_round()
        j = self.register('J1', 'J', [6])
        self.register('K1', 'K', [6])
        self.assign('main', ['K1', 'J1'])
        self.assign('backup', ['J1'])
        issued = self.issue()
        main, backup = issued['packets']
        self.assertEqual([main['route'], backup['route']], ['main', 'backup'])
        self.assertNotEqual(main['packet_id'], backup['packet_id'])
        expected_j = {'utterance': 'J1', 'speaker': 'J', 'samples': [6]}
        expected_k = {'utterance': 'K1', 'speaker': 'K', 'samples': [6]}
        self.assertEqual(main['utterances'], [expected_j, expected_k])
        self.assertEqual(backup['utterances'], [expected_j])
        self.assertEqual(j, self.get('/utterance', round_id='r', beat='b', utterance='J1'))
        for packet in issued['packets']:
            self.assertEqual((packet['round_id'], packet['beat'], packet['length']), ('r', 'b', 1))
            self.assertEqual(self.get('/packet', packet_id=packet['packet_id']), packet)
        self.assertEqual(self.get('/packets', round_id='r', beat='b'), [main, backup])
        self.assertEqual(self.get('/issue', issue_id='air'), issued)

    def test_invalid_open_leaves_no_round(self):
        for fields in (
            {'beats': {'b': True}}, {'beats': {'b': 0}}, {'seats': ['desk', 'desk']},
            {'speakers': ['J', 'J']}, {'beats': {}},
        ):
            with self.subTest(fields=fields):
                parameters = {'round_id': 'r', 'seats': ['desk'], 'speakers': ['J', 'K'], 'beats': {'b': 1}}
                parameters.update(fields)
                self.post('/open', status=422, **parameters)
                self.get('/round', status=404, round_id='r')
        config = self.open_round(beats={'b': 1, 'outro': 2})
        self.assertEqual(config['status'], 'open')
        self.assertEqual(config['beats'], {'b': 1, 'outro': 2})
        self.assertEqual(self.register('N1', 'K', [2, -2], beat='outro')['samples'], [2, -2])
        self.assertEqual(self.register('X1', 'X', [1], status=422)['error'], 'unknown_speaker')
        self.assertEqual(self.register('J2', 'J', [1], beat='absent', status=404)['error'], 'unknown_beat')
        self.post('/open', status=409, round_id='retry', seats=['free', 'desk'], speakers=['J'], beats={'b': 1})
        self.get('/round', status=404, round_id='retry')
        self.open_round(round_id='retry', seats=['free'])

    def test_bad_block_length(self):
        self.open_round(beats={'b': 2})
        original = self.register('J1', 'J', [4, -3])
        self.assertEqual(self.register('K1', 'K', [6], status=422)['error'], 'invalid_samples')
        self.assertEqual(self.register('K1', 'K', [False, 1], status=422)['error'], 'invalid_samples')
        self.get('/utterance', status=404, round_id='r', beat='b', utterance='K1')
        self.assertEqual(self.get('/utterance', round_id='r', beat='b', utterance='J1'), original)
        self.assertEqual(self.register('K1', 'K', [6, 0])['samples'], [6, 0])

    def test_attempt_conflict_preserves_original(self):
        self.open_round()
        first = self.register('J1', 'J', [6])
        self.assertEqual(self.register('J1', 'J', [6]), first)
        self.assertEqual(self.register('J1', 'K', [6], status=409)['error'], 'utterance_conflict')
        self.assertEqual(self.register('J1', 'J', [9], status=409)['error'], 'utterance_conflict')
        self.assertEqual(self.get('/utterance', round_id='r', beat='b', utterance='J1'), first)

    def test_foreign_route_input(self):
        self.open_round()
        self.open_round(round_id='elsewhere', seats=['other'])
        self.register('J1', 'J', [6])
        self.register('K-foreign', 'K', [9], round_id='elsewhere')
        self.assign('main', ['J1'])
        wrong = self.assign('main', ['K-foreign'], status=422)
        self.assertEqual(wrong['error'], 'unknown_utterance')
        self.assertEqual(self.get('/assignments', round_id='r', beat='b'), {'main': ['J1']})
        self.assertEqual(self.issue(status=409)['error'], 'coverage_incomplete')
        self.assertEqual(self.get('/packets', round_id='r', beat='b'), [])
        self.get('/issue', issue_id='air', status=404)
        self.assign('backup', ['J1'])
        self.assertEqual(self.issue()['packets'][0]['utterances'], [
            {'utterance': 'J1', 'speaker': 'J', 'samples': [6]},
        ])

    def test_frozen_inputs_and_issue_replay(self):
        self.open_round(beats={'b': 1, 'later': 1})
        first = self.register('J1', 'J', [6])
        self.assign('main', ['J1'])
        self.assign('backup', ['J1'])
        issued = self.issue()
        self.assertEqual(self.register('J1', 'J', [6]), first)
        self.assertEqual(self.register('K1', 'K', [6], status=409)['error'], 'beat_frozen')
        self.assertEqual(self.assign('main', ['J1'], status=409)['error'], 'beat_frozen')
        self.assertEqual(self.issue(issue_id='different', status=409)['error'], 'beat_frozen')
        self.restart()
        self.assertEqual(self.issue(), issued)
        self.assertEqual(self.issue(beat='later', status=409)['error'], 'issue_conflict')
        self.assertEqual(self.get('/packets', round_id='r', beat='later'), [])

    def test_issue_rollback_and_retry(self):
        self.open_round()
        self.register('J1', 'J', [6])
        self.assign('main', ['J1'])
        self.assertEqual(self.issue(status=409)['error'], 'coverage_incomplete')
        self.assertEqual(self.get('/packets', round_id='r', beat='b'), [])
        self.assign('backup', ['J1'])
        with closing(sqlite3.connect(self.publisher_path)) as db, db:
            db.execute('''
                CREATE TRIGGER reject_backup BEFORE INSERT ON issued_packets
                WHEN NEW.route = 'backup'
                BEGIN SELECT RAISE(ABORT, 'reject backup write'); END
            ''')
        self.assertEqual(self.issue(status=500)['error'], 'storage_error')
        self.assertEqual(self.get('/packets', round_id='r', beat='b'), [])
        self.get('/issue', issue_id='air', status=404)
        with closing(sqlite3.connect(self.publisher_path)) as db, db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM issued_packets').fetchone()[0], 0)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM frozen_beats').fetchone()[0], 0)
            db.execute('DROP TRIGGER reject_backup')
        self.register('K1', 'K', [9])
        self.assign('main', ['J1', 'K1'])
        main, backup = self.issue()['packets']
        self.assertEqual(main['utterances'][1], {'utterance': 'K1', 'speaker': 'K', 'samples': [9]})
        self.assertEqual(backup['utterances'], [{'utterance': 'J1', 'speaker': 'J', 'samples': [6]}])
