"""Check a payroll run for errors before it is submitted.

Compares this period's timecards with the employee master file and the last
pay run, and lists everything that should be fixed or confirmed first.
Standard library only.

    python payroll_precheck.py --data samples --out reports
"""

from __future__ import annotations

import argparse
import csv
from collections import defaultdict
from dataclasses import dataclass, asdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

TZ = ZoneInfo("America/Los_Angeles")
MULTIPLIER = {"REG": 1.0, "OT": 1.5, "DT": 2.0, "PTO": 1.0, "SICK": 1.0, "HOL": 1.0}
WORKED_CODES = {"REG", "OT", "DT"}
CHANGE_THRESHOLD = 0.25      # flag gross pay that moved more than 25% from last run
HOURS_TOLERANCE = 0.05       # allowed rounding difference between clock times and reported hours
CA_DAILY_OT = 8              # California: hours over 8 in a workday are overtime
CA_DAILY_DT = 12             # California: hours over 12 in a workday are double time


@dataclass
class Finding:
    severity: str        # "Fix before submitting" or "Confirm"
    check: str
    employee_id: str
    name: str
    detail: str


def read_csv(path: Path) -> list[dict]:
    with path.open(newline="", encoding="utf-8") as handle:
        return [{k: (v or "").strip() for k, v in row.items()} for row in csv.DictReader(handle)]


def clock_hours(work_date: str, clock_in: str, clock_out: str) -> float | None:
    """Real elapsed hours between two local clock times, honoring daylight saving changes."""
    if not clock_in or not clock_out:
        return None
    day = date.fromisoformat(work_date)
    start = datetime.combine(day, datetime.strptime(clock_in, "%H:%M").time())
    end = datetime.combine(day, datetime.strptime(clock_out, "%H:%M").time())
    if end <= start:  # overnight shift ends the next calendar day
        end += timedelta(days=1)
    # Attach the time zone, then subtract in UTC. Subtracting two local times directly
    # ignores the clock change, which is exactly the error this check exists to catch.
    start_utc = start.replace(tzinfo=TZ).astimezone(timezone.utc)
    end_utc = end.replace(tzinfo=TZ).astimezone(timezone.utc)
    return (end_utc - start_utc).total_seconds() / 3600


def gross_pay(rows: list[dict], rate: float) -> float:
    return round(sum(float(r["reported_hours"] or 0) * rate * MULTIPLIER.get(r["pay_code"], 0) for r in rows), 2)


def run_checks(data: dict[str, list[dict]], last_run_date: date) -> tuple[list[Finding], dict[str, float]]:
    employees = {e["employee_id"]: e for e in data["employees"]}
    previous = {p["employee_id"]: float(p["gross"]) for p in data["previous_run"]}
    findings: list[Finding] = []
    by_employee: dict[str, list[dict]] = defaultdict(list)
    seen: dict[tuple, int] = {}

    def add(severity, check, emp_id, detail):
        findings.append(Finding(severity, check, emp_id, employees.get(emp_id, {}).get("name", "Unknown"), detail))

    for row in data["timecards"]:
        emp_id, code = row["employee_id"], row["pay_code"]

        if emp_id not in employees:
            add("Fix before submitting", "Unknown employee", emp_id, f"Timecard for {row['work_date']} has no employee record.")
            continue
        if code not in MULTIPLIER:
            add("Fix before submitting", "Invalid pay code", emp_id, f"'{code}' on {row['work_date']} is not a valid pay code.")

        key = (emp_id, row["work_date"], code, row["clock_in"], row["reported_hours"])
        seen[key] = seen.get(key, 0) + 1
        if seen[key] > 1:
            if seen[key] == 2:
                add("Fix before submitting", "Duplicate entry", emp_id, f"{code} {row['reported_hours']} h on {row['work_date']} was entered twice.")
            continue  # count a duplicated line once, so it doesn't also trigger overtime findings
        by_employee[emp_id].append(row)

        actual = clock_hours(row["work_date"], row["clock_in"], row["clock_out"])
        reported = float(row["reported_hours"] or 0)
        if actual is not None and abs(actual - reported) > HOURS_TOLERANCE:
            add("Fix before submitting", "Hours don't match clock times", emp_id,
                f"{row['work_date']} {row['clock_in']}–{row['clock_out']} is {actual:.2f} h by the clock, "
                f"but {reported:.2f} h were reported. Check for a daylight saving change or a typo.")

    for emp_id, rows in by_employee.items():
        emp = employees.get(emp_id)
        if emp is None:
            continue
        if emp["status"] != "Active":
            add("Fix before submitting", "Inactive employee paid", emp_id, f"Status is {emp['status']} but hours were submitted.")

        # California daily overtime: worked hours by day versus the codes used
        daily: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
        for r in rows:
            if r["pay_code"] in WORKED_CODES:
                daily[r["work_date"]][r["pay_code"]] += float(r["reported_hours"] or 0)
        for day, codes in sorted(daily.items()):
            if codes["REG"] > CA_DAILY_OT:
                add("Fix before submitting", "Missing daily overtime", emp_id,
                    f"{codes['REG']:.2f} regular hours on {day}. California requires overtime after {CA_DAILY_OT} hours in a day.")
            total = sum(codes.values())
            if total > CA_DAILY_DT and codes["DT"] == 0:
                add("Fix before submitting", "Missing double time", emp_id,
                    f"{total:.2f} hours worked on {day} with no double time. California requires it after {CA_DAILY_DT} hours.")

        gross = gross_pay(rows, float(emp["hourly_rate"]))
        prior = previous.get(emp_id)
        if prior and abs(gross - prior) / prior > CHANGE_THRESHOLD:
            add("Confirm", "Large change from last run", emp_id,
                f"Gross ${gross:,.2f} vs ${prior:,.2f} last run ({(gross - prior) / prior:+.0%}).")

    for emp_id, emp in employees.items():
        if emp["status"] != "Active":
            continue
        if emp["bank_changed"] and date.fromisoformat(emp["bank_changed"]) > last_run_date:
            add("Confirm", "Direct deposit changed", emp_id,
                f"Bank details changed {emp['bank_changed']}. Confirm the change with the employee by phone before paying.")
        if emp["w4_changed"] and date.fromisoformat(emp["w4_changed"]) > last_run_date:
            add("Confirm", "Withholding update", emp_id,
                f"New W-4 received {emp['w4_changed']}. Confirm it is entered before this run.")
        if emp_id not in by_employee:
            add("Confirm", "Active employee with no hours", emp_id, "No timecards this period. Confirm leave or a missing timesheet.")

    order = {"Fix before submitting": 0, "Confirm": 1}
    findings.sort(key=lambda f: (order[f.severity], f.check, f.employee_id))
    totals = {e: gross_pay(r, float(employees[e]["hourly_rate"])) for e, r in by_employee.items() if e in employees}
    return findings, totals


def write_report(findings: list[Finding], totals: dict[str, float], period: str, out: Path) -> Path:
    fix = [f for f in findings if f.severity == "Fix before submitting"]
    confirm = [f for f in findings if f.severity == "Confirm"]
    lines = [
        f"# Payroll pre-check, pay period {period}",
        "",
        f"**{len(fix)} to fix before submitting, {len(confirm)} to confirm.** "
        f"{len(totals)} employees, estimated gross ${sum(totals.values()):,.2f}.",
        "",
    ]
    for title, group in (("Fix before submitting", fix), ("Confirm", confirm)):
        if not group:
            continue
        lines += [f"## {title}", "", "| Check | Employee | Detail |", "|---|---|---|"]
        lines += [f"| {f.check} | {f.name} ({f.employee_id}) | {f.detail} |" for f in group]
        lines.append("")
    lines += ["Checked by: ______________________  Date: __________", ""]
    path = out / f"payroll-precheck-{period}.md"
    path.write_text("\n".join(lines), encoding="utf-8")
    with (out / f"payroll-precheck-{period}.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(Finding.__dataclass_fields__))
        writer.writeheader()
        writer.writerows(asdict(f) for f in findings)
    return path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data", type=Path, default=Path("samples"))
    parser.add_argument("--out", type=Path, default=Path("reports"))
    parser.add_argument("--period", default="2026-10-26_2026-11-08", help="label for the report")
    parser.add_argument("--last-run", type=date.fromisoformat, default=date(2026, 10, 23),
                        help="date of the previous pay run, YYYY-MM-DD")
    args = parser.parse_args()

    data = {name: read_csv(args.data / f"{name}.csv") for name in ("timecards", "employees", "previous_run")}
    findings, totals = run_checks(data, args.last_run)
    args.out.mkdir(parents=True, exist_ok=True)
    path = write_report(findings, totals, args.period, args.out)
    fix = sum(1 for f in findings if f.severity == "Fix before submitting")
    print(f"{fix} to fix, {len(findings) - fix} to confirm. Report: {path}")


if __name__ == "__main__":
    main()
