from session.format_policy import RadioError


def initialize_freeze_store(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS frozen_beats (
            round_id TEXT NOT NULL,
            beat TEXT NOT NULL,
            PRIMARY KEY (round_id, beat)
        )
    ''')


def assert_beat_editable(db, round_id, beat):
    row = db.execute(
        'SELECT 1 FROM frozen_beats WHERE round_id = ? AND beat = ?',
        (round_id, beat),
    ).fetchone()
    if row is not None:
        raise RadioError('beat_frozen', 'beat inputs and coverage are frozen', 409)


def freeze_beat(db, round_id, beat):
    assert_beat_editable(db, round_id, beat)
    db.execute('INSERT INTO frozen_beats (round_id, beat) VALUES (?, ?)', (round_id, beat))
