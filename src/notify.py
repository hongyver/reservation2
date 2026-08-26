"""예약 결과 알림.

오픈런은 22:00에 돌아가므로 터미널을 보고 있지 않을 수 있다. 성공하면
결제 시한이 걸릴 수 있어 즉시 알아채는 쪽이 중요하다.
"""
import subprocess
import webbrowser


def desktop(title: str, message: str, sound: str = "Glass"):
    """macOS 알림 센터로 띄운다. 실패해도 예약 흐름을 막지 않는다."""
    script = (
        f'display notification {_q(message)} with title {_q(title)} '
        f'sound name "{sound}"'
    )
    try:
        subprocess.run(["osascript", "-e", script], check=False, timeout=5)
    except Exception:
        pass


def open_browser(url: str):
    try:
        webbrowser.open(url)
    except Exception:
        pass


def _q(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def success(court: str, slot: str, url: str | None = None):
    desktop("예약 선점 성공", f"{court} {slot}", sound="Glass")
    if url:
        open_browser(url)


def failure(reason: str):
    desktop("예약 실패", reason, sound="Basso")
