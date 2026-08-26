# gytennis 코트 자동 예약

[고양특례시테니스협회](https://www.gytennis.or.kr) 코트 예약을 22:00 오픈 시각에 맞춰
자동으로 선점하는 도구.

## 전제

- **본인이 사용할 코트만** 예약한다. target 마다 계정을 두는 것은 여러 사람이
  각자 명의로 예약하기 위한 것이다.
  협회 이용수칙상 예약 양도·양수는 금지이며, 적발 시 계정 삭제 및 재가입 금지 대상이다.
- **결제창까지 띄우고 멈춘다.** 카드번호 입력과 인증은 사람이 한다.
  KCP 결제창은 `enc_data` 가 채워져야 제출이 성립하므로, 버튼을 눌러도
  카드 정보 없이는 결제가 진행되지 않는다.
- **이 사이트는 미결제 선점이 없다.** 결제가 끝나야 예약이 성립하므로(내역의 "결제시간"이
  곧 예약 시각), 자리만 잡아두고 나중에 결제하는 것은 불가능하다. 브라우저로 진행하는
  이유가 이것이다 — 파이썬이 직접 POST 하면 결제 화면을 파이썬이 받아버린다.
- 요청 빈도는 초당 3회 이하로 제한한다. 협회 서버는 소규모다.

## 사이트 특성

| 항목 | 내용 |
|---|---|
| 로그인 | `POST /Login` — `userid`, `passwd`. CSRF 토큰·캡차 없음 |
| 세션 | 쿠키 `gytssn`, Max-Age 7200초 |
| 조회 | `GET /daily/{grp}[/{date}]` — **비로그인도 가능**. 22:00~24:00 외에는 차단 |
| 예약 폼 | `GET /rsvDaily/{grp}/{date}` — 로그인 + **Referer 필수** |
| 제출 | `POST /rsvConfirm` (경로는 `data-ssb`에서 읽는다) |
| 로그아웃 | `/logOff` · 내 예약 내역 `/myPage` |
| 익월 예약 | 시민 매월 25일 22:00 / 타지역 매월 27일 07:00 |
| 예약 한도 | **일일 2시간 · 1코트** (`data-sot`, `data-soc`) → 하루 2시간 슬롯 1칸 |

코트 그룹: 1 대화 · 2 삼송유수지 · 3 성라 · 4 성사전천후 · 5 성사실외 ·
6 중산 · 7 충장 · 8 킨텍스유수지 · 9 토당 · 10 화정

한 코트장은 여러 면(예: 토당 6면)으로 이뤄지고, 시간축은 06:00~22:00을
2시간 단위 8칸으로 나눈다.

### Referer 검사

로그인 상태에서 `/daily/{grp}/{date}` 는 `/rsvDaily/...` 로 307을 준다.
서버가 Referer 를 검사하는데 requests 는 리다이렉트를 따라갈 때 Referer 를
붙이지 않아 메인으로 튕긴다. `/rsvDaily` 를 직접 요청하며 Referer 를 넣어야 한다.

### 봇 방지 (중요)

예약 폼은 다음으로 보호된다. **미리 만들어 둔 요청을 쏘는 방식은 통하지 않는다.**
반드시 폼을 GET 해서 값을 읽은 직후 POST 해야 한다.

- 체크박스 `name` 은 `.wholeTable[data-srv]` 에서 발급된다
- 제출 경로는 `.wholeTable[data-ssb]` 에서 발급된다
- 슬롯 `value` 는 서버가 HMAC 서명한 base64 블롭이라 위조할 수 없다
- **함정 필드**: 같은 value 를 가진 체크박스가 두 벌 렌더된다. `window._f_v_` 가
  가리키는 클래스 쪽이 CSS 로 숨겨지는 함정이고(클래스명은 매 요청 랜덤),
  `data-srv` 와 이름이 같은 쪽만 진짜다. 함정을 함께 보내면 봇으로 걸린다.

### TLS 주의

서버가 중간 인증서를 내려주지 않아 기본 CA 번들로는 검증이 실패한다.
로그인 비밀번호가 오가므로 `verify=False`로 우회하지 않고,
발급자(Sectigo) 인증서를 합친 `certs/ca-bundle.pem`을 사용한다.

번들 재생성이 필요하면:

```sh
curl -sS http://crt.sectigo.com/SectigoPublicServerAuthenticationCADVR36.crt -o /tmp/i.crt
openssl x509 -inform DER -in /tmp/i.crt -out certs/sectigo-intermediate.pem
python3 -c "import certifi,shutil;shutil.copy(certifi.where(),'certs/ca-bundle.pem')"
cat certs/sectigo-intermediate.pem >> certs/ca-bundle.pem
```

## 설치

```sh
pip install -r requirements.txt
python3 -m playwright install chromium    # 브라우저 본체(~95MB)
cp config.example.toml config.toml        # 계정과 목표 코트를 채운다
chmod 600 config.toml                     # 계정 정보가 들어간다
```

`config.toml`은 계정 정보를 담으므로 `.gitignore`에 등록되어 있다.

## 사용

```sh
python3 -u main.py --now --headless   # 드라이런: 빈자리 탐색·선택까지, 제출 안 함
python3 -u main.py --live             # 실전: 22:00 대기 후 결제 화면까지
```

기본은 드라이런이다. `--live` 를 줘야 실제로 제출한다.
`-u` 를 붙여야 병렬 로그가 실시간으로 보인다.

target 을 여러 개 두면 **동시에** 진행한다. 자리를 잡은 창은 KCP 결제창이 열린 채로
남고, 잡지 못한 창은 닫힌다. 열린 창을 모두 닫으면 프로그램이 끝난다.

```
슬롯 선택 → 제출 → 결제 확인 화면 → [결제하기] 클릭 → KCP 결제창
                                                          ↑ 여기서 사람이 이어받는다
```

### 설정

target 마다 계정·코트·날짜·시간대를 따로 둔다. 공용 계정 항목은 없다.

```toml
[schedule]
open_time = "22:00:00"
lead_seconds = 2.0
rate_per_sec = 3.0          # target 전체의 합계
max_attempt_seconds = 90.0

[[targets]]
court = "토당"
date = "2026-10-07"
times = ["06:00", "08:00"]  # 앞쪽이 우선
userid = "..."
passwd = "..."

[[targets]]                  # 같은 계정을 써도 된다
court = "화정"
date = "2026-10-07"
times = ["18:00"]
userid = "..."
passwd = "..."
```

실행 전에 검사해서 문제가 있으면 브라우저를 띄우기 전에 멈춘다.

| 검사 | 처리 |
|---|---|
| 같은 (court, date) 를 두 target 이 노림 | 중단 |
| `userid` / `passwd` 누락 | 중단 |
| 알 수 없는 코트, 잘못된 날짜·시간 형식 | 중단 |
| `date` 가 현재 예약 가능 범위 밖 | `--now` 면 중단, 대기 모드면 경고 |
| 같은 계정을 여러 target 이 사용 | 허용 (동시 진행) |

문제는 한 번에 모아서 보고한다.

## 구성

```
src/config.py     설정 로딩과 사전 검증
src/timesync.py   서버 Date 헤더로 시각 동기화 (초 경계 포착)
src/ratelimit.py  전 target 이 공유하는 요청 속도 제한
src/client.py     requests 세션 (조회·진단용), CA 번들 처리
src/parser.py     /daily 조회 파싱 (모니터링·날짜 확인용)
src/browser.py    target 하나의 브라우저 컨텍스트 — 로그인·탐색·선택·제출
src/notify.py     macOS 알림
main.py           asyncio 오케스트레이션. target 을 병렬로 돌린다
tests/            python3 -m unittest discover -s tests
```

target 은 `Browser` 하나를 공유하고 `BrowserContext` 를 각자 갖는다.
컨텍스트가 쿠키를 격리하므로 계정이 섞이지 않는다.

## 검증 상태

- 설정 검증·속도 제한·파서: 단위 테스트 25개 통과
- 시각 동기화: 6회 측정 편차 67ms (NTP 기준 로컬 오차 +0.065s 와 일치)
- 컨텍스트 격리: 같은 계정으로도 컨텍스트별 `gytssn` 이 다름을 확인
- 병렬 드라이런: target 3개가 각자 로그인 → 탐색 → 슬롯 선택까지 성공
- **병렬 `--live` 검증 완료** (2026-08-26): target 3개가 동시에 제출 → 결제 화면
  3개 도달. 요청은 총 3건, 같은 계정 3세션이 서로를 무효화하지 않았다.
- **결제창 표시 검증 완료** (2026-08-26): [결제하기] 클릭 → KCP 결제창(레이어) 확인.
  결제는 진행하지 않았고, 결제 없이 창을 닫으면 예약이 성립하지 않는 것도 확인했다.

### 결제 흐름 (KCP)

제출이 끝나면 결제 확인 화면이 뜨고, 거기 [결제하기] 를 누르면 KCP 결제창이 열린다.

| 요소 | 내용 |
|---|---|
| 버튼 | `onclick="jsf__pay(document.order_info)"` — KCP 결제창을 여는 표준 함수 |
| 폼 | `<form name="order_info" action="/rsvPy">` (`good_mny`, `pay_method=100000000000`) |
| `enc_data` / `res_cd` | 빈 값. KCP 가 결제를 마쳐야 채워진다 |
| `pConfirm.js` | `/rsvVf` 로 사전 검증 |
| `pValidate.js` | KCP 콜백의 `res_cd` 를 받아 `order_info.submit()` |

카드 정보 없이는 `enc_data` 가 비어 `/rsvPy` 제출이 성립하지 않는다.
**버튼을 눌러도 자동 결제가 되는 구조가 아니다.**

KCP 는 팝업이 아니라 **같은 창의 레이어(iframe)** 로 뜬다(실측). `pay()` 는 팝업과
레이어를 모두 확인한다.

### 브라우저 관련 함정

- 서버가 헤드리스 기본 UA(`HeadlessChrome`)를 **403** 으로 막는다. 평범한 Chrome UA 로 맞춘다.
- `/rsvDaily` 는 Referer 를 검사한다. 주소로 바로 들어가면 메인으로 튕기므로
  `page.goto(..., referer=...)` 로 조회 페이지에서 넘어온 것처럼 보내야 한다.
- **결제 화면 도달을 URL 로 판정하면 안 된다.** 폼 action 은 `/rsvConfirm` 이지만
  처리 후 최종 URL 은 `/daily` 로 보인다. `"결제하기"` 같은 본문 문구로 판정한다.
  이걸 URL 로 판정했다가 성공을 실패로 오인해 같은 슬롯에 수십 번 재제출한 적이 있다.
- 제출은 **슬롯당 1회**만 한다. 거부되면 응답을 `captures/` 에 남기고 멈춘다.
  사유를 모르는 채 반복하면 협회 서버만 때리게 된다.
- 창이 닫히면 즉시 종료한다. 되살릴 수 없다. `TargetClosedError` 는 공개 API 에
  없으므로 `async_api.Error` 를 잡고 `page.is_closed()` 로 가린다.
- **오래 폴링하면 서버가 예약 폼 대신 메인으로 되돌린다.** 90초에 273건을 쐈을 때
  간헐적으로 폼이 열리지 않았다. 빈손이 이어지면 간격을 벌리는 백오프를 넣어
  107건으로 줄이자 한 번도 실패하지 않았다.
- **시각 동기화에서 서버 초가 2 이상 건너뛴 프로브를 경계로 쓰면 안 된다.**
  건너뛴 만큼이 그대로 오차가 되어 실제로 +2초가 나왔다. `sec == prev_sec + 1`
  인 경우만 인정한다.

## 예약 한도

10개 코트장 전부 **일일 2시간 · 1면**(`data-sot=2`, `data-soc=1`)이다.
따라서 한 번 실행에 잡히는 것은 **2시간 슬롯 한 칸**뿐이다.

- 같은 코트 연속 2칸(4시간) → 체크박스 핸들러가 선택을 되돌린다
- 같은 날 다른 면 → 1면 한도에 걸린다
- **다른 날짜에 각각 2시간** → 가능하다. 여러 날짜를 원하면 실행을 반복한다

날짜별로 노리려면 `[[targets]]` 를 여러 개 두면 된다. 위에서부터 시도하고
첫 성공에서 결제 대기로 들어가 멈춘다.
