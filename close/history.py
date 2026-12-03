from close.report_store import find_report_by_number
from session.format_policy import RadioError, require_id


def read_report(db, /, report_id):
    require_id(report_id, 'report_id')
    report = find_report_by_number(db, report_id)
    if report is None:
        raise RadioError('report_not_found', 'no report for this number', 404)
    return report
