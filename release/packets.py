import hashlib
import json
from dataclasses import dataclass


PACKET_VERSION = 1


@dataclass(frozen=True)
class IssuedPacket:
    round_id: str
    beat: str
    issue_id: str
    route: str
    length: int
    utterances: tuple[tuple[str, str, tuple[int, ...]], ...]


def build_route_packet(*, round_id, beat, issue_id, route, length, utterances):
    originals = sorted(utterances, key=lambda item: item['utterance'])
    return IssuedPacket(
        round_id=round_id,
        beat=beat,
        issue_id=issue_id,
        route=route,
        length=length,
        utterances=tuple(
            (item['utterance'], item['speaker'], tuple(item['samples']))
            for item in originals
        ),
    )


def packet_identifier(document):
    body = {key: value for key, value in document.items() if key != 'packet_id'}
    encoded = json.dumps(body, sort_keys=True, separators=(',', ':'), allow_nan=False)
    return hashlib.sha256(encoded.encode('ascii')).hexdigest()


def encode_route_packet(packet):
    document = {
        'version': PACKET_VERSION,
        'round_id': packet.round_id,
        'beat': packet.beat,
        'issue_id': packet.issue_id,
        'route': packet.route,
        'length': packet.length,
        'utterances': [
            {'utterance': utterance, 'speaker': speaker, 'samples': list(samples)}
            for utterance, speaker, samples in packet.utterances
        ],
    }
    document['packet_id'] = packet_identifier(document)
    return document
