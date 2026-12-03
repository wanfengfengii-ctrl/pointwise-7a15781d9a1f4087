from release.packets import packet_identifier
from tests.support import RadioTestCase, origin


RETAKE_FIELDS = dict(
    retake_id='r1', round_id='r', seat='desk', beat='b',
    issue_id='air-r', original='J1', replacement='J2',
)


class RetakeTestBase(RadioTestCase):
    policy = 'on_arrival'

    def setUp(self):
        super().setUp()
        self.configure_policy(self.policy)

    def configure_policy(self, policy):
        from session.policy_config import set_policy
        from session.state_store import connect_store
        from session.http import SEAT_FILE
        db = connect_store(self.state / SEAT_FILE)
        try:
            set_policy(db, policy)
        finally:
            db.close()

    def retake_issue(self, *, main=('J1', 'K1'), backup=('J1',), k=6, extra_seats=()):
        self.open_round(seats=['desk', *extra_seats])
        self.register('J1', 'J', [6])
        self.register('J2', 'J', [4])
        self.register('K1', 'K', [k])
        self.assign('main', list(main))
        self.assign('backup', list(backup))
        issued = self.issue(issue_id='air-r')
        return {packet['route']: packet for packet in issued['packets']}

    def request_retake(self, *, status=200, **overrides):
        parameters = {**RETAKE_FIELDS, **overrides}
        return self.post('/retakes', status=status, **parameters)

    def accept(self, packet, *, seat='desk', status=200):
        return self.post('/retakes/accept', status=status, seat=seat, packet=packet)


class RetakeIssuanceTests(RetakeTestBase):
    def test_fixed_retake_packet_binds_all_fields(self):
        packets = self.retake_issue()
        reply = self.request_retake()
        self.assertEqual(reply['status'], 'issued')
        self.assertEqual(reply['policy'], 'on_arrival')
        packet = reply['packet']
        self.assertEqual(packet['version'], 2)
        self.assertEqual(packet['retake_id'], 'r1')
        self.assertEqual(packet['round_id'], 'r')
        self.assertEqual(packet['seat'], 'desk')
        self.assertEqual(packet['beat'], 'b')
        self.assertEqual(packet['issue_id'], 'air-r')
        self.assertEqual(packet['original'], 'J1')
        self.assertEqual(packet['replacement'], 'J2')
        self.assertEqual(packet['speaker'], 'J')
        self.assertEqual(packet['samples'], [4])
        self.assertEqual(packet['packet_id'], packet_identifier(packet))
        view = self.get('/retake-packet', retake_id='r1')
        self.assertEqual(view['packet'], packet)
        self.assertEqual(view['status'], 'pending')
        # 同号同参复领原出件回执。
        self.assertEqual(self.request_retake(), reply)
        self.assertEqual(self.get('/retake-packet', retake_id='r1')['packet'], packet)

    def test_issuance_rejects_invalid_requests(self):
        self.retake_issue()
        # 旧任次不在发行任一路。
        self.request_retake(original='J2', replacement='J1', status=422)
        # 补录已编入发行。
        self.request_retake(original='K1', replacement='J2', status=422)
        # 说话人不同。
        self.request_retake(original='K1', replacement='J1', status=422)
        # 未知引用。
        self.request_retake(issue_id='missing', status=404)
        self.request_retake(retake_id='r9', original='ghost', status=404)

    def test_same_number_different_binding_conflicts(self):
        self.retake_issue(extra_seats=('other',))
        first = self.request_retake()
        # 同号改绑另一席，语义合法但与既有绑定冲突。
        conflict = self.request_retake(seat='other', status=409)
        self.assertEqual(conflict['error'], 'retake_conflict')
        # 原号原参复领不变。
        self.assertEqual(self.request_retake(), first)

    def test_one_retake_per_seat_beat(self):
        self.retake_issue(extra_seats=('other',))
        first = self.request_retake()
        # 同席拍另一改读号被拒。
        self.request_retake(retake_id='r2', status=409)
        # 另一席可办各自的改读。
        other = self.request_retake(retake_id='r2', seat='other')
        self.assertEqual(other['status'], 'issued')
        # 串席复领同号冲突。
        self.request_retake(seat='other', status=409)
        # 原号原参复领不受影响。
        self.assertEqual(self.request_retake(), first)

    def test_publisher_offline_blocks_issuance_and_pickup(self):
        packets = self.retake_issue()
        self.unplug_publisher()
        self.assertEqual(self.request_retake(status=503)['error'], 'publisher_offline')
        self.assertEqual(
            self.get('/retake-packet', status=503, retake_id='r1')['error'],
            'publisher_offline',
        )


class RetakeApplicationTests(RetakeTestBase):
    def test_apply_with_backup_only_then_late_main_substitutes(self):
        packets = self.retake_issue()
        self.receive(packets['backup'])
        issued = self.request_retake()
        self.unplug_publisher()
        applied = self.accept(issued['packet'])
        self.assertEqual(applied['status'], 'applied')
        # 备路只含 J1（被改读为 J2=[4]），静音 K 后听到 4。
        played = self.listen('solo', ['K'])
        self.assert_played(played, [4], [origin('J2', 'J', 'backup')])
        self.assertEqual(played['retake'], {
            'retake_id': 'r1', 'original': 'J1', 'replacement': 'J2',
            'packet_id': packets['backup']['packet_id'],
        })
        # 未选中旧任次时照常出声且不附改读出处；J 被静音后补录 J2 同样静音。
        cue = self.listen('cue', ['J'])
        self.assert_played(cue, [0], [])
        self.assertNotIn('retake', cue)
        # 迟到主路点收后，改读仍生效，packet_id 指向当次选中旧任次的主路件。
        self.receive(packets['main'])
        full = self.listen('full')
        self.assert_played(full, [10], [origin('J2', 'J', 'main'), origin('K1', 'K', 'main')])
        self.assertEqual(full['retake']['packet_id'], packets['main']['packet_id'])
        # 装妥复领返回原结果。
        self.assertEqual(self.accept(issued['packet']), applied)

    def test_cross_seat_and_bad_packets_leave_results_untouched(self):
        packets = self.retake_issue(extra_seats=('other',))
        self.receive(packets['backup'])
        issued = self.request_retake()
        self.unplug_publisher()
        # 串席件 409。
        self.accept(issued['packet'], seat='other', status=409)
        # 坏件（内容与件号不符）不改变已办理结果。
        tampered = {**issued['packet'], 'samples': [9]}
        self.accept(tampered, status=422)
        # 未登记改读号的来件 404，席端不自行建档。
        wrong_id = {**issued['packet'], 'retake_id': 'r-other'}
        wrong_id['packet_id'] = packet_identifier(wrong_id)
        self.accept(wrong_id, status=404)
        # 本席装妥仍成功，前述坏件未占用资格。
        self.assertEqual(self.accept(issued['packet'])['status'], 'applied')

    def test_sealed_round_keeps_replay_but_rejects_new_business(self):
        packets = self.retake_issue()
        self.receive(packets['backup'])
        issued = self.request_retake()
        self.accept(issued['packet'])
        self.listen('first', ['J'])
        self.post('/seal', round_id='r', report_id='shift')
        # 封报后装妥复领照常。
        self.assertEqual(self.accept(issued['packet'])['status'], 'applied')
        # 封报后不再新办改读或新增返听。
        self.request_retake(retake_id='r2', status=409)
        self.listen('new', status=409)

    def test_report_carries_retake_object(self):
        packets = self.retake_issue()
        self.receive(packets['main'])
        issued = self.request_retake()
        self.accept(issued['packet'])
        changed = self.listen('solo', ['K'])
        report = self.post('/seal', round_id='r', report_id='shift')
        row = report['playback'][0]
        self.assertEqual(row['request_id'], 'solo')
        self.assertEqual(row['samples'], [4])
        self.assertEqual(row['retake'], changed['retake'])
        self.assertEqual(row['origins'], [origin('J2', 'J', 'main')])

    def test_muted_original_keeps_retake_eligible_and_survives_restart(self):
        packets = self.retake_issue()
        self.receive(packets['main'])
        issued = self.request_retake()
        # 静音 J 使旧读 J1 不入选，不产生使改读失格的正式首执。
        quiet = self.listen('quiet', ['J'])
        self.assert_played(quiet, [6], [origin('K1', 'K', 'main')])
        self.restart(online=False)
        # 重开（断源）后仍可装妥并复领原结果。
        applied = self.accept(issued['packet'])
        self.assertEqual(applied['status'], 'applied')
        self.assertEqual(self.accept(issued['packet']), applied)
        played = self.listen('solo', ['K'])
        self.assert_played(played, [4], [origin('J2', 'J', 'main')])

    def test_substitution_keeps_other_utterances_and_clips_after_full_sum(self):
        # J1=[6] 改读为 J2=[4]，与 K1=[6] 求和后再截幅。
        packets = self.retake_issue()
        self.receive(packets['main'])
        issued = self.request_retake()
        self.accept(issued['packet'])
        played = self.listen('full')
        # 4 + 6 = 10，未触顶，验证替换后再混音截幅。
        self.assert_played(played, [10], [origin('J2', 'J', 'main'), origin('K1', 'K', 'main')])
        self.assertEqual(played['retake']['original'], 'J1')
        self.assertEqual(played['retake']['replacement'], 'J2')


class OnArrivalPolicyTests(RetakeTestBase):
    policy = 'on_arrival'

    def test_first_listen_using_original_rejects_retake(self):
        packets = self.retake_issue()
        self.receive(packets['main'])
        self.request_retake()
        # 装妥前正常返听并实际使用旧读 J1。
        first = self.listen('first', ['K'])
        self.assert_played(first, [6], [origin('J1', 'J', 'main')])
        packet = self.get('/retake-packet', retake_id='r1')['packet']
        rejection = self.accept(packet, status=409)
        self.assertEqual(rejection['status'], 'rejected')
        # 失格结果可按号查询，原读仍可用。
        self.assertEqual(
            self.get('/retakes', seat='desk', retake_id='r1')['status'], 'rejected',
        )
        again = self.listen('again', ['K'])
        self.assert_played(again, [6], [origin('J1', 'J', 'main')])
        self.assertNotIn('retake', again)
        # 拒办复领仍是 409 同文档。
        self.assertEqual(self.accept(packet, status=409), rejection)

    def test_listen_without_original_still_plays_and_retake_can_apply(self):
        packets = self.retake_issue()
        self.receive(packets['main'])
        self.request_retake()
        # 静音 J：旧读 J1 不入选，返听照常且不使改读失格。
        cue = self.listen('cue', ['J'])
        self.assert_played(cue, [6], [origin('K1', 'K', 'main')])
        packet = self.get('/retake-packet', retake_id='r1')['packet']
        self.assertEqual(self.accept(packet)['status'], 'applied')

    def test_reserve_endpoint_unavailable_under_on_arrival(self):
        self.retake_issue()
        self.post('/retakes/reserve', status=409, **RETAKE_FIELDS)

    def test_seat_get_hides_pending_but_publisher_reports_it(self):
        packets = self.retake_issue()
        self.receive(packets['main'])
        self.request_retake()
        # 装妥前席端尚无可见结果（内部 pending 不暴露）。
        self.get('/retakes', status=404, seat='desk', retake_id='r1')
        # 发行端复领则显示 pending。
        view = self.get('/retake-packet', retake_id='r1')
        self.assertEqual(view['status'], 'pending')
        packet = view['packet']
        self.assertEqual(self.accept(packet)['status'], 'applied')
        # 装妥后两侧一致为 applied。
        self.assertEqual(self.get('/retakes', seat='desk', retake_id='r1')['status'], 'applied')
        self.assertEqual(self.get('/retake-packet', retake_id='r1')['status'], 'applied')


class ReservePolicyTests(RetakeTestBase):
    policy = 'reserve'

    def reserve(self, *, status=200, **overrides):
        return self.post('/retakes/reserve', status=status, **{**RETAKE_FIELDS, **overrides})

    def test_conflicting_listen_waits_until_applied(self):
        packets = self.retake_issue(extra_seats=('spare',))
        self.receive(packets['main'])
        reserved = self.reserve()
        self.assertEqual(reserved['status'], 'reserved')
        # 会用旧读的返听待核，无正式首执。
        pending = self.listen('during', status=202)
        self.assertEqual(pending, {'status': 'pending', 'seat': 'desk', 'beat': 'b', 'request_id': 'during'})
        self.get('/receipt', status=404, seat='desk', request_id='during')
        # 不使用旧读的合格返听照办。
        cue = self.listen('cue', ['J'])
        self.assert_played(cue, [6], [origin('K1', 'K', 'main')])
        # 他席无件，旧有无路等待仍返回 waiting。
        self.assertEqual(
            self.listen('held', seat='spare')['status'], 'waiting',
        )
        issued = self.request_retake()
        self.accept(issued['packet'])
        # 原请求号原参续办。
        played = self.listen('during')
        self.assert_played(played, [10], [origin('J2', 'J', 'main'), origin('K1', 'K', 'main')])
        self.assertEqual(played['retake']['packet_id'], packets['main']['packet_id'])
        self.assertEqual(
            self.get('/retakes', seat='desk', retake_id='r1')['status'], 'applied',
        )

    def test_reservation_requires_received_packet_and_replays(self):
        self.retake_issue()
        # 无实收依据不能保留。
        self.reserve(status=409)
        packets = self.get('/packets', round_id='r', beat='b')
        self.receive(packets[1])
        first = self.reserve()
        self.assertEqual(self.reserve(), first)
        self.assertEqual(
            self.get('/retakes', seat='desk', retake_id='r1')['status'], 'reserved',
        )

    def test_unknown_seat_result_returns_404(self):
        self.retake_issue()
        self.get('/retakes', status=404, seat='desk', retake_id='r1')

    def test_issuance_requires_prior_reservation_under_reserve_policy(self):
        packets = self.retake_issue()
        self.receive(packets['backup'])
        # 未保留先出件被拒，发行端不产生固定件。
        self.request_retake(status=409)
        self.get('/retake-packet', status=404, retake_id='r1')
        # 先保留，再出件，席端沿用同一条保留记录。
        self.reserve()
        issued = self.request_retake()
        self.assertEqual(issued['status'], 'issued')
        self.assertEqual(
            self.get('/retakes', seat='desk', retake_id='r1')['status'], 'reserved',
        )
