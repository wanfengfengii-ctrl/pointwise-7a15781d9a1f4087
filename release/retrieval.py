import json

from session.format_policy import require_id
from session.state_store import encode_json


def initialize_release_index(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS issues (
            issue_id TEXT PRIMARY KEY,
            round_id TEXT NOT NULL,
            beat TEXT NOT NULL,
            UNIQUE (round_id, beat)
        )
    ''')
    db.execute('''
        CREATE TABLE IF NOT EXISTS issued_packets (
            packet_id TEXT PRIMARY KEY,
            issue_id TEXT NOT NULL REFERENCES issues(issue_id),
            route TEXT NOT NULL CHECK (route IN ('main', 'backup')),
            document TEXT NOT NULL,
            UNIQUE (issue_id, route)
        )
    ''')


def record_issue(db, issue_id, round_id, beat, packets):
    db.execute('INSERT INTO issues VALUES (?, ?, ?)', (issue_id, round_id, beat))
    db.executemany('''
        INSERT INTO issued_packets (packet_id, issue_id, route, document) VALUES (?, ?, ?, ?)
    ''', [(packet['packet_id'], issue_id, packet['route'], encode_json(packet)) for packet in packets])


def find_issue_receipt(db, /, issue_id):
    require_id(issue_id, 'issue_id')
    row = db.execute('SELECT * FROM issues WHERE issue_id = ?', (issue_id,)).fetchone()
    if row is None:
        return None
    return {**dict(row), 'packets': find_beat_packets(db, row['round_id'], row['beat'])}


def get_issued_packet(db, /, packet_id):
    require_id(packet_id, 'packet_id')
    row = db.execute(
        'SELECT document FROM issued_packets WHERE packet_id = ?', (packet_id,),
    ).fetchone()
    return None if row is None else json.loads(row['document'])


def find_beat_packets(db, /, round_id, beat):
    require_id(round_id, 'round_id')
    require_id(beat, 'beat')
    rows = db.execute('''
        SELECT issued_packets.document FROM issues
        JOIN issued_packets USING (issue_id)
        WHERE issues.round_id = ? AND issues.beat = ?
        ORDER BY CASE issued_packets.route WHEN 'main' THEN 0 ELSE 1 END
    ''', (round_id, beat))
    return [json.loads(row['document']) for row in rows]
