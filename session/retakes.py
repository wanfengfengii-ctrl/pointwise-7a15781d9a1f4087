from listen.seat_retakes import (
    SEAT_RESERVED, RetakeRejected, apply_retake, find_seat_retake,
    register_issued_retake, reserve_retake,
)
from release.retake_store import find_retake_record, issue_retake
from session.format_policy import RadioError, require_id
from session.policy_config import read_policy
from session.state_store import write_transaction


def _request_fields(*, retake_id, round_id, seat, beat, issue_id, original, replacement):
    require_id(retake_id, 'retake_id')
    require_id(round_id, 'round_id')
    require_id(seat, 'seat')
    require_id(beat, 'beat')
    require_id(issue_id, 'issue_id')
    require_id(original, 'original')
    require_id(replacement, 'replacement')
    return dict(
        retake_id=retake_id, round_id=round_id, seat=seat, beat=beat,
        issue_id=issue_id, original=original, replacement=replacement,
    )


def request_retake(publisher_db, seat_db, /, **parameters):
    fields = _request_fields(**parameters)
    policy = read_policy(seat_db)
    existing = find_retake_record(publisher_db, fields['retake_id'])
    if existing is not None:
        # 同号同参复领原出件回执，席端后续生效或拒办都不改变它。
        same = tuple(existing[name] for name in
                     ('round_id', 'seat', 'beat', 'issue_id', 'original', 'replacement'))
        if same != tuple(fields[name] for name in
                         ('round_id', 'seat', 'beat', 'issue_id', 'original', 'replacement')):
            raise RadioError('retake_conflict', 'retake number is bound to other parameters', 409)
        return {'status': 'issued', 'policy': policy, 'packet': existing['packet']}
    if policy == 'reserve':
        # reserve 口径：首次出件前席端必须已有同号有效保留，先拦截再动发行库。
        record = find_seat_retake(seat_db, fields['seat'], fields['retake_id'])
        if record is None or record['status'] != SEAT_RESERVED:
            raise RadioError(
                'retake_not_reserved', 'a valid reservation is required before issuance', 409,
            )
        for name in ('round_id', 'seat', 'beat', 'issue_id', 'original', 'replacement'):
            if record[name] != fields[name]:
                raise RadioError('retake_conflict', 'retake number is bound to other parameters', 409)
    record = issue_retake(publisher_db, seat_db, policy=policy, **fields)
    if policy != 'reserve':
        # on_arrival 口径在席端登记待裁决；若失败则回滚发行端本次写入。
        try:
            register_issued_retake(seat_db, policy=policy, **fields)
        except Exception:
            with write_transaction(publisher_db):
                publisher_db.execute('DELETE FROM retakes WHERE retake_id = ?', (fields['retake_id'],))
            raise
    return {
        'status': 'issued',
        'policy': policy,
        'packet': record['packet'],
    }


def reserve_request(seat_db, /, **parameters):
    fields = _request_fields(**parameters)
    policy = read_policy(seat_db)
    if policy != 'reserve':
        raise RadioError('retake_policy', 'the service policy does not reserve retakes', 409)
    record = reserve_retake(seat_db, policy=policy, **fields)
    return {
        'status': SEAT_RESERVED,
        'retake_id': record['retake_id'],
        'policy': policy,
    }


def accept_request(seat_db, /, *, seat, packet):
    # 旧读已首听的失格先落库，再以 HTTP 409 携带固定业务文档回写。
    outcome, record = apply_retake(seat_db, seat=seat, packet=packet)
    if outcome == 'rejected':
        raise RetakeRejected(record)
    return {
        'status': record['status'],
        'retake_id': record['retake_id'],
        'policy': record['policy'],
    }


def read_seat_result(seat_db, /, *, seat, retake_id):
    record = find_seat_retake(seat_db, seat, retake_id)
    # 席端可见状态仅为 reserved/applied/rejected；内部待裁决的 pending 视为尚无结果。
    if record is None or record['status'] == 'pending':
        raise RadioError('retake_not_found', 'seat has no result for this retake', 404)
    return {
        'retake_id': record['retake_id'],
        'policy': record['policy'],
        'status': record['status'],
    }


def read_publisher_packet(publisher_db, seat_db, /, *, retake_id):
    record = find_retake_record(publisher_db, retake_id)
    if record is None:
        raise RadioError('retake_not_found', 'no retake packet for this number', 404)
    seat_record = find_seat_retake(seat_db, record['seat'], retake_id)
    status = 'pending' if seat_record is None else seat_record['status']
    return {
        'packet': record['packet'],
        'policy': record['policy'],
        'status': status,
    }
