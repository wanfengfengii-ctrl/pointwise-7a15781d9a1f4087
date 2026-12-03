import json

from session.state_store import encode_json


def initialize_reports(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS reports (
            report_id TEXT PRIMARY KEY,
            round_id TEXT NOT NULL UNIQUE REFERENCES rounds(round_id),
            playback TEXT NOT NULL
        )
    ''')


def _decode_report(row):
    if row is None:
        return None
    return {
        'status': 'sealed',
        'round_id': row['round_id'],
        'report_id': row['report_id'],
        'playback': json.loads(row['playback']),
    }


def store_signed_report(db, round_id, report_id, playback):
    db.execute('''
        INSERT INTO reports (report_id, round_id, playback) VALUES (?, ?, ?)
    ''', (report_id, round_id, encode_json(playback)))
    return find_report_by_number(db, report_id)


def find_report_by_number(db, report_id):
    row = db.execute('SELECT * FROM reports WHERE report_id = ?', (report_id,)).fetchone()
    return _decode_report(row)


def find_round_report(db, round_id):
    row = db.execute('SELECT * FROM reports WHERE round_id = ?', (round_id,)).fetchone()
    return _decode_report(row)
