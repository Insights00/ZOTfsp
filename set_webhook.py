"""
One-time setup script: tells Telegram where to send updates (your
PythonAnywhere URL), so the bot works in webhook mode.

Run this ONCE, from PythonAnywhere's browser Bash console, after your web
app is up and running:

    python3 set_webhook.py https://yourusername.pythonanywhere.com

(Use your actual PythonAnywhere domain. Don't add a trailing slash.)

It reads BOT_TOKEN and (optionally) WEBHOOK_PATH_SECRET from your .env file,
the same values webhook_app.py uses, so the URL it registers matches the
path webhook_app.py listens on.
"""

import os
import sys
import json
import urllib.request

from dotenv import load_dotenv

load_dotenv()


def main():
    if len(sys.argv) != 2:
        raise SystemExit(
            "Usage: python3 set_webhook.py https://yourusername.pythonanywhere.com"
        )

    base_url = sys.argv[1].rstrip("/")
    token = os.environ.get("BOT_TOKEN")
    if not token:
        raise SystemExit("BOT_TOKEN is not set (check your .env file).")

    path = os.environ.get("WEBHOOK_PATH_SECRET", "webhook")
    full_url = f"{base_url}/{path}"

    api_url = f"https://api.telegram.org/bot{token}/setWebhook"
    payload = json.dumps({"url": full_url}).encode("utf-8")
    req = urllib.request.Request(
        api_url, data=payload, headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req) as resp:
        result = json.loads(resp.read().decode("utf-8"))

    print("Telegram response:", result)
    if result.get("ok"):
        print(f"\nWebhook set to: {full_url}")
    else:
        print("\nSomething went wrong — check the response above.")


if __name__ == "__main__":
    main()
