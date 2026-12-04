import sys
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from payroll_precheck import clock_hours, run_checks  # noqa: E402

LAST_RUN = date(2026, 10, 23)


def emp(emp_id="E1", status="Active", rate="20.00", bank="", w4=""):
    return {"employee_id": emp_id, "name": f"Person {emp_id}", "status": status,
            "hourly_rate": rate, "bank_changed": bank, "w4_changed": w4}


def card(emp_id="E1", day="2026-11-03", cin="07:00", cout="15:00", code="REG", hours="8"):
    return {"employee_id": emp_id, "work_date": day, "clock_in": cin, "clock_out": cout,
            "pay_code": code, "reported_hours": hours}


def checks(timecards, employees=None, previous=None):
    data = {"timecards": timecards, "employees": employees or [emp()], "previous_run": previous or []}
    findings, _ = run_checks(data, LAST_RUN)
    return {f.check for f in findings}


class ClockHoursTests(unittest.TestCase):
    def test_normal_day(self):
        self.assertAlmostEqual(clock_hours("2026-11-03", "07:00", "15:00"), 8.0)

    def test_overnight_through_fall_back_is_nine_hours(self):
        # Clocks go back at 2 AM on Nov 1, 2026, so 10 PM to 6 AM is 9 real hours.
        self.assertAlmostEqual(clock_hours("2026-10-31", "22:00", "06:00"), 9.0)

    def test_overnight_through_spring_forward_is_seven_hours(self):
        self.assertAlmostEqual(clock_hours("2027-03-13", "22:00", "06:00"), 7.0)

    def test_missing_times(self):
        self.assertIsNone(clock_hours("2026-11-03", "", ""))


class CheckTests(unittest.TestCase):
    def test_clean_card_has_no_fix_findings(self):
        self.assertEqual(checks([card()]), set())

    def test_daylight_saving_mismatch(self):
        self.assertIn("Hours don't match clock times", checks([card(day="2026-10-31", cin="22:00", cout="06:00")]))

    def test_duplicate(self):
        self.assertIn("Duplicate entry", checks([card(), card()]))

    def test_invalid_code(self):
        self.assertIn("Invalid pay code", checks([card(code="OVT", cin="", cout="", hours="2")]))

    def test_california_daily_overtime(self):
        self.assertIn("Missing daily overtime", checks([card(cout="17:00", hours="10")]))

    def test_double_time_after_twelve_hours(self):
        found = checks([card(), card(cin="15:00", cout="20:00", code="OT", hours="5")])
        self.assertIn("Missing double time", found)
        self.assertNotIn("Missing daily overtime", found)

    def test_inactive_employee(self):
        self.assertIn("Inactive employee paid", checks([card()], [emp(status="Terminated")]))

    def test_bank_change_after_last_run(self):
        self.assertIn("Direct deposit changed", checks([card()], [emp(bank="2026-10-29")]))
        self.assertNotIn("Direct deposit changed", checks([card()], [emp(bank="2026-09-01")]))

    def test_large_change_from_last_run(self):
        self.assertIn("Large change from last run", checks([card()], previous=[{"employee_id": "E1", "gross": "500"}]))

    def test_active_employee_with_no_hours(self):
        self.assertIn("Active employee with no hours", checks([card()], [emp(), emp("E2")]))


if __name__ == "__main__":
    unittest.main()
