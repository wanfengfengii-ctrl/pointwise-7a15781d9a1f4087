from session.format_policy import RadioError
from session.state_store import encode_json, write_transaction


POLICIES = ('reserve', 'on_arrival')
DEFAULT_POLICY = 'on_arrival'
POLICY_KEY = 'retake_policy'


def initialize_policy_store(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS service_config (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        )
    ''')
    row = db.execute('SELECT value FROM service_config WHERE key = ?', (POLICY_KEY,)).fetchone()
    if row is None:
        set_policy(db, DEFAULT_POLICY)


def require_policy(policy):
    if policy not in POLICIES:
        raise RadioError('invalid_policy', 'policy must be reserve or on_arrival')
    return policy


def set_policy(db, policy):
    require_policy(policy)
    with write_transaction(db):
        db.execute('''
            INSERT INTO service_config (key, value) VALUES (?, ?)
            ON CONFLICT (key) DO UPDATE SET value = excluded.value
        ''', (POLICY_KEY, encode_json(policy)))


def read_policy(db):
    row = db.execute(
        'SELECT value FROM service_config WHERE key = ?', (POLICY_KEY,),
    ).fetchone()
    if row is None:
        return DEFAULT_POLICY
    import json
    return json.loads(row['value'])
