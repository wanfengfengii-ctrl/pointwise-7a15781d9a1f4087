from close.playback_summary import build_playback_summary
from close.reconcile import collect_round_receipts
from close.report_store import find_report_by_number, find_round_report, store_signed_report
from session.format_policy import RadioError, require_id
from session.opening import load_round, mark_round_closed
from session.state_store import write_transaction


def seal_round(db, /, *, round_id, report_id):
    require_id(report_id, 'report_id')
    with write_transaction(db):
        context = load_round(db, round_id)
        previous = find_report_by_number(db, report_id)
        if previous is not None:
            if previous['round_id'] != round_id:
                raise RadioError('report_conflict', 'report number belongs to a different round', 409)
            return previous
        if context['status'] != 'open' or find_round_report(db, round_id) is not None:
            raise RadioError('already_sealed', 'round has already been sealed', 409)
        receipts = collect_round_receipts(db, round_id)
        if not receipts:
            raise RadioError('no_playback', 'round has no formal playback receipts', 409)
        report = store_signed_report(db, round_id, report_id, build_playback_summary(receipts))
        mark_round_closed(db, round_id)
        return report
