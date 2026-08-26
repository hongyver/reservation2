"""설정 검증. 오픈 시각에 설정 실수를 발견하면 그 회차를 통째로 날린다."""
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from config import ConfigError, load, parse_targets  # noqa: E402

GOOD = '''
[[targets]]
court = "토당"
date = "2026-09-09"
times = ["06:00", "08:00"]
userid = "a"
passwd = "x"

[[targets]]
court = "화정"
date = "2026-09-09"
times = ["18:00"]
userid = "b"
passwd = "y"
'''


def parse(text):
    with tempfile.NamedTemporaryFile("w", suffix=".toml", delete=False,
                                     encoding="utf-8") as f:
        f.write(text)
        path = f.name
    try:
        return parse_targets(load(path))
    finally:
        Path(path).unlink()


class TestValid(unittest.TestCase):
    def test_parses(self):
        ts = parse(GOOD)
        self.assertEqual([t.court for t in ts], ["토당", "화정"])
        self.assertEqual([t.grp for t in ts], [9, 10])
        self.assertEqual(ts[0].index, 1)

    def test_same_account_allowed(self):
        """같은 계정을 여러 target 이 써도 된다. 서버가 단일 세션을 강제하지 않는다."""
        text = GOOD.replace('userid = "b"', 'userid = "a"').replace('passwd = "y"',
                                                                    'passwd = "x"')
        self.assertEqual(len(parse(text)), 2)

    def test_same_court_different_date_allowed(self):
        text = GOOD.replace('date = "2026-09-09"\ntimes = ["18:00"]',
                            'date = "2026-09-10"\ntimes = ["18:00"]')
        text = text.replace('court = "화정"', 'court = "토당"')
        self.assertEqual(len(parse(text)), 2)

    def test_tag_is_identifiable(self):
        self.assertEqual(parse(GOOD)[0].tag, "1 토당 09-09")


class TestRejected(unittest.TestCase):
    def assertRejects(self, text, *fragments):
        with self.assertRaises(ConfigError) as cm:
            parse(text)
        for frag in fragments:
            self.assertIn(frag, str(cm.exception))

    def test_duplicate_court_and_date(self):
        text = GOOD.replace('court = "화정"', 'court = "토당"')
        self.assertRejects(text, "같은 코트·날짜")

    def test_unknown_court(self):
        self.assertRejects(GOOD.replace('court = "토당"', 'court = "없는코트"'),
                           "알 수 없는 코트")

    def test_bad_date_format(self):
        self.assertRejects(GOOD.replace('date = "2026-09-09"\ntimes = ["06:00", "08:00"]',
                                        'date = "2026/09/09"\ntimes = ["06:00"]', 1),
                           "date 형식")

    def test_bad_time(self):
        self.assertRejects(GOOD.replace('"06:00", "08:00"', '"07:30"'), "times 값")

    def test_missing_account(self):
        # 공용 [account] fallback 이 없으므로 target 마다 계정이 있어야 한다.
        self.assertRejects(GOOD.replace('userid = "a"\n', ''), "userid 가 없습니다")
        self.assertRejects(GOOD.replace('passwd = "y"\n', ''), "passwd 가 없습니다")

    def test_no_targets(self):
        self.assertRejects('[schedule]\nopen_time = "22:00:00"\n', "targets")

    def test_reports_all_problems_at_once(self):
        """한 번 돌려 전부 알려줘야 한다. 하나씩 고치며 재실행하게 만들지 않는다."""
        text = GOOD.replace('court = "화정"', 'court = "없는코트"').replace(
            'userid = "a"\n', '')
        with self.assertRaises(ConfigError) as cm:
            parse(text)
        self.assertIn("알 수 없는 코트", str(cm.exception))
        self.assertIn("userid 가 없습니다", str(cm.exception))


if __name__ == "__main__":
    unittest.main(verbosity=2)
