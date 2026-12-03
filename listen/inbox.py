import json

from session.state_store import encode_json


def initialize_inbox(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS inbox (
            seat TEXT NOT NULL REFERENCES round_seats(seat),
            packet_id TEXT NOT NULL,
            round_id TEXT NOT NULL REFERENCES rounds(round_id),
            beat TEXT NOT NULL,
            route TEXT NOT NULL CHECK (route IN ('main', 'backup')),
            document TEXT NOT NULL,
            PRIMARY KEY (seat, packet_id),
            UNIQUE (seat, round_id, beat, route)
        )
    ''')


def store_received_packet(db, seat, packet):
    db.execute('''
        INSERT INTO inbox (seat, packet_id, round_id, beat, route, document)
        VALUES (?, ?, ?, ?, ?, ?)
    ''', (
        seat, packet['packet_id'], packet['round_id'], packet['beat'],
        packet['route'], encode_json(packet),
    ))


def read_received_snapshot(db, seat, round_id, beat):
    rows = db.execute('''
        SELECT document FROM inbox WHERE seat = ? AND round_id = ? AND beat = ?
        ORDER BY CASE route WHEN 'main' THEN 0 ELSE 1 END
    ''', (seat, round_id, beat))
    return [json.loads(row['document']) for row in rows]
