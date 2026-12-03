import json

from session.format_policy import RadioError, require_id, require_id_list
from session.seats import require_speaker
from session.state_store import encode_json


def initialize_receipts(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS listen_receipts (
            sequence INTEGER PRIMARY KEY AUTOINCREMENT,
            seat TEXT NOT NULL REFERENCES round_seats(seat),
            request_id TEXT NOT NULL,
            round_id TEXT NOT NULL REFERENCES rounds(round_id),
            beat TEXT NOT NULL,
            mute TEXT NOT NULL,
            samples TEXT NOT NULL,
            origins TEXT NOT NULL,
            retake TEXT,
            UNIQUE (seat, request_id)
        )
    ''')
    db.execute('''
        CREATE INDEX IF NOT EXISTS listen_receipts_round ON listen_receipts(round_id, sequence)
    ''')
    columns = {row['name'] for row in db.execute('PRAGMA table_info(listen_receipts)')}
    if 'retake' not in columns:
        db.execute('ALTER TABLE listen_receipts ADD COLUMN retake TEXT')


def normalize_request(context, beat, mute, request_id):
    require_id(beat, 'beat')
    require_id(request_id, 'request_id')
    speakers = sorted(set(require_id_list(mute, 'mute')))
    for speaker in speakers:
        require_speaker(context, speaker)
    return {'beat': beat, 'mute': speakers, 'request_id': request_id}


def _decode_receipt(row):
    receipt = dict(row)
    for field in ('mute', 'samples', 'origins'):
        receipt[field] = json.loads(receipt[field])
    if receipt.get('retake') is not None:
        receipt['retake'] = json.loads(receipt['retake'])
    else:
        receipt.pop('retake', None)
    receipt['status'] = 'played'
    return receipt


def find_receipt(db, seat, request_id):
    require_id(seat, 'seat')
    require_id(request_id, 'request_id')
    row = db.execute('''
        SELECT * FROM listen_receipts WHERE seat = ? AND request_id = ?
    ''', (seat, request_id)).fetchone()
    return None if row is None else _decode_receipt(row)


def store_first_receipt(db, seat, round_id, request, samples, origins, retake=None):
    request_id = request['request_id']
    db.execute('''
        INSERT INTO listen_receipts (seat, round_id, request_id, beat, mute, samples, origins, retake)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    ''', (
        seat, round_id, request_id, request['beat'], encode_json(request['mute']),
        encode_json(samples), encode_json(origins),
        None if retake is None else encode_json(retake),
    ))
    return find_receipt(db, seat, request_id)


def read_receipt(db, /, seat, request_id):
    receipt = find_receipt(db, seat, request_id)
    if receipt is None:
        raise RadioError('receipt_not_found', 'no formal receipt for this seat and number', 404)
    return receipt


def list_round_receipts(db, round_id):
    rows = db.execute('''
        SELECT * FROM listen_receipts WHERE round_id = ? ORDER BY sequence
    ''', (round_id,))
    return [_decode_receipt(row) for row in rows]
