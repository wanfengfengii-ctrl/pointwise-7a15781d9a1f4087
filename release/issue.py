from release.packets import build_route_packet, encode_route_packet
from release.preflight import prepare_issue
from release.retrieval import find_issue_receipt, initialize_release_index, record_issue
from session.format_policy import ROUTES, RadioError, require_id
from session.state_store import write_transaction
from source.freeze import assert_beat_editable, freeze_beat, initialize_freeze_store
from source.intake import initialize_source_store
from source.route_assignment import initialize_assignment_store


def initialize_publisher_store(db):
    with write_transaction(db):
        initialize_source_store(db)
        initialize_assignment_store(db)
        initialize_freeze_store(db)
        initialize_release_index(db)


def issue_packets(db, seats_db, /, *, round_id, beat, issue_id):
    require_id(round_id, 'round_id')
    require_id(beat, 'beat')
    require_id(issue_id, 'issue_id')
    with write_transaction(db):
        previous = find_issue_receipt(db, issue_id)
        if previous is not None:
            if (previous['round_id'], previous['beat']) != (round_id, beat):
                raise RadioError('issue_conflict', 'issue number is bound to another round or beat', 409)
            return previous
        assert_beat_editable(db, round_id, beat)
        length, coverage = prepare_issue(db, seats_db, round_id, beat)
        freeze_beat(db, round_id, beat)
        packets = []
        for route in ROUTES:
            packet = build_route_packet(
                round_id=round_id, beat=beat, issue_id=issue_id, route=route,
                length=length, utterances=coverage[route],
            )
            packets.append(encode_route_packet(packet))
        record_issue(db, issue_id, round_id, beat, packets)
        return find_issue_receipt(db, issue_id)
