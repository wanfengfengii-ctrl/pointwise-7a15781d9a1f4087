from session.beat_sheet import resolve_beat
from session.opening import load_round
from session.seats import require_speaker


def resolve_source_beat(seats_db, round_id, beat):
    context = load_round(seats_db, round_id)
    return context, resolve_beat(context, beat)


def validate_utterance_context(seats_db, round_id, beat, speaker):
    context, length = resolve_source_beat(seats_db, round_id, beat)
    require_speaker(context, speaker)
    return length
