import subprocess
import sys

from tests.support import PROJECT_ROOT, RadioTestCase, origin


class InitializationTests(RadioTestCase):
    use_sample = True
    round_id = 'heting-evening'
    seat = 'desk-evening'
    beat = 'opening'

    def reinitialize_sample(self):
        self.stop()
        result = subprocess.run(
            [sys.executable, '-B', '-m', 'session.http', 'init', '--state', str(self.state), '--sample'],
            cwd=PROJECT_ROOT, capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.start()

    def test_initialization_preserves_edited_sample_coverage(self):
        self.assign('main', ['K1'], round_id=self.round_id, beat=self.beat)
        self.reinitialize_sample()
        self.assertEqual(self.get('/assignments', round_id=self.round_id, beat=self.beat), {
            'main': ['K1'], 'backup': ['J1'],
        })
        issued = self.issue(round_id=self.round_id, beat=self.beat)
        main = issued['packets'][0]
        self.assertEqual(main['utterances'], [{'utterance': 'K1', 'speaker': 'K', 'samples': [6]}])
        self.receive(main, seat=self.seat)
        self.unplug_publisher()
        self.assert_played(self.listen('edited', seat=self.seat, beat=self.beat), [6], [origin('K1', 'K', 'main')])

    def test_initialization_preserves_receipts_and_reports(self):
        issued = self.issue(round_id=self.round_id, beat=self.beat)
        first_receive = self.receive(issued['packets'][1], seat=self.seat)
        first = self.listen('sample-play', seat=self.seat, beat=self.beat)
        self.assert_played(first, [6], [origin('J1', 'J', 'backup')])
        self.reinitialize_sample()
        self.assertEqual(self.issue(round_id=self.round_id, beat=self.beat), issued)
        self.assertEqual(self.receive(issued['packets'][1], seat=self.seat), first_receive)
        self.assert_played(self.listen('new-play', seat=self.seat, beat=self.beat), [6], [origin('J1', 'J', 'backup')])
        report = self.post('/seal', round_id=self.round_id, report_id='sample-report')
        self.reinitialize_sample()
        self.unplug_publisher()
        self.assertEqual(self.get('/report', report_id='sample-report'), report)
        self.assertEqual(self.get('/receipt', seat=self.seat, request_id='sample-play'), first)
        self.assertEqual(self.listen('sample-play', seat=self.seat, beat=self.beat), first)
        self.assertEqual(self.get('/round', round_id=self.round_id)['status'], 'closed')
