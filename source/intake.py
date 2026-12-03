import json

from session.format_policy import RadioError, require_id, validate_integer_samples
from session.state_store import encode_json, write_transaction
from source.freeze import assert_beat_editable
from source.timing import validate_utterance_context


def initialize_source_store(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS utterances (
            round_id TEXT NOT NULL,
            beat TEXT NOT NULL,
            utterance TEXT NOT NULL,
            speaker TEXT NOT NULL,
            samples TEXT NOT NULL,
            PRIMARY KEY (round_id, beat, utterance)
        )
    ''')


def find_utterance(db, /, round_id, beat, utterance):
    require_id(round_id, 'round_id')
    require_id(beat, 'beat')
    require_id(utterance, 'utterance')
    row = db.execute('''
        SELECT * FROM utterances WHERE round_id = ? AND beat = ? AND utterance = ?
    ''', (round_id, beat, utterance)).fetchone()
    if row is None:
        return None
    item = dict(row)
    item['samples'] = json.loads(item['samples'])
    return item


def register_utterance(db, seats_db, /, *, round_id, beat, utterance, speaker, samples):
    require_id(utterance, 'utterance')
    length = validate_utterance_context(seats_db, round_id, beat, speaker)
    item = {
        'round_id': round_id,
        'beat': beat,
        'utterance': utterance,
        'speaker': speaker,
        'samples': validate_integer_samples(samples, length),
    }
    with write_transaction(db):
        previous = find_utterance(db, round_id, beat, utterance)
        if previous is not None:
            if previous != item:
                raise RadioError('utterance_conflict', 'utterance already has different content', 409)
            return previous
        assert_beat_editable(db, round_id, beat)
        db.execute('''
            INSERT INTO utterances (round_id, beat, utterance, speaker, samples)
            VALUES (?, ?, ?, ?, ?)
        ''', (round_id, beat, utterance, speaker, encode_json(item['samples'])))
        return item
