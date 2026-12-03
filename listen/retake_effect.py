import json

from listen.seat_retakes import SEAT_APPLIED, SEAT_RESERVED, find_seat_beat_retake


def _stored_origins(db, seat, request_id=None):
    query = 'SELECT origins FROM listen_receipts WHERE seat = ?'
    parameters = [seat]
    if request_id is not None:
        query += ' AND request_id = ?'
        parameters.append(request_id)
    rows = db.execute(query, parameters).fetchall()
    origins = []
    for row in rows:
        origins.extend(json.loads(row['origins']))
    return origins


def original_already_played(db, record):
    """正式首执的 origins 决定旧读是否实际用过。"""
    for origin in _stored_origins(db, record['seat']):
        if origin['utterance'] == record['original']:
            return True
    return False


def find_pending_reservation(db, seat, round_id, beat, selected):
    """保留成功至装妥前，会用旧读的返听须待核。"""
    record = find_seat_beat_retake(db, seat, round_id, beat)
    if record is None or record['status'] != SEAT_RESERVED or record['document'] is not None:
        return None
    selected_ids = {origin['utterance'] for origin in selected}
    if record['original'] not in selected_ids:
        return None
    return record


def apply_retake_to_selection(db, seat, round_id, beat, selected):
    """按当次实收、静音与原去重口径替换被选中的旧任次。"""
    record = find_seat_beat_retake(db, seat, round_id, beat)
    if record is None or record['status'] != SEAT_APPLIED:
        return selected, None
    replacement = record['packet']
    target = next(
        (origin for origin in selected if origin['utterance'] == record['original']),
        None,
    )
    if target is None:
        return selected, None
    substituted = []
    for origin in selected:
        if origin['utterance'] != record['original']:
            substituted.append(origin)
            continue
        substituted.append({
            'utterance': record['replacement'],
            'speaker': replacement['speaker'],
            'samples': list(replacement['samples']),
            'route': origin['route'],
        })
    retake = {
        'retake_id': record['retake_id'],
        'original': record['original'],
        'replacement': record['replacement'],
        # 当次实际选中旧任次的原实收路件。
        'packet_id': _route_packet_id(db, seat, round_id, beat, target['route']),
    }
    return substituted, retake


def _route_packet_id(db, seat, round_id, beat, route):
    row = db.execute('''
        SELECT packet_id FROM inbox
        WHERE seat = ? AND round_id = ? AND beat = ? AND route = ?
    ''', (seat, round_id, beat, route)).fetchone()
    return row['packet_id'] if row is not None else None
