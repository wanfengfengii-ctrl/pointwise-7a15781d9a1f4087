from listen.inbox import read_received_snapshot, store_received_packet
from release.packets import PACKET_VERSION, packet_identifier
from session.beat_sheet import resolve_beat
from session.format_policy import (
    RadioError, require_id, require_route, validate_block_length, validate_integer_samples,
)
from session.opening import load_seat_context
from session.seats import require_speaker
from session.state_store import write_transaction


PACKET_FIELDS = {
    'version', 'packet_id', 'round_id', 'beat', 'issue_id', 'route', 'length', 'utterances',
}


def decode_received_packet(packet, context):
    if not isinstance(packet, dict) or packet.keys() != PACKET_FIELDS:
        raise RadioError('invalid_packet', 'packet has an invalid shape')
    if type(packet['version']) is not int or packet['version'] != PACKET_VERSION:
        raise RadioError('invalid_packet', 'packet version is unsupported')
    require_id(packet['packet_id'], 'packet_id')
    require_id(packet['issue_id'], 'issue_id')
    require_id(packet['round_id'], 'round_id')
    require_id(packet['beat'], 'beat')
    require_route(packet['route'])
    if packet['round_id'] != context['round_id'] or packet['beat'] not in context['beats']:
        raise RadioError('packet_scope', 'packet does not belong to this seat’s round and beat')
    length = resolve_beat(context, packet['beat'])
    if validate_block_length(packet['length']) != length:
        raise RadioError('packet_format', 'packet block length disagrees with the beat')
    originals = packet['utterances']
    if not isinstance(originals, list) or not originals:
        raise RadioError('invalid_packet', 'packet must carry at least one utterance')
    seen = set()
    for original in originals:
        if not isinstance(original, dict) or original.keys() != {'utterance', 'speaker', 'samples'}:
            raise RadioError('invalid_packet', 'packet utterance has an invalid shape')
        utterance = require_id(original['utterance'], 'utterance')
        if utterance in seen:
            raise RadioError('invalid_packet', 'packet repeats one utterance')
        seen.add(utterance)
        require_speaker(context, original['speaker'])
        validate_integer_samples(original['samples'], length)
    if packet_identifier(packet) != packet['packet_id']:
        raise RadioError('packet_identity', 'packet number does not match its content')
    return packet


def assert_compatible_received_copies(packet, received):
    incoming = {item['utterance']: item for item in packet['utterances']}
    for existing in received:
        if existing['issue_id'] != packet['issue_id']:
            raise RadioError('packet_conflict', 'packets belong to different issues', 409)
        if existing['route'] == packet['route'] and existing != packet:
            raise RadioError('packet_conflict', 'a different packet for this route is already received', 409)
        for item in existing['utterances']:
            other = incoming.get(item['utterance'])
            if other is not None and other != item:
                raise RadioError('copy_conflict', 'received copies disagree on an utterance', 409)


def receive_packet(db, /, *, seat, packet):
    with write_transaction(db):
        context = load_seat_context(db, seat)
        received = decode_received_packet(packet, context)
        snapshot = read_received_snapshot(db, seat, context['round_id'], received['beat'])
        assert_compatible_received_copies(received, snapshot)
        if all(item['packet_id'] != received['packet_id'] for item in snapshot):
            store_received_packet(db, seat, received)
    return {
        'status': 'received', 'seat': seat, 'round_id': received['round_id'],
        'beat': received['beat'], 'route': received['route'], 'packet_id': received['packet_id'],
    }
