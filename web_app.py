"""
Study Partner Matching — website version (no Telegram, no SQL database).

Flask serves:
  GET  /                -> the single-page website (static/index.html)
  POST /api/apply       -> submit name/phone/course, saved as a row in your
                            Google Sheet
  GET  /api/status      -> look up an applicant by phone
  GET  /api/candidates  -> other students waiting in the same course
  POST /api/match       -> pick a partner; marks both matched in the sheet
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
    return jsonify({"student": student})


@flask_app.get("/api/candidates")
def candidates():
    phone = _clean_phone(request.args.get("phone"))
    if not phone:
        return jsonify({"error": "phone is required"}), 400

    me = db.find_by_phone(phone)
    if not me:
        return jsonify({"error": "No application found for that phone number."}), 404
    if me["status"] != "waiting":
        return jsonify({"error": "You're already matched."}), 400

    others = db.list_waiting_in_course(me["course"], exclude_phone=phone)
    return jsonify({"course": me["course"], "candidates": others})


@flask_app.post("/api/match")
def match():
    data = request.get_json(force=True, silent=True) or {}
    phone = _clean_phone(data.get("phone"))
    partner_phone = _clean_phone(data.get("partner_phone"))

    if not phone or not partner_phone:
        return jsonify({"error": "phone and partner_phone are required"}), 400

    ok = db.match_students(phone, partner_phone)
    if not ok:
        return jsonify({"error": "That student just matched with someone else. Refresh and try another."}), 409

    partner = db.find_by_phone(partner_phone)
    return jsonify({"partner": partner})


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
