"""西厅触摸展件查配场景。

两款软木垫片各保留 1024 份同读数留样；每款在原留样之外再复测八遍，
复测值与原值完全相同。原留样仍有效时，两款都能凭原证试装；
查配推荐给出唯一一款，并满足同一槽口反复查询的低延迟要求。
"""
from contextlib import closing
import time

from runtime import storage

RELIEF = 'relief-west'
PAD_A = 'pad-jia'
PAD_B = 'pad-yi'
PAIR_A = 'fit-jia'
PAIR_B = 'fit-yi'
FIXING = 'slot-west-1'
SAMPLES_PER_PAD = 1024
RECHECK_ROUNDS = 8
QUERY_ROUNDS = 100


def _register_intake(conn):
    conn.execute(
        "INSERT INTO reliefs(relief, case_room, mouth, depth, limit_force, finish) "
        "VALUES (?, 'west', 24, 10, 120, 'cork')",
        (RELIEF,),
    )
    # 甲款：按起来省力（压力低），但厚度浅，装入后有落差。
    conn.execute(
        "INSERT INTO pads(pad, lot, width, depth, stiffness, finish, remaining) "
        "VALUES (?, 'WJ', 24, 6, 20, 'cork', 2048)",
        (PAD_A,),
    )
    # 乙款：厚度与槽口齐平，手指滑过没有落差，压力仍在限值内。
    conn.execute(
        "INSERT INTO pads(pad, lot, width, depth, stiffness, finish, remaining) "
        "VALUES (?, 'WY', 24, 10, 30, 'cork', 2048)",
        (PAD_B,),
    )
    rows = []
    for pad, depth, force in ((PAD_A, 6, 40), (PAD_B, 10, 70)):
        for index in range(SAMPLES_PER_PAD):
            rows.append((f'{pad}-m{index:04d}', pad, 24, depth, force, 'west-line'))
    conn.executemany(
        'INSERT INTO measurements(measurement, pad, measured_width, measured_depth, press_force, operator) '
        'VALUES (?, ?, ?, ?, ?, ?)',
        rows,
    )


def _recheck_eight_times(conn):
    """两款各复测八遍，宽、深、压力照原数；新读数不影响原凭证。"""
    extra = []
    for pad, depth, force in ((PAD_A, 6, 40), (PAD_B, 10, 70)):
        for round_no in range(RECHECK_ROUNDS):
            extra.append((f'{pad}-recheck-{round_no+1}', pad, 24, depth, force, 'west-line'))
    conn.executemany(
        'INSERT INTO measurements(measurement, pad, measured_width, measured_depth, press_force, operator) '
        'VALUES (?, ?, ?, ?, ?, ?)',
        extra,
    )


def _prove_original_pairs(conn):
    for pair, pad, measurement in (
        (PAIR_A, PAD_A, f'{PAD_A}-m0000'),
        (PAIR_B, PAD_B, f'{PAD_B}-m0000'),
    ):
        conn.execute(
            'INSERT INTO fit_trials(pair, relief, pad, measurement, expected_version, relief_revision) '
            "VALUES (?, ?, ?, ?, 1, 1)",
            (pair, RELIEF, pad, measurement),
        )


def build_west(conn):
    """在给定连接上构建西厅场景（不含任何写签单动作）。"""
    _register_intake(conn)
    _recheck_eight_times(conn)
    _prove_original_pairs(conn)
    return {
        'relief': RELIEF,
        'pads': [PAD_A, PAD_B],
        'samples_per_pad': SAMPLES_PER_PAD,
        'recheck_rounds': RECHECK_ROUNDS,
    }


def _recommendation_latency(path):
    from runtime.dispatch import invoke
    # 预热，避免把首次连接与 schema 检查计入 100 回。
    invoke('recommend-pad', {'relief': RELIEF}, 'viewer', path)
    samples = []
    for _ in range(QUERY_ROUNDS):
        start = time.perf_counter()
        invoke('recommend-pad', {'relief': RELIEF}, 'viewer', path)
        samples.append((time.perf_counter() - start) * 1000.0)
    ordered = sorted(samples)
    return {
        'rounds': QUERY_ROUNDS,
        'p95_ms': round(ordered[int(0.95 * QUERY_ROUNDS) - 1], 4),
        'max_ms': round(ordered[-1], 4),
        'mean_ms': round(sum(samples) / len(samples), 4),
    }


def demo_west(path):
    from runtime.dispatch import invoke
    with storage.transaction(path) as conn:
        build_west(conn)

    output = {}
    # 复测之后原凭证仍有效：两款都能凭原证试装。
    compatible = invoke('compatible-pads', {'relief': RELIEF}, 'viewer', path)
    output['compatible_after_recheck'] = {
        'count': compatible['count'],
        'pads': sorted(pair['pad'] for pair in compatible['pairs']),
        'reason': compatible['reason'],
    }
    # 槽口只装一片：推荐齐平的乙款。
    output['recommendation'] = invoke('recommend-pad', {'relief': RELIEF}, 'viewer', path)
    # 同一槽口查 100 回，至少 95 回在 2 毫秒内。
    output['latency'] = _recommendation_latency(path)

    # 西厅按推荐签试装单；回执没收到时用同一请求键重试，不重复扣片。
    mount_body = {
        'fixing': FIXING, 'pair': PAIR_B, 'case_room': 'west', 'pair_generation': 1,
    }
    first = invoke('mount-spacer', mount_body, 'admin', path, request_key='west-receipt-1')
    retry = invoke('mount-spacer', mount_body, 'admin', path, request_key='west-receipt-1')
    output['mount'] = {'first': first, 'retry_identical': first == retry}
    remaining = invoke('pad-record', {'pad': PAD_B}, 'viewer', path)['remaining']
    output['stock_after_retry'] = {'pad': PAD_B, 'remaining': remaining, 'deducted_once': remaining == 2047}

    # 签单依据的留样晚到封存记录：即使还有同值留样，原单当即查到待复检与追溯信息。
    sealed_measurement = f'{PAD_B}-m0000'
    output['seal'] = invoke(
        'seal-sample',
        {'seal': 'seal-west-1', 'measurement': sealed_measurement, 'revision': 1,
         'reason': 'late archive hold'},
        'admin', path,
    )
    output['trace'] = invoke('mount-trace', {'fixing': FIXING}, 'viewer', path)
    output['still_recommended_using_other_sample'] = invoke(
        'recommend-pad', {'relief': RELIEF}, 'viewer', path,
    )
    return output


def replay(path=None):
    if path is None:
        from tempfile import TemporaryDirectory
        with TemporaryDirectory(prefix='west-replay-') as directory:
            db = storage.location().__class__(directory) / 'west.sqlite3'
            return demo_west(db)
    return demo_west(path)


def sample_counts(path):
    with closing(storage.connect(path)) as conn:
        return {
            pad: conn.execute(
                'SELECT count(*) FROM measurements WHERE pad=?', (pad,),
            ).fetchone()[0]
            for pad in (PAD_A, PAD_B)
        }
