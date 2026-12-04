"""Generate fictional sample payroll data in ../samples.

A two-week California pay period (Oct 26 to Nov 8, 2026) that includes the
end of daylight saving time on Sunday, Nov 1. A handful of errors are planted
so the pre-check has something to find.
"""

import csv
import random
from datetime import date, timedelta
from pathlib import Path

random.seed(11)
OUT = Path(__file__).resolve().parent.parent / "samples"
START = date(2026, 10, 26)
NAMES = ["Avery Kim", "Blake Patel", "Casey Ramos", "Dana Okafor", "Elliot Silva", "Frankie Cohen",
         "Gray Haddad", "Harper Larsen", "Indie Nguyen", "Jules Garcia", "Kai Morgan", "Logan Reese",
         "Morgan Tate", "Noel Bishop", "Oakley Ford", "Parker Diaz", "Quinn Ellis", "Reese Wong",
         "Sage Murphy", "Taylor Brooks"]


def write(name, rows):
    with (OUT / f"{name}.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def main():
    OUT.mkdir(exist_ok=True)
    employees = []
    for i, name in enumerate(NAMES):
        employees.append({"employee_id": f"E{1001 + i}", "name": name, "status": "Active",
                          "hourly_rate": f"{random.choice([22, 24, 26.5, 28, 31, 35]):.2f}",
                          "bank_changed": "", "w4_changed": ""})
    employees[14]["status"] = "Terminated"          # still has hours below
    employees[8]["bank_changed"] = "2026-10-29"     # changed after last run
    employees[3]["w4_changed"] = "2026-10-27"       # new withholding
    by_id = {e["employee_id"]: e for e in employees}

    timecards = []
    workdays = [START + timedelta(days=d) for d in range(14) if (START + timedelta(days=d)).weekday() < 5]
    for e in employees:
        if e["employee_id"] == "E1019":              # active, but no timesheet turned in
            continue
        for day in workdays:
            timecards.append({"employee_id": e["employee_id"], "work_date": day.isoformat(),
                              "clock_in": "07:00", "clock_out": "15:00", "pay_code": "REG", "reported_hours": "8"})

    # E1006 works nights. The Saturday shift runs through the 2 AM clock change on Nov 1:
    # 9 real hours, but 8 were reported.
    for t in timecards:
        if t["employee_id"] == "E1006":
            t["clock_in"], t["clock_out"] = "22:00", "06:00"
    timecards.append({"employee_id": "E1006", "work_date": "2026-10-31", "clock_in": "22:00",
                      "clock_out": "06:00", "pay_code": "REG", "reported_hours": "8"})
    # Duplicate line
    timecards.append(dict(next(t for t in timecards if t["employee_id"] == "E1002")))
    # Invalid pay code
    timecards.append({"employee_id": "E1011", "work_date": "2026-11-06", "clock_in": "", "clock_out": "",
                      "pay_code": "OVT", "reported_hours": "2"})
    # Ten regular hours in one day (should be 8 REG + 2 OT)
    for t in timecards:
        if t["employee_id"] == "E1004" and t["work_date"] == "2026-11-03":
            t["clock_out"], t["reported_hours"] = "17:00", "10"
    # Thirteen-hour day coded as 8 REG + 5 OT (needs 1 hour of double time)
    for t in timecards:
        if t["employee_id"] == "E1013" and t["work_date"] == "2026-11-05":
            t["clock_out"] = "15:00"
    timecards.append({"employee_id": "E1013", "work_date": "2026-11-05", "clock_in": "15:00", "clock_out": "20:00",
                      "pay_code": "OT", "reported_hours": "5"})
    # Heavy overtime week for a large change from last run
    for day in workdays[5:]:
        timecards.append({"employee_id": "E1017", "work_date": day.isoformat(), "clock_in": "15:00",
                          "clock_out": "19:00", "pay_code": "OT", "reported_hours": "4"})
    # Hours for someone not in the employee file
    timecards.append({"employee_id": "E2040", "work_date": "2026-11-02", "clock_in": "07:00", "clock_out": "15:00",
                      "pay_code": "REG", "reported_hours": "8"})
    # Some PTO
    timecards.append({"employee_id": "E1009", "work_date": "2026-11-07", "clock_in": "", "clock_out": "",
                      "pay_code": "PTO", "reported_hours": "8"})

    previous = [{"employee_id": e["employee_id"], "gross": f"{80 * float(e['hourly_rate']):.2f}"}
                for e in employees if e["employee_id"] in by_id]

    write("employees", employees)
    write("timecards", sorted(timecards, key=lambda t: (t["employee_id"], t["work_date"], t["clock_in"])))
    write("previous_run", previous)
    print(f"Wrote {len(timecards)} timecard lines for {len(employees)} employees to {OUT}")


if __name__ == "__main__":
    main()
