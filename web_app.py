"""
Study Partner Matching — website version (no Telegram, no SQL database).

Flask serves:
  GET  /                -> the single-page website (static/index.html)
  POST /api/apply       -> submit name/phone/course, saved as a row in your
                            Google Sheet, and auto-matched right away
                            (same course preferred, any other waiting
                            student as a fallback)
  GET  /api/status      -> look up an applicant by phone (used by the
                            personal, shareable status link)
  POST /api/reset       -> unmatch and go back to waiting

Run locally with:   python3 web_app.py
On Render, start with: gunicorn web_app:flask_app --bind 0.0.0.0:$PORT
"""

import os
import re

from dotenv import load_dotenv
from flask import Flask, jsonify, request, send_from_directory

import sheets_db as db

load_dotenv()

flask_app = Flask(__name__, static_folder="static", static_url_path="")

PHONE_RE = re.compile(r"^\+?[0-9][0-9 \-]{6,14}[0-9]$")


def _clean_phone(raw: str) -> str:
    return (raw or "").strip()


@flask_app.get("/")
def index():
    return flask_app.send_static_file("index.html")


@flask_app.get("/api/status")
def status():
    phone = _clean_phone(request.args.get("phone"))
    if not phone:
        return jsonify({"error": "phone is required"}), 400

    student = db.find_by_phone(phone)
    if not student:
        return jsonify({"found": False})

    partner = None
    if student["status"] == "matched" and student["matched_with"]:
        partner = db.find_by_phone(student["matched_with"])

    return jsonify({"found": True, "student": student, "partner": partner})


@flask_app.post("/api/apply")
def apply():
    data = request.get_json(force=True, silent=True) or {}
    name = (data.get("name") or "").strip()
    phone = _clean_phone(data.get("phone"))
    course = (data.get("course") or "").strip()

    if not name or len(name) > 100:
        return jsonify({"error": "Please enter a valid name."}), 400
    if not PHONE_RE.match(phone):
        return jsonify({"error": "Please enter a valid phone number, e.g. +2348012345678."}), 400
    if not course or len(course) > 100:
        return jsonify({"error": "Please enter a valid course."}), 400

    student = db.upsert_student(phone=phone, name=name, course=course)

    # Try to auto-match right away: prefer someone in the same course, but
    # don't leave the student waiting forever if nobody else is taking that
    # course yet — fall back to anyone else currently waiting.
    same_course_candidates = db.list_waiting_in_course(course, exclude_phone=phone)
    candidates = same_course_candidates or db.list_waiting_any(exclude_phone=phone)

    matched_partner = None
    for candidate in candidates:
        if db.match_students(phone, candidate["phone"]):
            matched_partner = db.find_by_phone(candidate["phone"])
            student = db.find_by_phone(phone)  # refresh: now "matched"
            break

    return jsonify({"student": student, "partner": matched_partner})


@flask_app.post("/api/reset")
def reset():
    data = request.get_json(force=True, silent=True) or {}
    phone = _clean_phone(data.get("phone"))
    if not phone:
        return jsonify({"error": "phone is required"}), 400

    db.unmatch_student(phone)
    return jsonify({"ok": True})


if __name__ == "__main__":
    flask_app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "8080")), debug=True)
