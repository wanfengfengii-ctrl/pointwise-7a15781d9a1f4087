from session.beat_sheet import build_beat_sheet
from session.format_policy import RadioError, require_id
from session.seats import build_seat_roster, resolve_seat
from session.state_store import (
    find_round_for_seat, insert_round, read_round, set_round_closed, write_transaction,
)


def open_round(db, /, *, round_id, seats, speakers, beats):
    require_id(round_id, 'round_id')
    configuration = {**build_seat_roster(seats, speakers), 'beats': build_beat_sheet(beats)}
    with write_transaction(db):
        if read_round(db, round_id) is not None:
            raise RadioError('round_exists', 'round already exists', 409)
        for seat in configuration['seats']:
            if find_round_for_seat(db, seat) is not None:
                raise RadioError('seat_in_use', 'seat is already assigned to a round', 409)
        insert_round(db, round_id, configuration)
        return load_round(db, round_id)


def load_round(db, /, round_id):
    require_id(round_id, 'round_id')
    context = read_round(db, round_id)
    if context is None:
        raise RadioError('unknown_round', 'round does not exist', 404)
    return context


def load_seat_context(db, /, seat):
    require_id(seat, 'seat')
    context = find_round_for_seat(db, seat)
    if context is None:
        raise RadioError('unknown_seat', 'seat does not exist', 404)
    resolve_seat(context, seat)
    return context


def require_open_for_listen(context):
    if context['status'] != 'open':
        raise RadioError('round_closed', 'round no longer accepts new listens', 409)


def mark_round_closed(db, round_id):
    set_round_closed(db, round_id)
