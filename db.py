"""
Tiny SQLite data layer for the study-partner bot.

Table `students`:
    id            INTEGER PRIMARY KEY  -- internal row id
    telegram_id   INTEGER UNIQUE       -- Telegram user id (one application per user)
    name          TEXT
    phone         TEXT
    course        TEXT                 -- stored lowercased for matching, shown as typed
    course_display TEXT
    status        TEXT                 -- 'waiting' | 'matched'
    matched_with  INTEGER               -- telegram_id of partner, nullable
    created_at    TEXT
"""

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

DB_PATH = "study_partners.db"


def init_db(path: str = DB_PATH):
    global DB_PATH
    DB_PATH = path
    with get_conn() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS students (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                telegram_id INTEGER UNIQUE NOT NULL,
                name TEXT NOT NULL,
                phone TEXT NOT NULL,
                course TEXT NOT NULL,
                course_display TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'waiting',
                matched_with INTEGER,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.commit()


@contextmanager
def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


def upsert_student(telegram_id: int, name: str, phone: str, course: str):
    """Create or replace a student's application. Resets them to 'waiting'."""
    now = datetime.now(timezone.utc).isoformat()
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO students (telegram_id, name, phone, course, course_display, status, matched_with, created_at)
            VALUES (?, ?, ?, ?, ?, 'waiting', NULL, ?)
            ON CONFLICT(telegram_id) DO UPDATE SET
                name=excluded.name,
                phone=excluded.phone,
                course=excluded.course,
                course_display=excluded.course_display,
                status='waiting',
                matched_with=NULL,
                created_at=excluded.created_at
            """,
            (telegram_id, name, phone, course.lower().strip(), course.strip(), now),
        )
        conn.commit()


def get_student(telegram_id: int):
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM students WHERE telegram_id = ?", (telegram_id,)
        ).fetchone()
        return dict(row) if row else None


def list_waiting_in_course(course: str, exclude_telegram_id: int):
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT * FROM students
            WHERE course = ? AND status = 'waiting' AND telegram_id != ?
            ORDER BY created_at ASC
            """,
            (course.lower().strip(), exclude_telegram_id),
        ).fetchall()
        return [dict(r) for r in rows]


def match_students(telegram_id_a: int, telegram_id_b: int):
    """Mark two students as matched with each other, atomically."""
    with get_conn() as conn:
        # Guard: both must still be waiting (avoids a race where two people
        # pick the same partner at the same time).
        rows = conn.execute(
            "SELECT telegram_id, status FROM students WHERE telegram_id IN (?, ?)",
            (telegram_id_a, telegram_id_b),
        ).fetchall()
        statuses = {r["telegram_id"]: r["status"] for r in rows}
        if statuses.get(telegram_id_a) != "waiting" or statuses.get(telegram_id_b) != "waiting":
            return False
        conn.execute(
            "UPDATE students SET status='matched', matched_with=? WHERE telegram_id=?",
            (telegram_id_b, telegram_id_a),
        )
        conn.execute(
            "UPDATE students SET status='matched', matched_with=? WHERE telegram_id=?",
            (telegram_id_a, telegram_id_b),
        )
        conn.commit()
        return True


def unmatch_student(telegram_id: int):
    """Put a student (and their ex-partner, if any) back to 'waiting'."""
    with get_conn() as conn:
        row = conn.execute(
            "SELECT matched_with FROM students WHERE telegram_id=?", (telegram_id,)
        ).fetchone()
        partner_id = row["matched_with"] if row else None
        conn.execute(
            "UPDATE students SET status='waiting', matched_with=NULL WHERE telegram_id=?",
            (telegram_id,),
        )
        if partner_id:
            conn.execute(
                "UPDATE students SET status='waiting', matched_with=NULL WHERE telegram_id=?",
                (partner_id,),
            )
        conn.commit()
        return partner_id


def delete_student(telegram_id: int):
    with get_conn() as conn:
        conn.execute("DELETE FROM students WHERE telegram_id=?", (telegram_id,))
        conn.commit()
