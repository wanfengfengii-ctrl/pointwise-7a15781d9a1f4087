from session.format_policy import ROUTES


def select_utterances(snapshot, muted):
    by_route = {packet['route']: packet for packet in snapshot}
    selected = {}
    for route in ROUTES:
        packet = by_route.get(route)
        if packet is None:
            continue
        for original in packet['utterances']:
            if original['speaker'] not in muted:
                selected.setdefault(original['utterance'], {**original, 'route': route})
    return [selected[utterance] for utterance in sorted(selected)]
