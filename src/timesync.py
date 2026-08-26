"""서버 시각에 맞춰 오픈 순간을 맞추기 위한 동기화.

로컬 시계가 NTP로 맞춰져 있어도 서버와는 어긋난다. 오픈런은 그 오차가
그대로 손해라서, 서버가 내려주는 Date 헤더를 기준으로 삼는다.

Date 헤더는 초 단위 해상도뿐이라 값을 그대로 쓰면 최대 1초가 틀어진다.
대신 헤더의 초가 바뀌는 경계를 포착하면 그 순간이 서버의 정확한 초 시작점이고,
오차는 폴링 간격과 RTT 절반 수준으로 줄어든다.
"""
import statistics
import time
from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))


def _parse_date(header: str) -> datetime:
    return datetime.strptime(header, "%a, %d %b %Y %H:%M:%S %Z").replace(
        tzinfo=timezone.utc
    )


def _probe(session, url):
    """(서버시각, 요청 중간시점의 로컬 monotonic, 로컬 벽시계) 한 쌍."""
    t0 = time.time()
    r = session.head(url, timeout=10)
    t1 = time.time()
    return _parse_date(r.headers["Date"]), (t0 + t1) / 2, t1 - t0


def measure_offset(session, url, samples: int = 6, interval: float = 0.12,
                   max_rtt: float = 0.25):
    """local_walltime + offset ≈ 서버 시각(UTC epoch) 인 offset(초)을 구한다.

    초 경계가 넘어가는 프로브를 찾아, 그 초의 시작과 로컬 시각의 차를 오프셋으로 쓴다.
    단 서버 초가 **정확히 1 증가**한 경우만 인정한다. 프로브가 지연되어 2초 이상
    건너뛰면 직전 프로브와 현재 사이 어디서 넘어갔는지 알 수 없고, 그대로 쓰면
    건너뛴 만큼이 통째로 오차가 된다(실제로 +2초가 나왔다).
    응답이 느린 프로브도 경계 위치가 흐려지므로 버린다.
    """
    offsets, rtts = [], []
    prev_sec = None
    # 경계는 1초에 한 번뿐이라 samples 개를 모으려면 최소 samples 초가 필요하다.
    deadline = time.time() + samples * 1.5 + 5

    while len(offsets) < samples and time.time() < deadline:
        try:
            server_dt, local_mid, rtt = _probe(session, url)
        except Exception:
            time.sleep(interval)
            continue
        sec = server_dt.timestamp()
        if prev_sec is not None and sec == prev_sec + 1 and rtt <= max_rtt:
            offsets.append(sec - local_mid)
            rtts.append(rtt)
        prev_sec = sec
        time.sleep(interval)

    if offsets:
        spread = max(offsets) - min(offsets)
        # 경계 포착이 제대로 됐다면 산포는 프로브 간격 수준을 넘지 않는다.
        return statistics.median(offsets), statistics.median(rtts), spread <= interval * 3

    server_dt, local_mid, rtt = _probe(session, url)
    return server_dt.timestamp() - local_mid, rtt, False


class ServerClock:
    def __init__(self, session, url, samples: int = 8):
        self.offset, self.rtt, self.precise = measure_offset(session, url, samples)

    def now(self) -> datetime:
        return datetime.fromtimestamp(time.time() + self.offset, tz=KST)

    def seconds_until(self, target: datetime) -> float:
        return (target - self.now()).total_seconds()

    def sleep_until(self, target: datetime, spin: float = 0.3):
        """spin 초 전까지는 sleep, 그 뒤로는 바쁘게 돌며 정밀하게 맞춘다."""
        gap = self.seconds_until(target)
        if gap > spin:
            time.sleep(gap - spin)
        while self.seconds_until(target) > 0:
            time.sleep(0.002)
