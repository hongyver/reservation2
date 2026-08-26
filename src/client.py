"""고양특례시테니스협회 사이트 세션 관리.

이 사이트는 중간 인증서를 내려주지 않아 기본 CA 번들로는 검증이 실패한다.
로그인 비밀번호가 오가므로 verify=False로 우회하지 않고, 발급자 인증서를
합친 번들(certs/ca-bundle.pem)을 쓴다.
"""
from pathlib import Path

import requests

BASE = "https://www.gytennis.or.kr"
ROOT = Path(__file__).resolve().parent.parent
CA_BUNDLE = str(ROOT / "certs" / "ca-bundle.pem")

UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

COURTS = {
    1: "대화", 2: "삼송유수지", 3: "성라", 4: "성사전천후", 5: "성사실외",
    6: "중산", 7: "충장", 8: "킨텍스유수지", 9: "토당", 10: "화정",
}
COURT_IDS = {name: num for num, name in COURTS.items()}


class LoginFailed(RuntimeError):
    pass


class GyTennisClient:
    def __init__(self, timeout: float = 10.0):
        self.timeout = timeout
        self.s = requests.Session()
        self.s.verify = CA_BUNDLE
        self.s.headers.update({
            "User-Agent": UA,
            "Accept-Language": "ko-KR,ko;q=0.9",
        })

    # --- 기본 요청 ---------------------------------------------------
    def get(self, path: str, **kw):
        kw.setdefault("timeout", self.timeout)
        return self.s.get(BASE + path if path.startswith("/") else path, **kw)

    def post(self, path: str, data=None, **kw):
        kw.setdefault("timeout", self.timeout)
        return self.s.post(BASE + path, data=data, **kw)

    # --- 인증 ---------------------------------------------------------
    def login(self, userid: str, passwd: str):
        # 세션 쿠키를 먼저 발급받은 뒤 로그인해야 서버가 세션을 이어준다.
        self.get("/Login")
        r = self.post(
            "/Login",
            data={"userid": userid, "passwd": passwd},
            headers={"Referer": BASE + "/Login"},
            allow_redirects=True,
        )
        if not self.is_logged_in(r):
            raise LoginFailed("로그인 실패: 아이디/비밀번호 또는 폼 필드를 확인하세요")
        return r

    def is_logged_in(self, resp=None) -> bool:
        """헤더의 로그아웃 링크(/logOff) 존재 여부로 판단한다."""
        html = resp.text if resp is not None else self.get("/myPage").text
        return "/logOff" in html

    def my_reservations(self):
        """마이페이지 원문. 본인 예약 내역이 여기 있다.

        /listCancel 은 본인 내역이 아니라 우천·강설 취소 게시판이므로 쓰지 않는다.
        """
        return self.get("/myPage")

    def logout(self):
        return self.get("/logOff")

    def keep_alive(self):
        """세션 Max-Age가 7200초라 오픈 대기 중 만료되지 않도록 갱신한다."""
        try:
            self.get("/")
            return True
        except requests.RequestException:
            return False
