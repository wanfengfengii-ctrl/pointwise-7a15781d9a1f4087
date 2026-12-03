from session.format_policy import RadioError, require_id, require_id_list


def build_seat_roster(seats, speakers):
    roster = {}
    for field, values in (('seats', seats), ('speakers', speakers)):
        names = require_id_list(values, field)
        if not names or len(set(names)) != len(names):
            raise RadioError('invalid_roster', f'{field} must be nonempty and unique')
        roster[field] = names
    return roster


def resolve_seat(context, seat):
    require_id(seat, 'seat')
    if seat not in context['seats']:
        raise RadioError('unknown_seat', 'seat is not registered for this round', 404)
    return seat


def require_speaker(context, speaker):
    require_id(speaker, 'speaker')
    if speaker not in context['speakers']:
        raise RadioError('unknown_speaker', 'speaker is not registered for this round')
    return speaker
