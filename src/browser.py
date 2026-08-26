"""브라우저로 예약을 진행한다. target 하나가 세션 하나를 갖는다.

이 사이트는 결제가 끝나야 예약이 성립한다(미결제 선점이 없다). 파이썬이
/rsvConfirm 에 직접 POST 하면 결제 화면을 파이썬이 받아버려 사람이 결제할 수 없다.
브라우저로 진행하면 결제 화면이 그대로 떠서 사람이 이어받을 수 있다.

target 을 병렬로 돌리므로 Browser 하나를 공유하고 BrowserContext 를 나눈다.
컨텍스트가 쿠키를 격리하므로 계정이 서로 섞이지 않는다. 같은 계정을 여러 target 이
써도 무방하다 — 이 서버는 계정당 단일 세션을 강제하지 않는 것을 확인했다.
"""
from dataclasses import dataclass
from pathlib import Path

BASE = "https://www.gytennis.or.kr"

TIME_SLOTS = ["06:00", "08:00", "10:00", "12:00", "14:00", "16:00", "18:00", "20:00"]

# 서버가 헤드리스 기본 UA(HeadlessChrome)를 403 으로 막는다. 평범한 Chrome 으로 맞춘다.
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

MEDIA = "**/*.{png,jpg,jpeg,gif,webp,woff,woff2,ttf}"

# 슬롯 목록을 한 번에 읽는다. 필드명(data-srv)은 페이지마다 발급되므로 DOM 에서 읽는다.
_SCAN = """
() => {
  const t = document.querySelector('.wholeTable');
  if (!t) return null;
  const srv = t.dataset.srv;
  const boxes = Array.from(document.getElementsByName(srv + '[]'));
  const seen = {};
  return boxes.map((b, i) => {
    const court = parseInt(b.getAttribute('data-court'), 10);
    const idx = (seen[court] = (seen[court] === undefined ? 0 : seen[court] + 1));
    return { i, court, idx, disabled: b.disabled };
  });
}
"""

_SELECT = """
(i) => {
  const t = document.querySelector('.wholeTable');
  const boxes = document.getElementsByName(t.dataset.srv + '[]');
  const b = boxes[i];
  if (!b) return { error: 'checkbox not found at index ' + i };
  if (!b.checked) b.click();
  const on = Array.from(boxes).filter(x => x.checked);
  return {
    checked: b.checked,
    disabled: b.disabled,
    selected: on.length,
    field: t.dataset.srv,
    action: '/' + t.dataset.ssb,
    hasForm: !!document.frm,
    maxHours: document.querySelector('.gtitle')?.dataset.sot,
    maxCourts: document.querySelector('.gtitle')?.dataset.soc,
  };
}
"""


@dataclass(frozen=True)
class Slot:
    index: int      # 체크박스 순번
    court: int
    start: str

    @property
    def end(self):
        return f"{int(self.start[:2]) + 2:02d}:00"

    def __str__(self):
        return f"{self.court}번코트 {self.start}~{self.end}"


class TargetSession:
    """target 하나가 쓰는 브라우저 컨텍스트."""

    def __init__(self, browser, tag: str, block_media: bool = True):
        self.browser = browser
        self.tag = tag
        self.block_media = block_media
        self.ctx = None
        self.page = None

    async def start(self):
        self.ctx = await self.browser.new_context(
            viewport={"width": 1280, "height": 900},
            user_agent=UA,
            locale="ko-KR",
        )
        if self.block_media:
            # 오픈 직후 응답을 조금이라도 빨리 받으려고 이미지·폰트를 버린다.
            # 결제 화면 직전에 해제한다(사람이 봐야 한다).
            await self.ctx.route(MEDIA, lambda r: r.abort())
        self.page = await self.ctx.new_page()
        self.page.set_default_timeout(15000)
        return self

    async def close(self):
        if self.ctx:
            await self.ctx.close()

    # --- 흐름 --------------------------------------------------------
    async def login(self, userid: str, passwd: str):
        await self.page.goto(f"{BASE}/Login", wait_until="domcontentloaded")
        await self.page.fill('input[name="userid"]', userid)
        await self.page.fill('input[name="passwd"]', passwd)
        await self.page.click(
            'form[action="/Login"] button, form[action="/Login"] input[type="submit"]'
        )
        await self.page.wait_for_load_state("domcontentloaded")
        if "/logOff" not in await self.page.content():
            raise RuntimeError(f"로그인 실패: {userid}")

    async def open_day(self, grp: int, date: str):
        """예약 페이지로 이동한다.

        서버가 /rsvDaily 접근에 Referer 를 요구한다. 사람이 쓸 때는 달력에서 날짜를
        클릭하니 자연히 붙지만, 주소로 바로 들어가면 없어서 메인으로 튕긴다.
        """
        await self.page.goto(
            f"{BASE}/rsvDaily/{grp}/{date}",
            referer=f"{BASE}/daily/{grp}/{date}",
            wait_until="domcontentloaded",
        )

    async def scan(self) -> list[Slot] | None:
        """예약 가능한 슬롯. 폼이 없으면(날짜 범위 밖/미로그인) None."""
        rows = await self.page.evaluate(_SCAN)
        if rows is None:
            return None
        return [
            Slot(r["i"], r["court"], TIME_SLOTS[r["idx"]])
            for r in rows
            if not r["disabled"] and r["idx"] < len(TIME_SLOTS)
        ]

    def pick(self, slots: list[Slot], times: list[str],
             courts: list[int] | None = None) -> Slot | None:
        rank = {t: i for i, t in enumerate(times)}
        c = [s for s in slots if s.start in rank]
        if courts:
            c = [s for s in c if s.court in courts]
        return min(c, key=lambda s: (rank[s.start], s.court)) if c else None

    async def select(self, slot: Slot) -> dict:
        """슬롯을 체크하고 폼 상태를 돌려준다. 제출은 하지 않는다.

        체크박스에는 onClick 으로 한도 검사(utils.checkboxSelect)가 걸려 있어
        조건을 넘으면 선택이 되돌려진다. 제출 전에 실제로 체크됐는지 확인해야 한다.
        """
        return await self.page.evaluate(_SELECT, slot.index)

    async def confirm(self) -> bool:
        """폼을 제출한다. select() 로 상태를 확인한 뒤에만 호출한다."""
        if self.block_media:
            await self.ctx.unroute(MEDIA)
        async with self.page.expect_navigation(wait_until="domcontentloaded"):
            await self.page.evaluate("() => utils.confirm()")
        # 최종 URL 은 /daily 로 보일 수 있다. 결제 화면인지는 내용으로 판정한다.
        body = await self.page.content()
        return any(k in body for k in ("결제하기", "결제하실", "결제 하기"))

    async def pay(self) -> tuple[object | None, str]:
        """결제 화면의 [결제하기] 를 눌러 KCP 결제창까지 띄운다.

        버튼은 jsf__pay(document.order_info) 를 부르고, 이건 KCP 결제창을 여는
        함수다. 카드번호·인증은 그 창에서 사람이 입력해야 하므로 여기까지 눌러도
        결제가 저절로 되지는 않는다.

        KCP 는 팝업으로 뜨기도 하고 같은 창의 레이어(iframe)로 뜨기도 해서 둘 다 본다.
        """
        from playwright.async_api import TimeoutError as PWTimeout

        btn = self.page.locator('a[onclick*="jsf__pay"]')
        if await btn.count() == 0:
            return None, "결제하기 버튼을 찾지 못함"

        try:
            async with self.page.expect_popup(timeout=8000) as info:
                await btn.first.click()
            popup = await info.value
            try:
                await popup.wait_for_load_state("domcontentloaded")
            except Exception:
                pass
            return popup, "결제창(팝업)이 열렸습니다"
        except PWTimeout:
            # 팝업이 아니면 페이지 안에 KCP 프레임이 생긴다.
            await self.page.wait_for_timeout(1500)
            if any("kcp" in (f.url or "") for f in self.page.frames):
                return None, "결제창(레이어)이 열렸습니다"
            return None, "결제창이 뜨지 않았습니다 (버튼은 눌렀음)"

    async def focus(self):
        """결제할 창을 앞으로 가져온다."""
        try:
            await self.page.bring_to_front()
        except Exception:
            pass

    async def dump(self, path):
        Path(path).write_text(await self.page.content(), encoding="utf-8")

    def is_closed(self) -> bool:
        try:
            return self.page.is_closed()
        except Exception:
            return True
