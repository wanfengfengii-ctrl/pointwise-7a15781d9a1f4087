from listen.eligibility import select_utterances
from listen.inbox import read_received_snapshot
from listen.receipts import find_receipt, normalize_request, store_first_receipt
from listen.retake_effect import apply_retake_to_selection, find_pending_reservation
from session.beat_sheet import resolve_beat
from session.format_policy import OUTPUT_MAX, OUTPUT_MIN, RadioError
from session.opening import load_seat_context, require_open_for_listen
from session.state_store import write_transaction


class PendingListen(RadioError):
    def __init__(self, document):
        super().__init__('listen_pending', 'a reserved retake needs this listen held', 202)
        self.document = document


def mix_selected_samples(selected, length):
    totals = [0] * length
    for original in selected:
        for index, sample in enumerate(original['samples']):
            totals[index] += sample
    return [max(OUTPUT_MIN, min(OUTPUT_MAX, total)) for total in totals]


def submit_listen(db, /, *, seat, beat, request_id, mute):
    with write_transaction(db):
        context = load_seat_context(db, seat)
        round_id = context['round_id']
        request = normalize_request(context, beat, mute, request_id)
        previous = find_receipt(db, seat, request_id)
        if previous is not None:
            if (previous['beat'], previous['mute']) != (beat, request['mute']):
                raise RadioError('listen_conflict', 'request number is bound to other parameters', 409)
            return previous
        require_open_for_listen(context)
        length = resolve_beat(context, beat)
        snapshot = read_received_snapshot(db, seat, round_id, beat)
        if not snapshot:
            return {'status': 'waiting', 'seat': seat, 'beat': beat, 'request_id': request_id}
        selected = select_utterances(snapshot, set(request['mute']))
        if find_pending_reservation(db, seat, round_id, beat, selected) is not None:
            raise PendingListen(
                {'status': 'pending', 'seat': seat, 'beat': beat, 'request_id': request_id}
            )
        selected, retake = apply_retake_to_selection(db, seat, round_id, beat, selected)
        samples = mix_selected_samples(selected, length)
        origins = [
            {field: original[field] for field in ('utterance', 'speaker', 'route')}
            for original in selected
        ]
        return store_first_receipt(db, seat, round_id, request, samples, origins, retake)
