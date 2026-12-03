import json

from listen.inbox import read_received_snapshot
from release.retake_packets import decode_retake_packet
from session.format_policy import RadioError, require_id
from session.opening import load_seat_context
from session.state_store import encode_json, write_transaction


SEAT_RESERVED = 'reserved'
SEAT_PENDING = 'pending'
SEAT_APPLIED = 'applied'
SEAT_REJECTED = 'rejected'

_MATCH_FIELDS = ('round_id', 'seat', 'beat', 'issue_id', 'original', 'replacement')


def initialize_seat_retakes(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS seat_retakes (
            retake_id TEXT PRIMARY KEY,
            round_id TEXT NOT NULL,
            seat TEXT NOT NULL,
            beat TEXT NOT NULL,
            issue_id TEXT NOT NULL,
            original TEXT NOT NULL,
            replacement TEXT NOT NULL,
            policy TEXT NOT NULL CHECK (policy IN ('reserve', 'on_arrival')),
            status TEXT NOT NULL CHECK (
                status IN ('reserved', 'pending', 'applied', 'rejected')
            ),
            packet_id TEXT,
            document TEXT,
            UNIQUE (round_id, seat, beat)
        )
    ''')


def _decode(row):
    if row is None:
        return None
    record = dict(row)
    if record['document'] is not None:
        record['packet'] = json.loads(record['document'])
    return record


def find_seat_retake(db, seat, retake_id):
    require_id(seat, 'seat')
    require_id(retake_id, 'retake_id')
    row = db.execute(
        'SELECT * FROM seat_retakes WHERE seat = ? AND retake_id = ?',
        (seat, retake_id),
    ).fetchone()
    return _decode(row)


def find_seat_beat_retake(db, seat, round_id, beat):
    row = db.execute('''
        SELECT * FROM seat_retakes
        WHERE seat = ? AND round_id = ? AND beat = ?
        ORDER BY rowid
    ''', (seat, round_id, beat)).fetchone()
    return _decode(row)


def _assert_same_fields(record, parameters):
    for name in _MATCH_FIELDS:
        if record[name] != parameters[name]:
            raise RadioError('retake_conflict', 'retake number is bound to other parameters', 409)


def _has_issue_packet(db, seat, round_id, beat, issue_id):
    snapshot = read_received_snapshot(db, seat, round_id, beat)
    return any(packet['issue_id'] == issue_id for packet in snapshot)


def reserve_retake(db, /, *, retake_id, round_id, seat, beat, issue_id,
                   original, replacement, policy):
    parameters = dict(
        retake_id=retake_id, round_id=round_id, seat=seat, beat=beat,
        issue_id=issue_id, original=original, replacement=replacement,
    )
    with write_transaction(db):
        context = load_seat_context(db, seat)
        if context['round_id'] != round_id or beat not in context['beats']:
            raise RadioError('retake_scope', 'retake does not target this seat and beat', 409)
        if context['status'] != 'open':
            raise RadioError('round_closed', 'sealed rounds no longer accept retakes', 409)
        previous = find_seat_retake(db, seat, retake_id)
        if previous is not None:
            _assert_same_fields(previous, parameters)
            return previous
        occupied = db.execute(
            'SELECT retake_id FROM seat_retakes WHERE round_id = ? AND seat = ? AND beat = ?',
            (round_id, seat, beat),
        ).fetchone()
        if occupied is not None:
            raise RadioError('retake_conflict', 'this seat and beat already has a retake', 409)
        # 保留须以席端已收到同发行任一路件为实收依据。
        if not _has_issue_packet(db, seat, round_id, beat, issue_id):
            raise RadioError('retake_without_receipt', 'seat has no packet from this issue', 409)
        db.execute('''
            INSERT INTO seat_retakes (
                retake_id, round_id, seat, beat, issue_id, original, replacement,
                policy, status, packet_id, document
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL)
        ''', (
            retake_id, round_id, seat, beat, issue_id, original, replacement,
            policy, SEAT_RESERVED,
        ))
        return find_seat_retake(db, seat, retake_id)


def _record_decision(db, record, status, packet):
    db.execute('''
        UPDATE seat_retakes
        SET status = ?, policy = ?, packet_id = ?, document = ?
        WHERE retake_id = ? AND seat = ?
    ''', (
        status, record['policy'], packet['packet_id'], encode_json(packet),
        record['retake_id'], record['seat'],
    ))


def register_issued_retake(db, /, *, retake_id, round_id, seat, beat, issue_id,
                           original, replacement, policy):
    """on_arrival 口径出件后在席端登记待裁决记录。"""
    fields = dict(
        retake_id=retake_id, round_id=round_id, seat=seat, beat=beat,
        issue_id=issue_id, original=original, replacement=replacement,
    )
    with write_transaction(db):
        previous = find_seat_retake(db, seat, retake_id)
        if previous is not None:
            _assert_same_fields(previous, fields)
            return previous
        occupied = db.execute(
            'SELECT retake_id FROM seat_retakes WHERE round_id = ? AND seat = ? AND beat = ?',
            (round_id, seat, beat),
        ).fetchone()
        if occupied is not None:
            raise RadioError('retake_conflict', 'this seat and beat already has a retake', 409)
        db.execute('''
            INSERT INTO seat_retakes (
                retake_id, round_id, seat, beat, issue_id, original, replacement,
                policy, status, packet_id, document
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL)
        ''', (
            retake_id, round_id, seat, beat, issue_id, original, replacement,
            policy, SEAT_PENDING,
        ))
        return find_seat_retake(db, seat, retake_id)


def _packet_matches_record(packet, record):
    return all(packet[name] == record[name] for name in _MATCH_FIELDS)


def apply_retake(db, /, *, seat, packet):
    decoded = decode_retake_packet(packet)
    with write_transaction(db):
        context = load_seat_context(db, seat)
        if context['round_id'] != decoded['round_id'] or decoded['beat'] not in context['beats']:
            raise RadioError('retake_scope', 'packet does not target this seat and beat', 409)
        if decoded['seat'] != seat:
            raise RadioError('retake_conflict', 'packet is bound to another seat', 409)
        record = find_seat_retake(db, seat, decoded['retake_id'])
        if record is not None:
            if not _packet_matches_record(decoded, record):
                raise RadioError('retake_conflict', 'packet does not match the registered retake', 409)
            # 已装妥或已失格的结果在失答、重开乃至封报后都可复领。
            if record['status'] == SEAT_APPLIED:
                return ('applied', record)
            if record['status'] == SEAT_REJECTED:
                return ('rejected', record)
        if context['status'] != 'open':
            raise RadioError('round_closed', 'sealed rounds no longer accept retakes', 409)
        if record is None:
            # 未在发行端出件登记过的改读号，席端不凭来件自行建档。
            raise RadioError('retake_not_found', 'seat has no retake result for this number', 404)
        if not _has_issue_packet(db, seat, decoded['round_id'], decoded['beat'], decoded['issue_id']):
            raise RadioError('retake_without_receipt', 'seat has no packet from this issue', 409)
        from listen.retake_effect import original_already_played
        if original_already_played(db, record):
            _record_decision(db, record, SEAT_REJECTED, decoded)
            result = find_seat_retake(db, seat, decoded['retake_id'])
            return ('rejected', result)
        _record_decision(db, record, SEAT_APPLIED, decoded)
        return ('applied', find_seat_retake(db, seat, decoded['retake_id']))


class RetakeRejected(RadioError):
    def __init__(self, record):
        super().__init__('retake_rejected', 'the original has already been formally played', 409)
        self.record = record
        self.document = {
            'status': SEAT_REJECTED,
            'retake_id': record['retake_id'],
            'policy': record['policy'],
        }
