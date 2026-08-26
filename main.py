"""오픈 시각에 맞춰 여러 코트를 동시에 잡고, 각각 결제 화면까지 띄운다.

target 마다 계정·코트·날짜·시간대를 따로 두고 병렬로 진행한다. 이 사이트는
결제가 끝나야 예약이 성립하므로, 자동화는 결제 화면 도달까지만 하고 카드 입력은
사람이 이어받는다. 그래서 성공한 창은 열어 둔 채 사람을 기다린다.

기본은 드라이런이다. 실제 제출은 --live 를 명시해야 한다.
"""
import argparse
import asyncio
import sys
import time
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

import requests
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import async_playwright

ROOT = Path(__file__).parent
sys.path.insert(0, str(ROOT / "src"))

import notify  # noqa: E402
from browser import BASE, TargetSession  # noqa: E402
from client import GyTennisClient  # noqa: E402
from config import ConfigError, Target, check_dates, load, parse_targets  # noqa: E402
from parser import parse_month  # noqa: E402
from ratelimit import RateLimiter  # noqa: E402
from timesync import ServerClock  # noqa: E402

CA_BUNDLE = str(ROOT / "certs" / "ca-bundle.pem")


@dataclass
class Result:
    target: Target
    session: TargetSession | None
    status: str          # reached | rejected | notfound | dryrun | error
    detail: str = ""
    slot: object = None


def log(tag: str, msg: str):
    print(f"  [{tag}] {msg}", flush=True)


class Throttled:
    """같은 사연이 계속되면 로그를 줄인다. 90초 폴링이면 수백 줄이 된다."""

    def __init__(self, tag):
        self.tag = tag
        self.last = None
        self.streak = 0

    def __call__(self, msg: str, key: str | None = None):
        k = key or msg
        if k == self.last:
            self.streak += 1
            # 1, 2, 4, 8 ... 번째만 남긴다
            if self.streak & (self.streak - 1):
                return
            log(self.tag, f"{msg} (x{self.streak + 1})")
            return
        self.last, self.streak = k, 0
        log(self.tag, msg)


# --- 준비 -------------------------------------------------------------
def server_clock() -> ServerClock:
    s = requests.Session()
    s.verify = CA_BUNDLE
    return ServerClock(s, BASE + "/", samples=6)


def fetch_available_dates(grps) -> dict[int, set[str]]:
    """코트장별 예약 가능 날짜. #ensdat 한 번 읽으면 전부 나온다."""
    c = GyTennisClient()
    out = {}
    for grp in sorted(set(grps)):
        try:
            out[grp] = {d["date"] for d in parse_month(c.get(f"/daily/{grp}").text)}
        except Exception:
            pass
        time.sleep(0.3)
    return out


async def sleep_until(clock: ServerClock, target, spin: float):
    """서버 시각 기준으로 기다린다. 다른 target 이 멈추지 않게 async 로 잔다."""
    gap = clock.seconds_until(target)
    if gap > spin:
        await asyncio.sleep(gap - spin)
    while clock.seconds_until(target) > 0:
        await asyncio.sleep(0.002)


# --- target 하나 -------------------------------------------------------
async def run_target(browser, t: Target, clock, limiter, opts) -> Result:
    sess = TargetSession(browser, t.tag, block_media=True)
    try:
        await sess.start()
        await sess.login(t.userid, t.passwd)
        log(t.tag, f"로그인 완료 ({t.userid})")
    except Exception as e:
        return Result(t, sess, "error", f"로그인 실패: {type(e).__name__}: {e}")

    if opts.open_at is not None:
        # 대기가 길면 세션이 끊기지 않게 가끔 찔러 준다.
        while clock.seconds_until(opts.open_at) > 120:
            await asyncio.sleep(60)
            try:
                await limiter.acquire()
                await sess.page.goto(BASE + "/", wait_until="commit")
            except Exception:
                pass
        await sleep_until(clock, opts.open_at, opts.lead)

    deadline = time.monotonic() + opts.max_seconds
    say = Throttled(t.tag)
    misses = 0

    while time.monotonic() < deadline:
        # 빈손이 이어지면 간격을 벌린다. 오픈 직후는 빠르게, 그 뒤로는 느긋하게.
        if misses > 5:
            await asyncio.sleep(min(0.5 * (misses - 5), 3.0))

        try:
            await limiter.acquire()
            await sess.open_day(t.grp, t.date)
            slots = await sess.scan()
        except PlaywrightError as e:
            if sess.is_closed():
                return Result(t, sess, "error", "창이 닫혔습니다")
            say(f"{type(e).__name__}: {str(e)[:70]}", key="err")
            misses += 1
            continue
        except Exception as e:
            say(f"{type(e).__name__}: {str(e)[:70]}", key="err")
            misses += 1
            continue

        if slots is None:
            where = sess.page.url.replace(BASE, "") or "?"
            say(f"예약 폼 없음 — 현재 위치 {where}", key="noform")
            misses += 1
            continue

        pick = sess.pick(slots, t.times, t.courts)
        if pick is None:
            say(f"선호 시간대 빈자리 없음 (전체 가용 {len(slots)}칸)", key="nofree")
            misses += 1
            continue

        misses = 0
        state = await sess.select(pick)
        if not state.get("checked"):
            say(f"체크 실패: {state}", key="nocheck")
            misses += 1
            continue

        if not opts.live:
            log(t.tag, f"[드라이런] {pick} 선택 확인 "
                       f"(selected={state['selected']}, action={state['action']}) — 제출 안 함")
            return Result(t, sess, "dryrun", str(pick), pick)

        log(t.tag, f"{pick} 제출 (action={state['action']})")
        try:
            reached = await sess.confirm()
        except PlaywrightError as e:
            if sess.is_closed():
                return Result(t, sess, "error", "창이 닫혔습니다")
            return Result(t, sess, "error", f"제출 중 오류: {str(e)[:80]}")

        if reached:
            log(t.tag, f"결제 화면 도달 — {pick}")
            # 여기서 [결제하기] 까지 눌러 KCP 결제창을 띄운다.
            # 카드 입력·인증은 그 창에서 사람이 한다.
            _, how = await sess.pay()
            log(t.tag, how)
            return Result(t, sess, "reached", f"{pick} — {how}", pick)

        # 사유를 모르는 채 반복하면 서버만 때리게 되므로 응답을 남기고 멈춘다.
        out = ROOT / "captures" / f"rejected_{t.index}_{t.court}_{t.date}.html"
        out.parent.mkdir(exist_ok=True)
        await sess.dump(out)
        log(t.tag, f"제출 거부됨 — 응답을 {out.name} 에 저장, 재시도하지 않음")
        return Result(t, sess, "rejected", str(out))

    return Result(t, sess, "notfound", "시간 내 빈자리를 잡지 못함")


# --- 전체 -------------------------------------------------------------
async def orchestrate(targets, clock, opts) -> list[Result]:
    limiter = RateLimiter(opts.rate)
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=opts.headless)
        try:
            results = await asyncio.gather(
                *(run_target(browser, t, clock, limiter, opts) for t in targets),
                return_exceptions=True,
            )
            out = []
            for t, r in zip(targets, results):
                if isinstance(r, BaseException):
                    out.append(Result(t, None, "error", f"{type(r).__name__}: {r}"))
                else:
                    out.append(r)

            print(f"\n요청 {limiter.count}건 발생 (설정 상한 {opts.rate}/초)", flush=True)
            summarize(out)
            await wait_for_payment(out)
            return out
        finally:
            await browser.close()


def summarize(results: list[Result]):
    mark = {"reached": "결제대기", "dryrun": "드라이런", "rejected": "거부됨",
            "notfound": "빈자리없음", "error": "오류"}
    print("\n=== 결과 ===", flush=True)
    for r in results:
        print(f"  [{r.target.tag}] {mark.get(r.status, r.status):8s} {r.detail}", flush=True)


async def wait_for_payment(results: list[Result]):
    """결제 화면에 도달한 창을 사람이 처리할 때까지 열어 둔다."""
    live = [r for r in results if r.status == "reached" and r.session]
    if not live:
        # 잡은 게 없으면 남은 창을 정리한다.
        for r in results:
            if r.session:
                try:
                    await r.session.close()
                except Exception:
                    pass
        return

    for r in results:
        if r.status != "reached" and r.session:
            try:
                await r.session.close()      # 실패한 창은 치워 혼동을 줄인다
            except Exception:
                pass

    print(f"\n결제할 창 {len(live)}개가 열려 있습니다. 각 창에서 결제를 진행하세요.",
          flush=True)
    for r in live:
        print(f"  · {r.target.court} {r.target.date} {r.slot} ({r.target.userid})",
              flush=True)
        await r.session.focus()
    notify.desktop("코트 확보", f"{len(live)}건 결제 대기 중")

    print("\n창을 모두 닫으면 종료합니다...", flush=True)
    while any(not r.session.is_closed() for r in live):
        await asyncio.sleep(1)


# --- 진입점 -----------------------------------------------------------
class Opts:
    pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", action="store_true",
                    help="실제로 제출해 결제 화면까지 진행한다 (기본은 드라이런)")
    ap.add_argument("--now", action="store_true",
                    help="오픈 시각을 기다리지 않고 즉시 실행")
    ap.add_argument("--headless", action="store_true",
                    help="창을 띄우지 않는다. 드라이런 확인용")
    a = ap.parse_args()
    if a.live and a.headless:
        ap.error("--live 는 사람이 결제해야 하므로 --headless 와 함께 쓸 수 없습니다")

    cfg = load(ROOT / "config.toml")
    try:
        targets = parse_targets(cfg)
    except ConfigError as e:
        print("설정에 문제가 있습니다:\n" + str(e), file=sys.stderr)
        return 2

    print(f"target {len(targets)}개")
    for t in targets:
        print(f"  #{t.index} {t.court} {t.date} {t.times} ({t.userid})")

    warns = check_dates(targets, fetch_available_dates(t.grp for t in targets))
    if warns:
        print()
        for w in warns:
            print(f"  경고: {w}")
        if a.now:
            print("\n--now 는 지금 열려 있는 날짜만 잡을 수 있습니다. 중단합니다.",
                  file=sys.stderr)
            return 2
        print("  (오픈 시각에 열리는 날짜라면 정상입니다. 계속합니다.)")

    sch = cfg.get("schedule", {})
    opts = Opts()
    opts.live = a.live
    opts.headless = a.headless
    opts.rate = float(sch.get("rate_per_sec", 3.0))
    opts.lead = float(sch.get("lead_seconds", 2.0))
    opts.max_seconds = float(sch.get("max_attempt_seconds", 90.0))

    clock = server_clock()
    print(f"\n서버 시각 {clock.now():%H:%M:%S} (offset {clock.offset:+.3f}s, "
          f"rtt {clock.rtt*1000:.0f}ms, 경계포착={clock.precise})")

    opts.open_at = None
    if not a.now:
        h, m, s = (int(x) for x in str(sch.get("open_time", "22:00:00")).split(":"))
        at = clock.now().replace(hour=h, minute=m, second=s, microsecond=0)
        if clock.seconds_until(at) < -60:
            at += timedelta(days=1)
        opts.open_at = at
        print(f"오픈 {at:%m-%d %H:%M:%S} 까지 {clock.seconds_until(at):.0f}초 대기")

    if a.live:
        print("*** LIVE: 자리를 잡으면 결제 화면까지 진행합니다 ***")

    results = asyncio.run(orchestrate(targets, clock, opts))
    return 0 if any(r.status in ("reached", "dryrun") for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
