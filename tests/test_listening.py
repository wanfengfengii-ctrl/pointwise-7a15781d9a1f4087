from release.packets import build_route_packet, encode_route_packet
from tests.support import RadioTestCase, origin


class ListeningTests(RadioTestCase):
    def test_first_listen_from_backup(self):
        packets = self.standard_issue()
        self.receive(packets['backup'])
        self.unplug_publisher()
        played = self.listen('first', ['K'])
        self.assert_played(played, [6], [origin('J1', 'J', 'backup')])
        self.assertEqual(self.get('/receipt', seat='desk', request_id='first'), played)

    def test_shared_voice_and_local_mute(self):
        packets = self.standard_issue(extra_seats=('reverse',))
        for route in ('main', 'backup'):
            self.receive(packets[route])
        for route in ('backup', 'main'):
            self.receive(packets[route], seat='reverse')
        self.unplug_publisher()
        expected_origins = [origin('J1', 'J', 'main'), origin('K1', 'K', 'main')]
        for seat in ('desk', 'reverse'):
            with self.subTest(seat=seat):
                self.assert_played(self.listen('open-mix', seat=seat), [10], expected_origins)
                muted = self.listen('muted', ['K'], seat=seat)
                self.assert_played(muted, [6], [origin('J1', 'J', 'main')])
                self.assertEqual(self.get('/receipt', seat=seat, request_id='muted'), muted)

    def test_wait_for_first_packet(self):
        packets = self.standard_issue()
        waiting = self.listen('held')
        self.assertEqual(waiting, {'status': 'waiting', 'seat': 'desk', 'beat': 'b', 'request_id': 'held'})
        self.get('/receipt', seat='desk', request_id='held', status=404)
        self.unplug_publisher()
        self.receive(packets['backup'])
        played = self.listen('held')
        self.assert_played(played, [6], [origin('J1', 'J', 'backup')])
        self.assertEqual(self.get('/receipt', seat='desk', request_id='held'), played)

    def test_receipt_survives_late_packet(self):
        packets = self.standard_issue()
        self.receive(packets['backup'])
        self.unplug_publisher()
        first = self.listen('original', ['K'])
        self.assert_played(first, [6], [origin('J1', 'J', 'backup')])
        self.receive(packets['main'])
        self.restart(online=False)
        self.assertEqual(self.listen('original', ['K']), first)
        self.assertEqual(self.listen('original', ['J'], status=409)['error'], 'listen_conflict')
        self.assertEqual(self.get('/receipt', seat='desk', request_id='original'), first)
        later = self.listen('new', ['K'])
        self.assert_played(later, [6], [origin('J1', 'J', 'main')])
        self.assertGreater(later['sequence'], first['sequence'])

    def test_receive_scope_and_replay(self):
        packets = self.standard_issue()
        self.open_round(round_id='another', seats=['other'], beats={'b': 2})
        self.assertEqual(self.receive(packets['main'], seat='other', status=422)['error'], 'packet_scope')
        wrong_length = encode_route_packet(build_route_packet(
            round_id='r', beat='b', issue_id='air-r', route='main', length=2,
            utterances=[{'utterance': 'J1', 'speaker': 'J', 'samples': [6, 0]}],
        ))
        self.assertEqual(self.receive(wrong_length, status=422)['error'], 'packet_format')
        tampered = {**packets['main'], 'route': 'backup'}
        self.assertEqual(self.receive(tampered, status=422)['error'], 'packet_identity')
        self.assertEqual(self.listen('none-on-this-seat')['status'], 'waiting')
        first = self.receive(packets['backup'])
        self.assertEqual(first['packet_id'], packets['backup']['packet_id'])
        self.unplug_publisher()
        self.assertEqual(self.receive(packets['backup']), first)
        self.assertEqual(self.listen('none-on-other-seat', seat='other')['status'], 'waiting')
        self.assert_played(self.listen('actual'), [6], [origin('J1', 'J', 'backup')])

    def test_conflicting_received_copy_leaves_inbox_unchanged(self):
        packets = self.standard_issue()
        self.receive(packets['backup'])
        conflicting_main = encode_route_packet(build_route_packet(
            round_id='r', beat='b', issue_id='air-r', route='main', length=1,
            utterances=[{'utterance': 'J1', 'speaker': 'J', 'samples': [9]}],
        ))
        self.unplug_publisher()
        self.assertEqual(self.receive(conflicting_main, status=409)['error'], 'copy_conflict')
        self.assert_played(self.listen('still-backup'), [6], [origin('J1', 'J', 'backup')])
        self.receive(packets['main'])
        self.assert_played(self.listen('valid-union'), [10], [origin('J1', 'J', 'main'), origin('K1', 'K', 'main')])

    def test_all_muted_and_late_main(self):
        packets = self.standard_issue(k=9)
        self.receive(packets['backup'])
        self.unplug_publisher()
        no_voice = self.listen('quiet', ['J'])
        self.assert_played(no_voice, [0], [])
        self.receive(packets['main'])
        self.assertEqual(self.listen('quiet', ['J']), no_voice)
        self.assert_played(self.listen('late', ['J']), [9], [origin('K1', 'K', 'main')])
        both_muted = self.listen('all', ['J', 'K'])
        self.assert_played(both_muted, [0], [])
        self.assertEqual(self.get('/receipt', seat='desk', request_id='all'), both_muted)

    def test_equal_clipped_routes_have_different_unmuted_originals(self):
        inputs = [('low', 'low-desk', 6), ('high', 'high-desk', 9)]
        releases = {
            round_id: self.standard_issue(round_id=round_id, seat=seat, k=k)
            for round_id, seat, k in inputs
        }
        self.unplug_publisher()
        for round_id, seat, k in inputs:
            with self.subTest(round_id=round_id):
                self.receive(releases[round_id]['main'], seat=seat)
                self.assert_played(self.listen('main-full', seat=seat), [10], [
                    origin('J1', 'J', 'main'), origin('K1', 'K', 'main'),
                ])
                self.assert_played(self.listen('main-k', ['J'], seat=seat), [k], [origin('K1', 'K', 'main')])
                self.receive(releases[round_id]['backup'], seat=seat)
                self.assert_played(self.listen('both-k', ['J'], seat=seat), [k], [origin('K1', 'K', 'main')])

    def test_clips_only_after_full_sum(self):
        self.open_round(beats={'b': 2})
        self.register('J1', 'J', [8, -8])
        self.register('J2', 'J', [8, -8])
        self.register('K1', 'K', [-7, 7])
        self.assign('main', ['J1', 'J2'])
        self.assign('backup', ['J1', 'K1'])
        for packet in self.issue()['packets']:
            self.receive(packet)
        self.unplug_publisher()
        self.assert_played(self.listen('sum'), [9, -9], [
            origin('J1', 'J', 'main'), origin('J2', 'J', 'main'), origin('K1', 'K', 'backup'),
        ])
        self.assert_played(self.listen('clip', ['K']), [10, -10], [
            origin('J1', 'J', 'main'), origin('J2', 'J', 'main'),
        ])
        self.assert_played(self.listen('zeros', ['K', 'J']), [0, 0], [])

    def test_mute_set_order_and_beat_binding(self):
        self.open_round(beats={'b': 1, 'next': 1})
        self.register('J1', 'J', [6])
        self.assign('main', ['J1'])
        self.assign('backup', ['J1'])
        self.receive(self.issue()['packets'][0])
        first = self.listen('set', ['J', 'K'])
        self.assertEqual(self.listen('set', ['K', 'J', 'K']), first)
        self.assertEqual(self.listen('set', ['K', 'J'], beat='next', status=409)['error'], 'listen_conflict')
        self.assertEqual(self.listen('next-number', beat='next')['status'], 'waiting')
