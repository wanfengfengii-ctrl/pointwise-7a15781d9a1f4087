import json

from release.retake_packets import build_retake_packet, encode_retake_packet
from release.retrieval import find_issue_receipt
from session.beat_sheet import resolve_beat
from session.format_policy import RadioError, require_id, validate_integer_samples
from session.opening import load_round
from session.seats import require_speaker
from session.state_store import encode_json, write_transaction
from source.intake import find_utterance
from source.route_assignment import read_route_assignments


def initialize_retake_store(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS retakes (
            retake_id TEXT PRIMARY KEY,
            round_id TEXT NOT NULL,
            seat TEXT NOT NULL,
            beat TEXT NOT NULL,
            issue_id TEXT NOT NULL,
            original TEXT NOT NULL,
            replacement TEXT NOT NULL,
            policy TEXT NOT NULL CHECK (policy IN ('reserve', 'on_arrival')),
            packet_id TEXT NOT NULL,
            document TEXT NOT NULL,
            UNIQUE (round_id, seat, beat)
        )
    ''')


def _find_row(db, retake_id):
    return db.execute('SELECT * FROM retakes WHERE retake_id = ?', (retake_id,)).fetchone()


def find_retake_record(db, retake_id):
    require_id(retake_id, 'retake_id')
    row = _find_row(db, retake_id)
    if row is None:
        return None
    record = dict(row)
    record['packet'] = json.loads(record['document'])
    return record


def _issued_utterance_ids(db, round_id, beat):
    assignments = read_route_assignments(db, round_id, beat)
    return {utterance for members in assignments.values() for utterance in members}


def validate_retake_request(db, seats_db, *, round_id, seat, beat, issue_id,
                            original, replacement):
    context = load_round(seats_db, round_id)
    if seat not in context['seats']:
        raise RadioError('unknown_seat', 'seat is not registered for this round', 404)
    length = resolve_beat(context, beat)
    issue = find_issue_receipt(db, issue_id)
    if issue is None:
        raise RadioError('unknown_issue', 'issue does not exist', 404)
    if (issue['round_id'], issue['beat']) != (round_id, beat):
        raise RadioError('issue_scope', 'issue is not bound to this round and beat', 409)
    if original == replacement:
        raise RadioError('retake_invalid', 'original and replacement must differ', 422)
    old = find_utterance(db, round_id, beat, original)
    new = find_utterance(db, round_id, beat, replacement)
    if old is None or new is None:
        raise RadioError('unknown_utterance', 'retake refers to an unregistered utterance', 404)
    if old['speaker'] != new['speaker']:
        raise RadioError('retake_invalid', 'replacement must use the same speaker', 422)
    require_speaker(context, new['speaker'])
    validate_integer_samples(new['samples'], length)
    issued = _issued_utterance_ids(db, round_id, beat)
    if original not in issued:
        raise RadioError('retake_invalid', 'original must belong to an issued route', 422)
    if replacement in issued:
        raise RadioError('retake_invalid', 'replacement must not be assigned to an issued route', 422)
    return context, length, old, new


def issue_retake(db, seats_db, /, *, retake_id, round_id, seat, beat, issue_id,
                 original, replacement, policy):
    require_id(retake_id, 'retake_id')
    require_id(issue_id, 'issue_id')
    with write_transaction(db):
        previous = find_retake_record(db, retake_id)
        fields = (round_id, seat, beat, issue_id, original, replacement)
        if previous is not None:
            old_fields = tuple(previous[name] for name in
                               ('round_id', 'seat', 'beat', 'issue_id', 'original', 'replacement'))
            if old_fields != fields:
                raise RadioError('retake_conflict', 'retake number is bound to other parameters', 409)
            return previous
        context, length, old, new = validate_retake_request(
            db, seats_db, round_id=round_id, seat=seat, beat=beat,
            issue_id=issue_id, original=original, replacement=replacement,
        )
        if context['status'] != 'open':
            raise RadioError('round_closed', 'sealed rounds no longer accept retakes', 409)
        occupied = db.execute(
            'SELECT retake_id FROM retakes WHERE round_id = ? AND seat = ? AND beat = ?',
            (round_id, seat, beat),
        ).fetchone()
        if occupied is not None:
            raise RadioError('retake_conflict', 'this seat and beat already has a retake', 409)
        packet = encode_retake_packet(build_retake_packet(
            retake_id=retake_id, round_id=round_id, seat=seat, beat=beat,
            issue_id=issue_id, original=original, replacement=replacement,
            speaker=new['speaker'], length=length, samples=new['samples'],
        ))
        db.execute('''
            INSERT INTO retakes (
                retake_id, round_id, seat, beat, issue_id, original, replacement,
                policy, packet_id, document
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (
            retake_id, round_id, seat, beat, issue_id, original, replacement,
            policy, packet['packet_id'], encode_json(packet),
        ))
        return find_retake_record(db, retake_id)
