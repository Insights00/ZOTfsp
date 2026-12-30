"""
Google Sheets data layer for the study-partner website.

Uses a Google Cloud "service account" (a robot account, not your personal
Google login) to read/write a Google Sheet you own. See README.md's
"Google Sheets setup" section for how to create one and share your sheet
with it.

Sheet layout (row 1 is headers, exactly these column names, in this order):
  phone | name | course | status | matched_with | created_at

- phone: used as the unique id for an applicant (simplest thing every
  student already has, with no login system to build).
- status: "waiting" or "matched"
- matched_with: the partner's phone number, blank if waiting
"""

import json
import os
import threading
from datetime import datetime, timezone

import gspread
from google.oauth2.service_account import Credentials

SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]

HEADERS = ["phone", "name", "course", "status", "matched_with", "created_at"]

_lock = threading.Lock()
_sheet = None


def _get_sheet():
    global _sheet
    if _sheet is not None:
        return _sheet

    creds_json = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON")
    sheet_id = os.environ.get("GOOGLE_SHEET_ID")
    if not creds_json or not sheet_id:
        raise RuntimeError(
            "GOOGLE_SERVICE_ACCOUNT_JSON and/or GOOGLE_SHEET_ID environment "
            "variables are not set. See README.md's Google Sheets setup section."
        )

    info = json.loads(creds_json)
    creds = Credentials.from_service_account_info(info, scopes=SCOPES)
    gc = gspread.authorize(creds)
    sh = gc.open_by_key(sheet_id)
    worksheet = sh.sheet1

    # Make sure the header row exists (first-run convenience).
    first_row = worksheet.row_values(1)
    if first_row != HEADERS:
        worksheet.update("A1", [HEADERS])

    _sheet = worksheet
    return _sheet


def _row_to_dict(row: list) -> dict:
    padded = row + [""] * (len(HEADERS) - len(row))
    return dict(zip(HEADERS, padded))


def _all_records() -> list:
    """Returns list of (row_number, dict) for every applicant row (row 2+)."""
    sheet = _get_sheet()
    values = sheet.get_all_values()
    records = []
    for i, row in enumerate(values[1:], start=2):  # skip header row
        if any(cell.strip() for cell in row):
            records.append((i, _row_to_dict(row)))
    return records


def find_by_phone(phone: str):
    for _row_num, record in _all_records():
        if record["phone"] == phone:
            return record
    return None


def upsert_student(phone: str, name: str, course: str):
    """Create or replace an applicant's row. Resets them to 'waiting'."""
    now = datetime.now(timezone.utc).isoformat()
    course_key = course.strip().lower()

    with _lock:
        sheet = _get_sheet()
        existing_row_num = None
        for row_num, record in _all_records():
            if record["phone"] == phone:
                existing_row_num = row_num
                break

        new_row = [phone, name.strip(), course.strip(), "waiting", "", now]
        if existing_row_num:
            sheet.update(f"A{existing_row_num}:F{existing_row_num}", [new_row])
        else:
            sheet.append_row(new_row)

    return {
        "phone": phone,
        "name": name.strip(),
        "course": course.strip(),
        "status": "waiting",
        "matched_with": "",
        "created_at": now,
    }


def list_waiting_any(exclude_phone: str, order_by_oldest: bool = True) -> list:
    """Every other student currently waiting, any course. Oldest first, so
    people who've been waiting longest get matched first."""
    out = [
        record
        for _row_num, record in _all_records()
        if record["status"] == "waiting" and record["phone"] != exclude_phone
    ]
    if order_by_oldest:
        out.sort(key=lambda r: r["created_at"])
    return out


def list_waiting_in_course(course: str, exclude_phone: str) -> list:
    course_key = course.strip().lower()
    out = []
    for _row_num, record in _all_records():
        if (
            record["status"] == "waiting"
            and record["course"].strip().lower() == course_key
            and record["phone"] != exclude_phone
        ):
            out.append(record)
    return out


def match_students(phone_a: str, phone_b: str) -> bool:
    """Mark two students matched with each other. Returns False if either
    is no longer waiting (e.g. someone else matched with them first)."""
    with _lock:
        rows = _all_records()
        row_a = next((r for r in rows if r[1]["phone"] == phone_a), None)
        row_b = next((r for r in rows if r[1]["phone"] == phone_b), None)

        if not row_a or not row_b:
            return False
        if row_a[1]["status"] != "waiting" or row_b[1]["status"] != "waiting":
            return False

        sheet = _get_sheet()
        sheet.update_cell(row_a[0], HEADERS.index("status") + 1, "matched")
        sheet.update_cell(row_a[0], HEADERS.index("matched_with") + 1, phone_b)
        sheet.update_cell(row_b[0], HEADERS.index("status") + 1, "matched")
        sheet.update_cell(row_b[0], HEADERS.index("matched_with") + 1, phone_a)
        return True


def unmatch_student(phone: str):
    """Put a student (and their ex-partner, if any) back to 'waiting'."""
    with _lock:
        rows = _all_records()
        row = next((r for r in rows if r[1]["phone"] == phone), None)
        if not row:
            return None

        partner_phone = row[1]["matched_with"] or None
        sheet = _get_sheet()
        sheet.update_cell(row[0], HEADERS.index("status") + 1, "waiting")
        sheet.update_cell(row[0], HEADERS.index("matched_with") + 1, "")

        if partner_phone:
            partner_row = next(
                (r for r in rows if r[1]["phone"] == partner_phone), None
            )
            if partner_row:
                sheet.update_cell(partner_row[0], HEADERS.index("status") + 1, "waiting")
                sheet.update_cell(partner_row[0], HEADERS.index("matched_with") + 1, "")

        return partner_phone
