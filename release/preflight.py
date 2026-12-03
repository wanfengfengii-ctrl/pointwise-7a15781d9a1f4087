from release.coverage import resolve_coverage
from session.format_policy import validate_integer_samples
from session.seats import require_speaker
from source.timing import resolve_source_beat


def prepare_issue(db, seats_db, round_id, beat):
    context, length = resolve_source_beat(seats_db, round_id, beat)
    coverage = resolve_coverage(db, round_id, beat)
    for originals in coverage.values():
        for original in originals:
            require_speaker(context, original['speaker'])
            validate_integer_samples(original['samples'], length)
    return length, coverage
