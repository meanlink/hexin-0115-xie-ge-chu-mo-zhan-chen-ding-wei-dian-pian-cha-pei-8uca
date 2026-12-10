"""查配推荐的在线延迟契约：同一槽口 100 回，至少 95 回在 2 毫秒内。"""
import gc
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from domain import west
from runtime.dispatch import invoke
from runtime.storage import transaction

BUDGET_MS = 2.0
ROUNDS = 100
REQUIRED_WITHIN_BUDGET = 95


class RecommendationLatencyTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.db = Path(cls.temp.name) / "latency.sqlite3"
        with transaction(cls.db) as conn:
            west.build_west(conn)
        # 预热连接池与查询计划，不把首轮启动成本计入。
        for _ in range(20):
            invoke('recommend-pad', {'relief': west.RELIEF}, 'viewer', cls.db)

    def setUp(self):
        # 计时窗口内禁用循环回收，避免与本测试无关的 GC 抢占造成假抖动。
        gc.collect()
        gc.disable()
        self.addCleanup(gc.enable)

    def test_p95_recommendation_within_two_milliseconds(self):
        samples = []
        for _ in range(ROUNDS):
            start = time.perf_counter()
            response = invoke('recommend-pad', {'relief': west.RELIEF}, 'viewer', self.db)
            samples.append((time.perf_counter() - start) * 1000.0)
            self.assertEqual(response['recommended'], west.PAD_B)
        within = sum(duration <= BUDGET_MS for duration in samples)
        ordered = sorted(samples)
        p95 = ordered[int(0.95 * ROUNDS) - 1]
        self.assertGreaterEqual(
            within, REQUIRED_WITHIN_BUDGET,
            f'only {within}/{ROUNDS} within {BUDGET_MS}ms; p95={p95:.3f}ms',
        )
        self.assertLessEqual(p95, BUDGET_MS)
