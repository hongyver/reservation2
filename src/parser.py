"""/daily/{grp}[/{date}] 응답에서 코트별·시간대별 예약 현황을 뽑는다.

페이지 구조는 코트 하나가 <table class="innerCustom"> 컬럼 하나로 대응하고,
그 안의 <td class="resTag"> 행이 위에서부터 06:00, 08:00 ... 순서로 2시간 슬롯이다.
셀이 비어 있으면(public-empty-slot) 예약 가능, data-kind가 있으면 이미 찬 자리다.
"""
import html as H
import json
import re
from dataclasses import dataclass

# 왼쪽 시간 축. 페이지가 06:00~22:00을 2시간 단위로 8칸 렌더한다.
TIME_SLOTS = ["06:00", "08:00", "10:00", "12:00", "14:00", "16:00", "18:00", "20:00"]

KIND_LABEL = {"R": "일반예약", "B": "단체/레슨"}


@dataclass(frozen=True)
class Slot:
    court: int          # 코트 번호(코트장 내 1,2,3...)
    start: str          # "18:00"
    available: bool
    label: str | None = None   # 예약자 마스킹 이름
    kind: str | None = None    # R | B

    @property
    def end(self) -> str:
        return f"{int(self.start[:2]) + 2:02d}:00"

    def __str__(self):
        state = "가능" if self.available else f"{self.label}({KIND_LABEL.get(self.kind, self.kind)})"
        return f"{self.court}번코트 {self.start}~{self.end} {state}"


def parse_month(html: str) -> list[dict]:
    """#ensdat 의 날짜별 요약. [{date, total_cnt(가능), reserved(마감)}, ...]"""
    m = re.search(r"id=[\"']ensdat[\"'][^>]*value='([^']*)'", html) or \
        re.search(r'id=["\']ensdat["\'][^>]*value="([^"]*)"', html)
    if not m:
        return []
    return json.loads(H.unescape(m.group(1)))


def parse_day(html: str) -> list[Slot]:
    """코트별 × 시간대별 슬롯 목록."""
    slots: list[Slot] = []
    for block in re.findall(r'<table class="innerCustom[^"]*">(.*?)</table>', html, re.S):
        tag = re.search(r'<td class="courtTag">\s*(\d+)', block)
        if not tag:
            continue
        court = int(tag.group(1))
        cells = re.findall(r'<td class="resTag">(.*?)</td>', block, re.S)
        for idx, cell in enumerate(cells[: len(TIME_SLOTS)]):
            kind = re.search(r'data-kind="([^"]*)"', cell)
            label = re.search(r'data-label="([^"]*)"', cell)
            slots.append(Slot(
                court=court,
                start=TIME_SLOTS[idx],
                available=kind is None,
                label=H.unescape(label.group(1)) if label else None,
                kind=kind.group(1) if kind else None,
            ))
    return slots


def available_slots(html: str, times: list[str] | None = None) -> list[Slot]:
    """예약 가능한 슬롯만. times를 주면 그 시작 시각만, 준 순서대로 정렬한다."""
    free = [s for s in parse_day(html) if s.available]
    if times is None:
        return free
    rank = {t: i for i, t in enumerate(times)}
    return sorted((s for s in free if s.start in rank),
                  key=lambda s: (rank[s.start], s.court))


def limits(html: str) -> dict:
    """페이지가 명시한 예약 한도. sot=일일 시간, soc=코트 수."""
    m = re.search(r'<div class="gtitle"([^>]*)>', html)
    if not m:
        return {}
    attrs = dict(re.findall(r'data-(\w+)="([^"]*)"', m.group(1)))
    return {
        "max_hours": int(attrs["sot"]) if "sot" in attrs else None,
        "max_courts": int(attrs["soc"]) if "soc" in attrs else None,
        "group": int(attrs["grp"]) if "grp" in attrs else None,
    }


# --- 예약 폼(/rsvDaily) 전용 ------------------------------------------
# /daily 는 조회용이라 슬롯을 data-kind 로 표시하지만, 로그인 뒤 넘어가는
# /rsvDaily 는 체크박스로 렌더한다. 같은 파서로는 판정이 안 되므로 나눈다.

@dataclass(frozen=True)
class ReserveSlot:
    court: int
    start: str
    token: str          # 서버가 HMAC 서명한 슬롯 값. 그대로 돌려보내야 한다.

    @property
    def end(self) -> str:
        return f"{int(self.start[:2]) + 2:02d}:00"

    def __str__(self):
        return f"{self.court}번코트 {self.start}~{self.end}"


@dataclass
class ReserveForm:
    field: str              # 체크박스 name (data-srv). 매 페이지에서 읽는다.
    action: str             # 제출 경로 (data-ssb)
    honeypot: str | None    # 함정 필드명. 절대 값을 실어 보내지 않는다.
    cvalue: str             # 코트장 그룹
    cdate: str              # 날짜
    slots: list[ReserveSlot]

    def payload(self, chosen: list[ReserveSlot]) -> dict:
        return {
            "cvalue": self.cvalue,
            "cdate": self.cdate,
            "van_code": "",
            f"{self.field}[]": [s.token for s in chosen],
        }


def parse_reserve_form(html: str) -> ReserveForm:
    """예약 폼과 선택 가능한 슬롯을 뽑는다.

    필드명(data-srv)과 제출 경로(data-ssb)는 페이지에서 읽어야 한다.
    화면에 숨겨진 함정 체크박스가 같은 value로 나란히 렌더되므로,
    data-srv 와 이름이 일치하는 쪽만 진짜로 취급한다.
    """
    table = re.search(r'<table class="wholeTable"([^>]*)>', html)
    if not table:
        raise ValueError("예약 폼을 찾지 못했습니다 (로그인/Referer 확인)")
    attrs = dict(re.findall(r'data-(\w+)="([^"]*)"', table.group(1)))
    field, action = attrs["srv"], attrs["ssb"]

    hp = re.search(r'_f_v_\s*=\s*"([^"]*)"', html)
    honey = None
    if hp:
        m = re.search(rf'<input[^>]*class="[^"]*{re.escape(hp.group(1))}[^"]*"[^>]*>', html)
        if m:
            n = re.search(r'name="([^"]*)\[\]"', m.group(0))
            honey = n.group(1) if n else None

    def hidden(name, default=""):
        m = re.search(rf'<input[^>]*type="hidden"[^>]*name="{name}"[^>]*>', html)
        v = re.search(r'value="([^"]*)"', m.group(0)) if m else None
        return v.group(1) if v else default

    slots, seen = [], {}
    for m in re.finditer(r'<input[^>]*type="checkbox"[^>]*>', html):
        tag = m.group(0)
        if f'name="{field}[]"' not in tag:
            continue
        court = int(re.search(r'data-court="(\d+)"', tag).group(1))
        idx = seen.get(court, 0)
        seen[court] = idx + 1
        if "disabled" in tag or idx >= len(TIME_SLOTS):
            continue  # 이미 찼거나 축을 벗어난 칸
        slots.append(ReserveSlot(
            court=court,
            start=TIME_SLOTS[idx],
            token=re.search(r'value="([^"]*)"', tag).group(1),
        ))

    return ReserveForm(field, action, honey, hidden("cvalue"), hidden("cdate"), slots)
