from dataclasses import dataclass

from release.packets import packet_identifier
from session.format_policy import RadioError


RETAKE_VERSION = 2


@dataclass(frozen=True)
class RetakePacket:
    retake_id: str
    round_id: str
    seat: str
    beat: str
    issue_id: str
    original: str
    replacement: str
    speaker: str
    length: int
    samples: tuple[int, ...]


def build_retake_packet(*, retake_id, round_id, seat, beat, issue_id, original,
                        replacement, speaker, length, samples):
    return RetakePacket(
        retake_id=retake_id, round_id=round_id, seat=seat, beat=beat,
        issue_id=issue_id, original=original, replacement=replacement,
        speaker=speaker, samples=tuple(samples), length=length,
    )


def encode_retake_packet(packet):
    document = {
        'version': RETAKE_VERSION,
        'retake_id': packet.retake_id,
        'round_id': packet.round_id,
        'seat': packet.seat,
        'beat': packet.beat,
        'issue_id': packet.issue_id,
        'original': packet.original,
        'replacement': packet.replacement,
        'speaker': packet.speaker,
        'length': packet.length,
        'samples': list(packet.samples),
    }
    document['packet_id'] = packet_identifier(document)
    return document


RETAKE_FIELDS = {
    'version', 'retake_id', 'round_id', 'seat', 'beat', 'issue_id',
    'original', 'replacement', 'speaker', 'length', 'samples', 'packet_id',
}


def decode_retake_packet(document):
    if not isinstance(document, dict) or document.keys() != RETAKE_FIELDS:
        raise RadioError('invalid_packet', 'retake packet has an invalid shape')
    if type(document['version']) is not int or document['version'] != RETAKE_VERSION:
        raise RadioError('invalid_packet', 'retake packet version is unsupported')
    if packet_identifier(document) != document['packet_id']:
        raise RadioError('packet_identity', 'retake packet number does not match its content')
    return document
