"""전 target 이 공유하는 속도 제한. 병렬이면 총량이 target 수만큼 곱해진다."""
import asyncio
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from ratelimit import RateLimiter  # noqa: E402


async def hammer(limiter, workers, per_worker):
    async def one():
        for _ in range(per_worker):
            await limiter.acquire()
    t0 = time.monotonic()
    await asyncio.gather(*(one() for _ in range(workers)))
    return time.monotonic() - t0


class TestRateLimiter(unittest.TestCase):
    def test_total_rate_across_workers(self):
        """워커가 몇이든 합계가 상한을 넘지 않아야 한다."""
        lim = RateLimiter(10.0)
        elapsed = asyncio.run(hammer(lim, workers=4, per_worker=10))
        self.assertEqual(lim.count, 40)
        self.assertGreaterEqual(elapsed, 3.5)          # 40건 / 10초당 ≈ 3.9s
        self.assertLessEqual(40 / elapsed, 10.0 * 1.2)

    def test_single_worker(self):
        lim = RateLimiter(20.0)
        elapsed = asyncio.run(hammer(lim, workers=1, per_worker=10))
        self.assertLessEqual(10 / elapsed, 20.0 * 1.2)

    def test_counts_every_acquire(self):
        lim = RateLimiter(100.0)
        asyncio.run(hammer(lim, workers=3, per_worker=5))
        self.assertEqual(lim.count, 15)


if __name__ == "__main__":
    unittest.main(verbosity=2)
