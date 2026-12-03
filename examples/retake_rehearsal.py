import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from examples.demo import check, request, running
from release.packets import packet_identifier
from session.http import initialize_project


ROUND = 'retake-rehearsal'
BEAT = 'opening'
DESK = 'desk'
SPARE = 'spare'
FIELDS = dict(retake_id='r1', round_id=ROUND, seat=DESK, beat=BEAT,
              issue_id='air', original='J0', replacement='J1')


def seed(port):
    request(port, 'POST', '/open', round_id=ROUND, seats=[DESK, SPARE],
            speakers=['J', 'K'], beats={BEAT: 1})
    for utterance, speaker, value in (('J0', 'J', 6), ('J1', 'J', 4), ('K1', 'K', 6)):
        request(port, 'POST', '/register', round_id=ROUND, beat=BEAT,
                utterance=utterance, speaker=speaker, samples=[value])
    for route, names in (('main', ['J0', 'K1']), ('backup', ['K1'])):
        request(port, 'POST', '/assign', round_id=ROUND, beat=BEAT, route=route, utterances=names)
    issue = request(port, 'POST', '/issue', round_id=ROUND, beat=BEAT, issue_id='air')
    return {packet['route']: packet for packet in issue['packets']}


def listen(port, number, mute=(), *, seat=DESK, status=200):
    return request(port, 'POST', '/listen', status=status, seat=seat, beat=BEAT,
                   request_id=number, mute=list(mute))


def audio(receipt, value, *utterances):
    check(receipt['status'], 'played', 'formal receipt')
    check(receipt['samples'], [value], 'samples')
    check(sorted(origin['utterance'] for origin in receipt['origins']), sorted(utterances), 'actual origins')


def reserve(port):
    reply = request(port, 'POST', '/retakes/reserve', **FIELDS)
    check(reply['status'], 'reserved', 'seat reservation')
    return reply


def prepare(port, policy):
    if policy == 'reserve':
        first = reserve(port)
        check(reserve(port), first, 'same-number reservation replay')
    issue = request(port, 'POST', '/retakes', **FIELDS)
    check((issue['status'], issue['policy']), ('issued', policy), 'immutable issuance reply')
    view = request(port, 'GET', '/retake-packet', retake_id='r1')
    check(view['packet'], issue['packet'], 'fixed packet pickup')
    check(view['status'], 'reserved' if policy == 'reserve' else 'pending', 'before seat acceptance')
    return issue


def accept(port, issue, *, seat=DESK, status=200):
    return request(port, 'POST', '/retakes/accept', status=status, seat=seat, packet=issue['packet'])


def baseline(state):
    with running(state, online=True) as port:
        packets = seed(port)
        main = packets['main']
        request(port, 'POST', '/receive', seat=DESK, packet=main)
        audio(listen(port, 'cue', ['J']), 6, 'K1')
        clipped = listen(port, 'both')
        audio(clipped, 10, 'J0', 'K1')
        frozen = request(port, 'POST', '/issue', status=409, round_id=ROUND, beat=BEAT, issue_id='air-v2')
        check(frozen['error'], 'beat_frozen', 'original release stays fixed')
        reissue = dict(main, issue_id='air-v2')
        reissue['packet_id'] = packet_identifier(reissue)
    with running(state, online=False) as port:
        request(port, 'GET', '/issue', status=503, issue_id='air')
        conflict = request(port, 'POST', '/receive', status=409, seat=DESK, packet=reissue)
        check(conflict['error'], 'packet_conflict', 'another issue is not another route')
        solo = listen(port, 'solo', ['K'])
        audio(solo, 6, 'J0')
        check(request(port, 'GET', '/receipt', seat=DESK, request_id='both'), clipped, 'prior formal receipt')
    return {'mixed': clipped['samples'], 'offline_solo': solo['samples'], 'solo_origin': 'J0'}


def late_route(state, policy):
    with running(state, online=True) as port:
        packets = seed(port)
        request(port, 'POST', '/receive', seat=DESK, packet=packets['backup'])
        request(port, 'POST', '/receive', seat=SPARE, packet=packets['main'])
        prior = listen(port, 'backup')
        audio(prior, 6, 'K1')
        issue = prepare(port, policy)
    with running(state, online=False) as port:
        request(port, 'GET', '/retake-packet', status=503, retake_id='r1')
        accept(port, issue, seat=SPARE, status=409)
        applied = accept(port, issue)
        check(applied['status'], 'applied', 'application without publisher')
        still_backup = listen(port, 'backup-again')
        audio(still_backup, 6, 'K1')
        check('retake' in still_backup, False, 'no replacement without its original route')
        request(port, 'POST', '/receive', seat=DESK, packet=packets['main'])
        changed = listen(port, 'solo', ['K'])
        audio(changed, 4, 'J1')
        audio(listen(port, 'solo', ['K'], seat=SPARE), 6, 'J0')
        expected = dict(retake_id='r1', original='J0', replacement='J1', packet_id=packets['main']['packet_id'])
        check(changed['retake'], expected, 'origin of substituted samples')
        report = request(port, 'POST', '/seal', round_id=ROUND, report_id='shift')
        row = next(record for record in report['playback'] if record['seat'] == DESK and record['request_id'] == 'solo')
        check((row['retake'], row['samples']), (expected, [4]), 'sealed substitution')
    with running(state, online=False) as port:
        check(accept(port, issue), applied, 'application replay after restart and seal')
        check(request(port, 'GET', '/receipt', seat=DESK, request_id='backup'), prior, 'prior receipt after restart')
        check(request(port, 'GET', '/report', report_id='shift'), report, 'stored report after restart')
    with running(state, online=True) as port:
        check(request(port, 'POST', '/retakes', **FIELDS), issue, 'original issuing reply')
        request(port, 'POST', '/retakes', status=409, **dict(FIELDS, seat=SPARE))
        view = request(port, 'GET', '/retake-packet', retake_id='r1')
        check((view['status'], view['packet']), ('applied', issue['packet']), 'publisher pickup after reconnection')
    return {'offline_solo': changed['samples'], 'retake': changed['retake']}


def in_transit(state, policy):
    with running(state, online=True) as port:
        packets = seed(port)
        request(port, 'POST', '/receive', seat=DESK, packet=packets['main'])
        audio(listen(port, 'first-cue', ['J']), 6, 'K1')
        issue = prepare(port, policy)
    with running(state, online=False) as port:
        audio(listen(port, 'later-cue', ['J']), 6, 'K1')
        if policy == 'reserve':
            held = listen(port, 'during', status=202)
            check(held['status'], 'pending', 'only a conflicting listen waits')
            request(port, 'GET', '/receipt', status=404, seat=DESK, request_id='during')
            accept(port, issue)
            audio(listen(port, 'during'), 10, 'J1', 'K1')
            expected = 'applied'
        else:
            audio(listen(port, 'during'), 10, 'J0', 'K1')
            accept(port, issue, status=409)
            audio(listen(port, 'solo-after-denial', ['K']), 6, 'J0')
            expected = 'rejected'
        state_view = request(port, 'GET', '/retakes', seat=DESK, retake_id='r1')
        check(state_view['status'], expected, 'terminal seat result without publisher')
    with running(state, online=True) as port:
        view = request(port, 'GET', '/retake-packet', retake_id='r1')
        check((view['status'], view['packet']), (expected, issue['packet']), 'terminal result and unchanged packet')
    return {'policy': policy, 'terminal_status': expected}


def main():
    parser = argparse.ArgumentParser(description='Rehearse one seat-specific replacement over HTTP.')
    parser.add_argument('--target', choices=('reserve', 'on_arrival'))
    args = parser.parse_args()
    with TemporaryDirectory(prefix='heting-retake-') as directory:
        root = Path(directory)
        campaigns = ((baseline,),) if args.target is None else ((late_route, args.target), (in_transit, args.target))
        for run, *parameters in campaigns:
            state = root / run.__name__
            initialize_project(state, policy=args.target)
            result = run(state, *parameters)
            print(json.dumps({'case': run.__name__, **result}, ensure_ascii=False))


if __name__ == '__main__':
    main()
