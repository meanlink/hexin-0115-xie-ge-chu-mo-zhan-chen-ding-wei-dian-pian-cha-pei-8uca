"""西厅查配场景：原凭证复测后仍有效、推荐齐平款、封存可追溯。"""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from domain import west
from runtime.dispatch import invoke
from runtime.errors import BusinessError
from runtime.storage import transaction


class WestScenarioCase(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.db = Path(temp.name) / "west.sqlite3"
        with transaction(self.db) as conn:
            west.build_west(conn)

    def call(self, command, body=None, role="operator", key=None):
        return invoke(command, body or {}, role, self.db, key)

    def rejected(self, status, command, body, role="operator", code=None, key=None):
        with self.assertRaises(BusinessError) as response:
            self.call(command, body, role, key=key)
        self.assertEqual(response.exception.status, status)
        if code is not None:
            self.assertEqual(response.exception.code, code)

    def test_each_pad_keeps_1024_plus_eight_recheck_samples(self):
        self.assertEqual(west.sample_counts(self.db), {
            west.PAD_A: west.SAMPLES_PER_PAD + west.RECHECK_ROUNDS,
            west.PAD_B: west.SAMPLES_PER_PAD + west.RECHECK_ROUNDS,
        })

    def test_original_certificates_still_fit_after_identical_rechecks(self):
        response = self.call('compatible-pads', {'relief': west.RELIEF}, 'viewer')
        self.assertEqual(response['reason'], 'fit')
        self.assertEqual(response['count'], 2)
        self.assertEqual(
            sorted(pair['pad'] for pair in response['pairs']),
            [west.PAD_A, west.PAD_B],
        )
        # 原凭证引用的是首批留样 m0000，而不是复测读数。
        for pair, pad in ((west.PAIR_A, west.PAD_A), (west.PAIR_B, west.PAD_B)):
            record = self.call('fit-record', {'pair': pair}, 'viewer')
            self.assertEqual(record['measurement'], f'{pad}-m0000')
            self.assertEqual(record['state'], 'verified')

    def test_recommendation_picks_flush_pad_over_low_force_pad(self):
        response = self.call('recommend-pad', {'relief': west.RELIEF}, 'viewer')
        self.assertEqual(response['recommended'], west.PAD_B)
        self.assertEqual(response['reason'], 'flush_then_low_force')
        # 乙款与槽口齐平（落差为零）；甲款虽省力但有 4 个单位落差。
        self.assertEqual(response['gap'], 0)
        jia = self.call(
            'measure-record', {'measurement': f'{west.PAD_A}-m0000'}, 'viewer',
        )
        self.assertLess(jia['press_force'], response['press_force'])

    def test_original_certificate_can_still_mount_after_rechecks(self):
        body = {'fixing': 'slot-a', 'pair': west.PAIR_A, 'case_room': 'west',
                'pair_generation': 1}
        mounted = self.call('mount-spacer', body, 'admin')
        self.assertEqual(mounted['pair'], west.PAIR_A)
        remaining = self.call('pad-record', {'pad': west.PAD_A}, 'viewer')['remaining']
        self.assertEqual(remaining, 2047)

    def test_mount_retry_with_same_key_does_not_deduct_twice(self):
        body = {'fixing': west.FIXING, 'pair': west.PAIR_B, 'case_room': 'west',
                'pair_generation': 1}
        first = self.call('mount-spacer', body, 'admin', key='receipt-1')
        retry = self.call('mount-spacer', body, 'admin', key='receipt-1')
        self.assertEqual(first, retry)
        remaining = self.call('pad-record', {'pad': west.PAD_B}, 'viewer')['remaining']
        self.assertEqual(remaining, 2047)

    def test_same_key_with_different_body_is_rejected(self):
        body = {'fixing': west.FIXING, 'pair': west.PAIR_B, 'case_room': 'west',
                'pair_generation': 1}
        self.call('mount-spacer', body, 'admin', key='receipt-2')
        # 同键不同 body：幂等摘要校验先于处理器，返回 409 且不扣片。
        changed = dict(body, case_room='east')
        self.rejected(409, 'mount-spacer', changed, 'admin', 'business_rule', key='receipt-2')
        remaining = self.call('pad-record', {'pad': west.PAD_B}, 'viewer')['remaining']
        self.assertEqual(remaining, 2047)

    def test_late_seal_marks_order_inspect_immediately_and_trace_reports_it(self):
        body = {'fixing': west.FIXING, 'pair': west.PAIR_B, 'case_room': 'west',
                'pair_generation': 1}
        self.call('mount-spacer', body, 'admin', key='receipt-3')
        sealed_measurement = f'{west.PAD_B}-m0000'
        seal = self.call(
            'seal-sample',
            {'seal': 'seal-1', 'measurement': sealed_measurement,
             'revision': 1, 'reason': 'late hold'},
            'admin',
        )
        self.assertEqual(seal['status'], 'sealed')
        self.assertEqual(seal['inspection'], [west.FIXING])

        trace = self.call('mount-trace', {'fixing': west.FIXING}, 'viewer')
        self.assertEqual(trace['mounting_status'], 'inspect')
        self.assertEqual(trace['sample_status'], 'sealed')
        # 凭原单当即查到当初装的垫片和留样号。
        self.assertEqual(trace['pad'], west.PAD_B)
        self.assertEqual(trace['measurement'], sealed_measurement)

        fit = self.call('fit-record', {'pair': west.PAIR_B}, 'viewer')
        self.assertEqual(fit['state'], 'superseded')

    def test_sealed_sample_drops_out_but_equivalent_sample_keeps_recommendation(self):
        self.call(
            'seal-sample',
            {'seal': 'seal-2', 'measurement': f'{west.PAD_B}-m0000',
             'revision': 1, 'reason': 'late hold'},
            'admin',
        )
        response = self.call('recommend-pad', {'relief': west.RELIEF}, 'viewer')
        # 仍有 1023 份同值留样，推荐款不变，但依据换成另一份留样。
        self.assertEqual(response['recommended'], west.PAD_B)
        self.assertNotEqual(response['measurement'], f'{west.PAD_B}-m0000')

    def test_seal_requires_current_revision(self):
        self.rejected(
            409,
            'seal-sample',
            {'seal': 'seal-3', 'measurement': f'{west.PAD_A}-m0000',
             'revision': 9, 'reason': 'stale'},
            'admin', 'stale_revision',
        )

    def test_sealed_measurement_cannot_support_a_new_mount(self):
        self.call(
            'seal-sample',
            {'seal': 'seal-4', 'measurement': f'{west.PAD_A}-m0000',
             'revision': 1, 'reason': 'late hold'},
            'admin',
        )
        self.rejected(
            409, 'mount-spacer',
            {'fixing': 'slot-a', 'pair': west.PAIR_A, 'case_room': 'west',
             'pair_generation': 1},
            'admin', 'fit_invalid',
        )
