from session.format_policy import ROUTES, RadioError
from source.intake import find_utterance
from source.route_assignment import read_route_assignments


def resolve_coverage(db, round_id, beat):
    assignments = read_route_assignments(db, round_id, beat)
    missing = [route for route in ROUTES if not assignments.get(route)]
    if missing:
        raise RadioError('coverage_incomplete', f'missing coverage for {", ".join(missing)}', 409)
    coverage = {}
    for route in ROUTES:
        originals = []
        for utterance in assignments[route]:
            original = find_utterance(db, round_id, beat, utterance)
            if original is None:
                raise RadioError('coverage_inconsistent', 'coverage refers to a missing original', 409)
            originals.append(original)
        coverage[route] = originals
    return coverage
