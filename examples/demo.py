import json
from contextlib import contextmanager
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.parse import urlencode

from session.http import PUBLISHER_FILE, create_app, initialize_project, load_sample


@contextmanager
def running(state, *, online):
    with create_app(state, publisher_online=online) as app:
        worker = Thread(target=app.serve_forever)
        worker.start()
        try:
            yield app.server_port
        finally:
            app.shutdown()
            worker.join()


def request(port, method, path, *, status=200, **parameters):
    connection = HTTPConnection('127.0.0.1', port, timeout=5)
    try:
        if method == 'GET':
            query = urlencode(parameters)
            connection.request(method, f'{path}?{query}')
        else:
            connection.request(method, path, json.dumps(parameters), {'Content-Type': 'application/json'})
        response = connection.getresponse()
        document = json.loads(response.read())
    finally:
        connection.close()
    if response.status != status:
        raise RuntimeError(f'{method} {path} returned {response.status}: {document}')
    return document


def check(actual, expected, subject):
    if actual != expected:
        raise AssertionError(f'{subject}: expected {expected!r}, got {actual!r}')


def playback(record):
    return {field: record[field] for field in ('request_id', 'samples', 'origins')}


def main():
    sample = load_sample()
    round_id = sample['round']['round_id']
    seat = sample['round']['seats'][0]
    beat = sample['originals'][0]['beat']
    backup_expected = {
        'request_id': 'z-backup', 'samples': [6],
        'origins': [{'utterance': 'J1', 'speaker': 'J', 'route': 'backup'}],
    }
    both_expected = {
        'request_id': 'a-both', 'samples': [6],
        'origins': [{'utterance': 'J1', 'speaker': 'J', 'route': 'main'}],
    }
    with TemporaryDirectory(prefix='heting-demo-') as directory:
        root = Path(directory)
        state = root / 'state'
        initialize_project(state, sample=True)
        with running(state, online=True) as port:
            issued = request(port, 'POST', '/issue', round_id=round_id, beat=beat, issue_id='air-demo')
            packets = {packet['route']: packet for packet in issued['packets']}
            request(port, 'POST', '/receive', seat=seat, packet=packets['backup'])
        (state / PUBLISHER_FILE).rename(root / 'disconnected.sqlite3')
        with running(state, online=False) as port:
            offline = request(port, 'GET', '/issue', status=503, issue_id='air-demo')
            check(offline['error'], 'publisher_offline', 'publisher isolation')
            first = request(port, 'POST', '/listen', seat=seat, beat=beat, request_id='z-backup', mute=['K'])
            request(port, 'POST', '/receive', seat=seat, packet=packets['main'])
            second = request(port, 'POST', '/listen', seat=seat, beat=beat, request_id='a-both', mute=['K'])
            replay = request(port, 'GET', '/receipt', seat=seat, request_id='z-backup')
            check(replay, first, 'the backup receipt after the main packet arrives')
            check(playback(first), backup_expected, 'backup playback')
            check(playback(second), both_expected, 'both-route playback with K muted')
            report = request(port, 'POST', '/seal', round_id=round_id, report_id='shift-demo')
        with running(state, online=False) as port:
            saved = request(port, 'GET', '/report', report_id='shift-demo')
            check(saved, report, 'stored report')
        expected_report = [backup_expected, both_expected]
        actual_report = [playback(record) for record in saved['playback']]
        check(actual_report, expected_report, 'report playback order and values')
        scenario = {
            'case_id': 'V5',
            'input': {'originals': sample['originals'], 'coverage': sample['coverage'], 'mute': ['K']},
            'expected': both_expected,
            'actual': playback(second),
            'downstream_expected': expected_report,
            'downstream_actual': actual_report,
            'code_paths': [
                'release/packets.py', 'listen/intake.py', 'listen/eligibility.py',
                'listen/monitor_mix.py', 'listen/receipts.py', 'close/seal.py',
            ],
            'oracle': 'Exclude K. The single J1 contributes 6. Its first receipt uses backup and its later receipt uses main. The report follows submission order.',
        }
        print('POINTWISE_SCENARIO ' + json.dumps(scenario, ensure_ascii=False, separators=(',', ':')))


if __name__ == '__main__':
    main()
