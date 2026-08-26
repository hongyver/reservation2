"""설정 로딩과 사전 검증.

오픈 시각에 설정 실수를 발견하면 그 회차를 통째로 날린다. 브라우저를 띄우기 전에
잡을 수 있는 것은 전부 여기서 잡는다.
"""
import re
import tomllib
from dataclasses import dataclass, field

from client import COURT_IDS

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
TIME_RE = re.compile(r"^([01]\d|2[0-3]):00$")


class ConfigError(Exception):
    """설정이 잘못됐다. 실행을 시작하지 않는다."""


@dataclass
class Target:
    index: int              # 1부터. 로그 태그에 쓴다
    court: str
    grp: int
    date: str
    times: list[str]
    userid: str
    passwd: str = field(repr=False)
    courts: list[int] | None = None    # 특정 면만 노릴 때

    @property
    def tag(self) -> str:
        return f"{self.index} {self.court} {self.date[5:]}"


def load(path) -> dict:
    with open(path, "rb") as f:
        return tomllib.load(f)


def parse_targets(cfg: dict) -> list[Target]:
    """설정을 Target 목록으로. 문제가 있으면 전부 모아서 한 번에 알린다."""
    raw = cfg.get("targets") or []
    if not raw:
        raise ConfigError("[[targets]] 가 하나도 없습니다.")

    problems: list[str] = []
    targets: list[Target] = []
    seen: dict[tuple[str, str], int] = {}

    for i, t in enumerate(raw, start=1):
        where = f"target #{i}"
        court = t.get("court")
        date = t.get("date")
        times = t.get("times") or []
        userid = t.get("userid")
        passwd = t.get("passwd")

        grp = COURT_IDS.get(court)
        if grp is None:
            problems.append(
                f"{where}: 알 수 없는 코트 '{court}' "
                f"(가능: {', '.join(COURT_IDS)})"
            )
        if not date or not DATE_RE.match(str(date)):
            problems.append(f"{where}: date 형식이 잘못됐습니다 '{date}' (YYYY-MM-DD)")
        if not times:
            problems.append(f"{where}: times 가 비어 있습니다")
        else:
            bad = [x for x in times if not TIME_RE.match(str(x))]
            if bad:
                problems.append(
                    f"{where}: times 값이 잘못됐습니다 {bad} "
                    f"(2시간 단위 정각, 예: \"06:00\")"
                )
        # 계정은 target 마다 필수다. 공용 기본 계정을 두지 않는다.
        if not userid:
            problems.append(f"{where}: userid 가 없습니다")
        if not passwd:
            problems.append(f"{where}: passwd 가 없습니다")

        # 같은 코트장·같은 날짜를 두 target 이 노리면 서로 무의미하다.
        if court and date:
            key = (court, str(date))
            if key in seen:
                problems.append(
                    f"{where}: target #{seen[key]} 과 같은 코트·날짜입니다 "
                    f"({court} {date})"
                )
            else:
                seen[key] = i

        if grp is not None and date and times and userid and passwd:
            targets.append(Target(
                index=i, court=court, grp=grp, date=str(date),
                times=[str(x) for x in times], userid=userid, passwd=passwd,
                courts=t.get("courts"),
            ))

    if problems:
        raise ConfigError("\n".join("  - " + p for p in problems))
    return targets


def check_dates(targets: list[Target], available: dict[int, set[str]]) -> list[str]:
    """예약 가능 날짜 목록과 대조한다. 경고 문구 목록을 돌려준다.

    아직 열리지 않은 익월 날짜는 오픈 시각에 나타나므로, 대기 모드에서는
    이 결과를 경고로만 쓰고 실행을 막지 않는다.
    """
    warns = []
    for t in targets:
        dates = available.get(t.grp)
        if dates and t.date not in dates:
            warns.append(
                f"target #{t.index} ({t.court} {t.date}): "
                f"현재 예약 가능한 날짜가 아닙니다"
            )
    return warns
