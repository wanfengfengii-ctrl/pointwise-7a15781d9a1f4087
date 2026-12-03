import json

from session.format_policy import RadioError, require_id, require_id_list, require_route
from session.state_store import encode_json, write_transaction
from source.freeze import assert_beat_editable
from source.intake import find_utterance
from source.timing import resolve_source_beat


def initialize_assignment_store(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS assignments (
            round_id TEXT NOT NULL,
            beat TEXT NOT NULL,
            route TEXT NOT NULL CHECK (route IN ('main', 'backup')),
            utterances TEXT NOT NULL,
            PRIMARY KEY (round_id, beat, route)
        )
    ''')


def read_route_assignments(db, /, round_id, beat):
    require_id(round_id, 'round_id')
    require_id(beat, 'beat')
    rows = db.execute('''
        SELECT route, utterances FROM assignments WHERE round_id = ? AND beat = ?
    ''', (round_id, beat))
    return {row['route']: json.loads(row['utterances']) for row in rows}


def assign_route(db, seats_db, /, *, round_id, beat, route, utterances):
    resolve_source_beat(seats_db, round_id, beat)
    require_route(route)
    members = sorted(set(require_id_list(utterances, 'utterances')))
    if not members:
        raise RadioError('empty_coverage', 'route must carry at least one utterance')
    with write_transaction(db):
        assert_beat_editable(db, round_id, beat)
        for member in members:
            if find_utterance(db, round_id, beat, member) is None:
                raise RadioError('unknown_utterance', 'coverage contains an unregistered utterance')
        db.execute('''
            INSERT INTO assignments (round_id, beat, route, utterances) VALUES (?, ?, ?, ?)
            ON CONFLICT (round_id, beat, route) DO UPDATE SET utterances = excluded.utterances
        ''', (round_id, beat, route, encode_json(members)))
    return {'round_id': round_id, 'beat': beat, 'route': route, 'utterances': members}
