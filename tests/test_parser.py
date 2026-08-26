"""저장해 둔 실제 응답으로 파서를 검증한다.

픽스처는 2026-08-25 22시 오픈 직후 토당코트(grp=9) 2026-09-12 페이지다.
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from parser import (  # noqa: E402
    TIME_SLOTS, available_slots, limits, parse_day, parse_month,
    parse_reserve_form,
)

FIX = Path(__file__).parent / "fixtures"
DAILY = (FIX / "daily_view.html").read_text(encoding="utf-8")
FORM = (FIX / "reserve_form.html").read_text(encoding="utf-8")


class TestDailyView(unittest.TestCase):
    def test_grid_shape(self):
        slots = parse_day(DAILY)
        self.assertEqual(len(slots), 48)                      # 6코트 x 8슬롯
        self.assertEqual(len({s.court for s in slots}), 6)
        self.assertEqual(sorted({s.start for s in slots}), sorted(TIME_SLOTS))

    def test_availability_split(self):
        slots = parse_day(DAILY)
        self.assertEqual(sum(s.available for s in slots), 12)
        taken = [s for s in slots if not s.available]
        self.assertEqual(len(taken), 36)
        # 찬 자리는 예약자 이름과 종류를 갖는다.
        self.assertTrue(all(s.label and s.kind in {"R", "B"} for s in taken))

    def test_slot_end_time(self):
        s = next(x for x in parse_day(DAILY) if x.start == "18:00")
        self.assertEqual(s.end, "20:00")

    def test_time_preference_order(self):
        got = available_slots(DAILY, ["18:00", "12:00"])
        self.assertTrue(got)
        starts = [s.start for s in got]
        self.assertEqual(starts, sorted(starts, key=lambda t: t != "18:00"))
        self.assertFalse(any(s.start not in {"18:00", "12:00"} for s in got))

    def test_limits(self):
        self.assertEqual(limits(DAILY), {"max_hours": 2, "max_courts": 1, "group": 9})

    def test_month_summary(self):
        month = parse_month(DAILY)
        self.assertEqual(len(month), 37)
        row = next(d for d in month if d["date"] == "2026-09-12")
        self.assertEqual(int(row["total_cnt"]) + int(row["reserved"]), 48)


class TestReserveForm(unittest.TestCase):
    def setUp(self):
        self.form = parse_reserve_form(FORM)

    def test_dynamic_field_and_action(self):
        self.assertEqual(self.form.field, "qdeyfy")
        self.assertEqual(self.form.action, "rsvConfirm")
        self.assertEqual(self.form.cvalue, "9")
        self.assertEqual(self.form.cdate, "2026-09-12")

    def test_honeypot_detected(self):
        self.assertEqual(self.form.honeypot, "btylck")

    def test_only_enabled_slots(self):
        self.assertEqual(len(self.form.slots), 7)
        self.assertEqual(str(self.form.slots[0]), "1번코트 18:00~20:00")

    def test_payload_excludes_honeypot(self):
        p = self.form.payload(self.form.slots[:1])
        self.assertIn("qdeyfy[]", p)
        self.assertNotIn("btylck[]", p)          # 함정을 보내면 봇으로 걸린다
        self.assertEqual(p["cdate"], "2026-09-12")
        self.assertEqual(len(p["qdeyfy[]"]), 1)

    def test_tokens_are_signed_blobs(self):
        import base64, json
        for s in self.form.slots:
            blob = json.loads(base64.b64decode(s.token))
            self.assertIn("data", blob)
            self.assertIn("hmac", blob)


if __name__ == "__main__":
    unittest.main(verbosity=2)
