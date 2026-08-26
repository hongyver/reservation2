"""전 target 이 공유하는 요청 속도 제한.

target 을 병렬로 돌리면 각자 제 속도로 쏘게 되어 서버가 받는 총량은 target 수만큼
곱해진다. 협회 서버는 소규모라 합계를 기준으로 조인다.
"""
import asyncio
import time


class RateLimiter:
    def __init__(self, per_sec: float):
        self.interval = 1.0 / per_sec if per_sec > 0 else 0.0
        self._lock = asyncio.Lock()
        self._next = 0.0
        self.count = 0          # 실제로 나간 요청 수. 검증에 쓴다.

    async def acquire(self):
        async with self._lock:
            now = time.monotonic()
            wait = max(0.0, self._next - now)
            self._next = max(now, self._next) + self.interval
            self.count += 1
        if wait:
            await asyncio.sleep(wait)
