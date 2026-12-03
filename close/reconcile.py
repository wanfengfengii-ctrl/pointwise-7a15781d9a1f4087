from listen.receipts import list_round_receipts
from session.format_policy import RadioError
from session.opening import load_round


def collect_round_receipts(db, round_id):
    context = load_round(db, round_id)
    receipts = list_round_receipts(db, round_id)
    seats = set(context['seats'])
    identities = set()
    previous_sequence = 0
    for receipt in receipts:
        identity = (receipt['seat'], receipt['request_id'])
        if (receipt['round_id'] != round_id or receipt['seat'] not in seats
                or receipt['beat'] not in context['beats'] or identity in identities
                or receipt['sequence'] <= previous_sequence):
            raise RadioError('receipt_inconsistent', 'formal receipts failed round reconciliation', 500)
        identities.add(identity)
        previous_sequence = receipt['sequence']
    return receipts
