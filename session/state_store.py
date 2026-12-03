import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path


def encode_json(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False)


def connect_store(path, *, create=False):
    mode = 'rwc' if create else 'rw'
    uri = f'{Path(path).resolve().as_uri()}?mode={mode}'
    db = sqlite3.connect(uri, uri=True, isolation_level=None, timeout=5)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys = ON')
    return db


@contextmanager
def write_transaction(db):
    # Composite initialization can enlist an operation in its owning transaction.
    if db.in_transaction:
        yield
        return
    db.execute('BEGIN IMMEDIATE')
    try:
        yield
        db.commit()
    except BaseException:
        db.rollback()
        raise


def initialize_session_store(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS rounds (
            round_id TEXT PRIMARY KEY,
            configuration TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('open', 'closed'))
        )
    ''')
    db.execute('''
        CREATE TABLE IF NOT EXISTS round_seats (
            seat TEXT PRIMARY KEY,
            round_id TEXT NOT NULL REFERENCES rounds(round_id)
        )
    ''')


def insert_round(db, round_id, configuration):
    db.execute(
        'INSERT INTO rounds (round_id, configuration, status) VALUES (?, ?, ?)',
        (round_id, encode_json(configuration), 'open'),
    )
    db.executemany(
        'INSERT INTO round_seats (seat, round_id) VALUES (?, ?)',
        [(seat, round_id) for seat in configuration['seats']],
    )


def _decode_round(row):
    if row is None:
        return None
    return {
        'round_id': row['round_id'],
        'status': row['status'],
        **json.loads(row['configuration']),
    }


def read_round(db, round_id):
    row = db.execute('SELECT * FROM rounds WHERE round_id = ?', (round_id,)).fetchone()
    return _decode_round(row)


def find_round_for_seat(db, seat):
    row = db.execute('''
        SELECT rounds.* FROM round_seats
        JOIN rounds USING (round_id) WHERE round_seats.seat = ?
    ''', (seat,)).fetchone()
    return _decode_round(row)


def set_round_closed(db, round_id):
    updated = db.execute(
        "UPDATE rounds SET status = 'closed' WHERE round_id = ? AND status = 'open'",
        (round_id,),
    )
    if updated.rowcount != 1:
        raise sqlite3.IntegrityError('round was not open at seal')
