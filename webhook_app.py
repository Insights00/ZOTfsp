"""
Flask (WSGI) entry point for running the bot in *webhook* mode on
PythonAnywhere's free tier.

PythonAnywhere's free plan keeps a "web app" (something that answers HTTP
requests) running forever, but won't run an arbitrary always-on background
script. So instead of the bot constantly asking Telegram "anything new?"
(polling, what bot.py / app.py do), Telegram instead pushes each new message
straight to this URL as an HTTP POST (a "webhook").

How PythonAnywhere wires this up:
  - PythonAnywhere's "Web" tab generates a WSGI config file for you. You just
    make it import `flask_app` from this file (see README.md for the exact
    lines to paste).
  - This file builds the Telegram bot once per worker process and reuses it
    for every request.
  - set_webhook.py (run once) tells Telegram to start sending updates here.
"""

import asyncio
import logging
import os
import pathlib
import socket
import threading

from dotenv import load_dotenv
from flask import Flask, abort, request
from telegram import Update

import db
from bot import build_application

# Some free-tier hosts offer IPv6 addresses that are advertised but not
# actually routable, which makes outbound HTTPS connections hang for the
# full timeout instead of failing fast and falling back to IPv4. Forcing
# IPv4-only DNS resolution for the whole process avoids that hang.
_original_getaddrinfo = socket.getaddrinfo


def _ipv4_only_getaddrinfo(host, port, family=0, type=0, proto=0, flags=0):
    return _original_getaddrinfo(host, port, socket.AF_INET, type, proto, flags)


socket.getaddrinfo = _ipv4_only_getaddrinfo

# Load .env from the same folder as this file, not whatever directory the
# web server happens to start in (which is why plain load_dotenv() silently
# found nothing when run as a PythonAnywhere WSGI app).
load_dotenv(pathlib.Path(__file__).resolve().parent / ".env")

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s", level=logging.INFO
)
logger = logging.getLogger(__name__)

TOKEN = os.environ.get("BOT_TOKEN")
if not TOKEN:
    raise RuntimeError(
        "BOT_TOKEN environment variable is not set. See README.md's "
        "PythonAnywhere section for where to set it."
    )

# A random path segment so random internet traffic can't hit your webhook.
# Set this to the same value you pass to set_webhook.py.
WEBHOOK_PATH = os.environ.get("WEBHOOK_PATH_SECRET", "webhook")

db.init_db(os.environ.get("DB_PATH", "study_partners.db"))

flask_app = Flask(__name__)

telegram_app = build_application(TOKEN)

# PythonAnywhere's free tier runs this as a plain sync WSGI process (no
# asyncio event loop of its own), but python-telegram-bot is async. We keep
# one event loop alive for the lifetime of the worker process and funnel
# every request through it, one at a time (the lock keeps two overlapping
# requests from using the loop at the same moment).
_loop = asyncio.new_event_loop()
_loop_lock = threading.Lock()
asyncio.set_event_loop(_loop)
_loop.run_until_complete(telegram_app.initialize())
logger.info("Telegram application initialized for webhook mode.")


@flask_app.get("/")
def health():
    return "OK"


@flask_app.post(f"/{WEBHOOK_PATH}")
def telegram_webhook():
    data = request.get_json(force=True, silent=True)
    if data is None:
        abort(400)

    update = Update.de_json(data, telegram_app.bot)
    with _loop_lock:
        _loop.run_until_complete(telegram_app.process_update(update))
    return "OK"
