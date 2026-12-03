from session.format_policy import RadioError, require_id, validate_block_length


def build_beat_sheet(beats):
    if not isinstance(beats, dict) or not beats:
        raise RadioError('invalid_beats', 'beats must be a nonempty object')
    return {
        require_id(beat, 'beat'): validate_block_length(length)
        for beat, length in beats.items()
    }


def resolve_beat(context, beat):
    require_id(beat, 'beat')
    if beat not in context['beats']:
        raise RadioError('unknown_beat', 'beat is not on this round’s sheet', 404)
    return context['beats'][beat]
