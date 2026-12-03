import json
import subprocess
import sys
import time
import unittest
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlencode

from session.http import PUBLISHER_FILE, SEAT_FILE, initialize_project


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def origin(utterance, speaker, route):
    return {'utterance': utterance, 'speaker': speaker, 'route': route}


class RadioTestCase(unittest.TestCase):
    use_sample = False

    def setUp(self):
        temporary = TemporaryDirectory(prefix='heting-test-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.state = self.root / 'state'
        self.publisher_path = self.state / PUBLISHER_FILE
        self.seat_path = self.state / SEAT_FILE
        self.unplugged_path = self.root / 'unplugged.sqlite3'
        self.process = None
        self.port = None
        self.addCleanup(self.stop)
        initialize_project(self.state, sample=self.use_sample)
        self.start()

    def start(self, *, online=True):
        if self.process is not None:
            raise RuntimeError('stop the previous instance first')
        argv = [sys.executable, '-B', '-m', 'session.http', 'serve', '--state', str(self.state), '--port', '0']
        if not online:
            argv.append('--publisher-offline')
        log = self.root / 'server.log'
        with log.open('w', encoding='utf-8') as output:
            self.process = subprocess.Popen(argv, cwd=PROJECT_ROOT, stdout=output, stderr=subprocess.STDOUT)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            first_line, newline, _ = log.read_text(encoding='utf-8', errors='replace').partition('\n')
            if self.process.poll() is not None:
                break
            if newline and first_line.startswith('{'):
                self.port = json.loads(first_line)['port']
                return
            time.sleep(0.02)
        raise RuntimeError(f'service did not start: {log.read_text(encoding="utf-8", errors="replace")}')

    def stop(self):
        process, self.process = self.process, None
        self.port = None
        if process is None:
            return
        if process.poll() is None:
            process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)

    def restart(self, *, online=True):
        self.stop()
        self.start(online=online)

    def unplug_publisher(self):
        self.stop()
        self.publisher_path.rename(self.unplugged_path)
        self.assertFalse(self.publisher_path.exists())
        self.start(online=False)
        result = self.get('/packets', status=503, round_id='r', beat='b')
        self.assertEqual(result['error'], 'publisher_offline')

    def request(self, method, path, status, parameters):
        connection = HTTPConnection('127.0.0.1', self.port, timeout=5)
        try:
            if method == 'GET':
                connection.request(method, path + '?' + urlencode(parameters))
            else:
                connection.request(method, path, json.dumps(parameters), {'Content-Type': 'application/json'})
            response = connection.getresponse()
            document = json.loads(response.read())
        finally:
            connection.close()
        self.assertEqual(response.status, status, f'{method} {path}: {document}')
        return document

    def post(self, path, status=200, **parameters):
        return self.request('POST', path, status, parameters)

    def get(self, path, status=200, **parameters):
        return self.request('GET', path, status, parameters)

    def open_round(self, *, round_id='r', seats=None, beats=None):
        if seats is None:
            seats = ['desk']
        if beats is None:
            beats = {'b': 1}
        return self.post('/open', round_id=round_id, seats=seats, speakers=['J', 'K'], beats=beats)

    def register(self, utterance, speaker, samples, *, round_id='r', beat='b', status=200):
        return self.post(
            '/register', status=status, round_id=round_id, beat=beat,
            utterance=utterance, speaker=speaker, samples=samples,
        )

    def assign(self, route, utterances, *, round_id='r', beat='b', status=200):
        return self.post('/assign', status=status, round_id=round_id, beat=beat, route=route, utterances=utterances)

    def issue(self, *, issue_id='air', round_id='r', beat='b', status=200):
        return self.post('/issue', status=status, round_id=round_id, beat=beat, issue_id=issue_id)

    def standard_issue(self, *, round_id='r', seat='desk', extra_seats=(), k=6):
        self.open_round(round_id=round_id, seats=[seat, *extra_seats])
        self.register('J1', 'J', [6], round_id=round_id)
        self.register('K1', 'K', [k], round_id=round_id)
        self.assign('main', ['J1', 'K1'], round_id=round_id)
        self.assign('backup', ['J1'], round_id=round_id)
        issued = self.issue(round_id=round_id, issue_id=f'air-{round_id}')
        return {packet['route']: packet for packet in issued['packets']}

    def receive(self, packet, *, seat='desk', status=200):
        return self.post('/receive', status=status, seat=seat, packet=packet)

    def listen(self, request_id, mute=(), *, seat='desk', beat='b', status=200):
        return self.post('/listen', status=status, seat=seat, beat=beat, request_id=request_id, mute=list(mute))

    def assert_played(self, receipt, samples, origins):
        self.assertEqual(receipt['status'], 'played')
        self.assertEqual(receipt['samples'], samples)
        self.assertEqual(receipt['origins'], origins)
