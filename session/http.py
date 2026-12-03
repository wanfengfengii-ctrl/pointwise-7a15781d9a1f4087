import argparse
import json
import sqlite3
from contextlib import ExitStack, closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from inspect import signature
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

from close.history import read_report
from close.report_store import initialize_reports
from close.seal import seal_round
from listen.inbox import initialize_inbox
from listen.intake import receive_packet
from listen.monitor_mix import PendingListen, submit_listen
from listen.receipts import initialize_receipts, read_receipt
from listen.seat_retakes import RetakeRejected, initialize_seat_retakes
from release.issue import initialize_publisher_store, issue_packets
from release.retake_store import initialize_retake_store
from release.retrieval import find_beat_packets, find_issue_receipt, get_issued_packet
from session.format_policy import RadioError
from session.opening import load_round, open_round
from session.policy_config import initialize_policy_store
from session.retakes import (
    accept_request, read_publisher_packet, read_seat_result,
    request_retake, reserve_request,
)
from session.state_store import connect_store, encode_json, initialize_session_store, read_round, write_transaction
from source.intake import find_utterance, register_utterance
from source.route_assignment import assign_route, read_route_assignments


PUBLISHER_FILE = 'publisher.sqlite3'
SEAT_FILE = 'seat.sqlite3'
SEAT = ('seat',)
PUBLISHER = ('publisher',)
PUBLISHER_WITH_CONFIG = ('publisher', 'seat')
MAX_BODY_BYTES = 1024 * 1024

ROUTES = {
    ('POST', '/open'): (SEAT, open_round),
    ('GET', '/round'): (SEAT, load_round),
    ('POST', '/register'): (PUBLISHER_WITH_CONFIG, register_utterance),
    ('GET', '/utterance'): (PUBLISHER, find_utterance),
    ('POST', '/assign'): (PUBLISHER_WITH_CONFIG, assign_route),
    ('GET', '/assignments'): (PUBLISHER, read_route_assignments),
    ('POST', '/issue'): (PUBLISHER_WITH_CONFIG, issue_packets),
    ('GET', '/issue'): (PUBLISHER, find_issue_receipt),
    ('GET', '/packet'): (PUBLISHER, get_issued_packet),
    ('GET', '/packets'): (PUBLISHER, find_beat_packets),
    ('POST', '/receive'): (SEAT, receive_packet),
    ('POST', '/listen'): (SEAT, submit_listen),
    ('GET', '/receipt'): (SEAT, read_receipt),
    ('POST', '/retakes'): (PUBLISHER_WITH_CONFIG, request_retake),
    ('POST', '/retakes/reserve'): (SEAT, reserve_request),
    ('POST', '/retakes/accept'): (SEAT, accept_request),
    ('GET', '/retakes'): (SEAT, read_seat_result),
    ('GET', '/retake-packet'): (PUBLISHER_WITH_CONFIG, read_publisher_packet),
    ('POST', '/seal'): (SEAT, seal_round),
    ('GET', '/report'): (SEAT, read_report),
}


def load_sample():
    path = Path(__file__).resolve().parents[1] / 'examples' / 'rehearsal.json'
    return json.loads(path.read_text(encoding='utf-8'))


def _initialize_sample(seats_db, publisher_db):
    sample = load_sample()
    configuration = sample['round']
    round_id = configuration['round_id']
    with write_transaction(seats_db):
        current = read_round(seats_db, round_id)
        if current is None:
            open_round(seats_db, **configuration)
        elif any(current[key] != value for key, value in configuration.items()):
            return
    with write_transaction(publisher_db):
        for original in sample['originals']:
            if find_utterance(publisher_db, round_id, original['beat'], original['utterance']) is None:
                register_utterance(publisher_db, seats_db, round_id=round_id, **original)
        for coverage in sample['coverage']:
            existing = read_route_assignments(publisher_db, round_id, coverage['beat'])
            if coverage['route'] not in existing:
                assign_route(publisher_db, seats_db, round_id=round_id, **coverage)


def initialize_project(state_dir, *, sample=False, policy=None):
    state_dir = Path(state_dir)
    state_dir.mkdir(parents=True, exist_ok=True)
    with ExitStack() as stack:
        seats_db = stack.enter_context(closing(connect_store(state_dir / SEAT_FILE, create=True)))
        publisher_db = stack.enter_context(closing(connect_store(state_dir / PUBLISHER_FILE, create=True)))
        with write_transaction(seats_db):
            initialize_session_store(seats_db)
            initialize_inbox(seats_db)
            initialize_receipts(seats_db)
            initialize_reports(seats_db)
            initialize_seat_retakes(seats_db)
            initialize_policy_store(seats_db)
            if policy is not None:
                from session.policy_config import set_policy
                set_policy(seats_db, policy)
        initialize_publisher_store(publisher_db)
        with write_transaction(publisher_db):
            initialize_retake_store(publisher_db)
        if sample:
            _initialize_sample(seats_db, publisher_db)


def _unique_fields(pairs):
    document = {}
    for key, value in pairs:
        if key in document:
            raise ValueError('duplicate field')
        document[key] = value
    return document


def _reject_constant(value):
    raise ValueError(f'unsupported JSON constant {value}')


class RadioRequestHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self._respond('GET')

    def do_POST(self):
        self._respond('POST')

    def _parameters(self, method, query):
        if method == 'GET':
            try:
                return _unique_fields(parse_qsl(query, keep_blank_values=True, strict_parsing=True))
            except ValueError as error:
                raise RadioError('invalid_query', 'invalid or repeated query parameter', 400) from error
        if query or self.headers.get_content_type() != 'application/json':
            raise RadioError('invalid_request', 'POST requires a JSON body without query parameters', 400)
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if not 0 < length <= MAX_BODY_BYTES:
                raise ValueError('invalid request length')
            document = json.loads(
                self.rfile.read(length).decode('utf-8'),
                object_pairs_hook=_unique_fields, parse_constant=_reject_constant,
            )
            if not isinstance(document, dict):
                raise ValueError('expected a JSON object')
            return document
        except (ValueError, RecursionError) as error:
            raise RadioError('invalid_json', 'invalid JSON request object', 400) from error

    def _dispatch(self, method):
        try:
            path = urlsplit(self.path)
        except ValueError as error:
            raise RadioError('invalid_request', 'invalid request target', 400) from error
        binding = ROUTES.get((method, path.path))
        if binding is None:
            raise RadioError('unknown_endpoint', 'endpoint does not exist', 404)
        stores, action = binding
        if 'publisher' in stores and 'publisher' not in self.server.store_paths:
            raise RadioError('publisher_offline', 'publisher is offline', 503)
        parameters = self._parameters(method, path.query)
        try:
            signature(action).bind(*([None] * len(stores)), **parameters)
        except TypeError as error:
            raise RadioError('invalid_parameters', str(error), 400) from error
        with ExitStack() as stack:
            databases = [
                stack.enter_context(closing(connect_store(self.server.store_paths[store])))
                for store in stores
            ]
            try:
                result = action(*databases, **parameters)
            except TypeError as error:
                raise RadioError('invalid_parameters', str(error), 400) from error
        if result is None:
            raise RadioError('not_found', 'requested record does not exist', 404)
        return result

    def _respond(self, method):
        status = 200
        try:
            document = self._dispatch(method)
        except (PendingListen, RetakeRejected) as error:
            status = error.status
            document = error.document
        except RadioError as error:
            status = error.status
            document = {'error': error.code, 'message': str(error)}
        except sqlite3.Error as error:
            self.log_error('database operation failed: %s', error)
            status = 500
            document = {'error': 'storage_error', 'message': 'database operation failed'}
        payload = encode_json(document).encode('utf-8')
        try:
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
        except (BrokenPipeError, ConnectionResetError):
            # A committed response can be retrieved by its original number.
            return


def create_app(state_dir, *, port=0, publisher_online=True):
    state_dir = Path(state_dir).resolve()
    paths = {'seat': state_dir / SEAT_FILE}
    if publisher_online:
        paths['publisher'] = state_dir / PUBLISHER_FILE
    for path in paths.values():
        if not path.is_file():
            raise FileNotFoundError(f'missing store {path.name}; run init first')
    app = ThreadingHTTPServer(('127.0.0.1', port), RadioRequestHandler)
    app.store_paths = paths
    return app


def main(argv=None):
    parser = argparse.ArgumentParser(description='Het ing community radio rehearsal'.replace('Het ing', 'Heting'))
    commands = parser.add_subparsers(dest='command', required=True)
    init = commands.add_parser('init', help='initialize the rehearsal databases')
    init.add_argument('--state', required=True)
    init.add_argument('--sample', action='store_true')
    init.add_argument('--policy', choices=('reserve', 'on_arrival'))
    serve = commands.add_parser('serve', help='start the loopback HTTP service')
    serve.add_argument('--state', required=True)
    serve.add_argument('--port', type=int, default=8080)
    serve.add_argument('--publisher-offline', action='store_true')
    args = parser.parse_args(argv)
    try:
        if args.command == 'init':
            initialize_project(args.state, sample=args.sample, policy=args.policy)
            return
        if not 0 <= args.port <= 65535:
            parser.error('port must be within 0–65535')
        with create_app(args.state, port=args.port, publisher_online=not args.publisher_offline) as app:
            print(encode_json({'port': app.server_port}), flush=True)
            try:
                app.serve_forever()
            except KeyboardInterrupt:
                return
    except (OSError, sqlite3.Error, RadioError) as error:
        parser.exit(1, f'{error}\n')


if __name__ == '__main__':
    main()
