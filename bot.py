"""
Study Partner Matching Bot (Telegram)

Flow:
  /start  -> collect Name, Phone number, Course (one question at a time)
  /find   -> show other waiting students in the same course as inline buttons
             tapping one sends both students each other's name + phone and
             marks them as matched
  /status -> show your current application / match
  /cancel -> cancel whatever you're in the middle of
  /reset  -> if matched, un-match and go back to waiting

Storage: SQLite (db.py). Run `python bot.py` with BOT_TOKEN set (see .env.example).
"""

import logging
import os
import re

from dotenv import load_dotenv
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardRemove, Update
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    ConversationHandler,
    MessageHandler,
    filters,
)
from telegram.request import HTTPXRequest

import db

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s", level=logging.INFO
)
logger = logging.getLogger(__name__)

# Conversation states
NAME, PHONE, COURSE = range(3)

PHONE_RE = re.compile(r"^\+?[0-9][0-9 \-]{6,14}[0-9]$")


# ----------------------------------------------------------------------------
# Application flow: /start -> name -> phone -> course
# ----------------------------------------------------------------------------

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    existing = db.get_student(update.effective_user.id)
    if existing and existing["status"] == "matched":
        await update.message.reply_text(
            "You're already matched with a study partner! Use /status to see them, "
            "or /reset if you'd like to find a different partner."
        )
        return ConversationHandler.END

    await update.message.reply_text(
        "Welcome to Zenith Online Tutorial Study Partner bot, Scholar! 👋\n\n"
        "Let's get you set up. First, What is your full name?",
        reply_markup=ReplyKeyboardRemove(),
    )
    return NAME


async def receive_name(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    name = update.message.text.strip()
    if not name or len(name) > 100:
        await update.message.reply_text("Please send a valid name.")
        return NAME
    context.user_data["name"] = name
    await update.message.reply_text(
        "That's nice. What is your phone number? (e.g. +2348012345678)"
    )
    return PHONE


async def receive_phone(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    phone = update.message.text.strip()
    if not PHONE_RE.match(phone):
        await update.message.reply_text(
            "That doesn't look like a valid phone number. Please try again, "
            "e.g. +2348012345678"
        )
        return PHONE
    context.user_data["phone"] = phone
    await update.message.reply_text("And finally, Which course are you aspiring for?")
    return COURSE


async def receive_course(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    course = update.message.text.strip()
    if not course or len(course) > 100:
        await update.message.reply_text("Please send a valid course name.")
        return COURSE

    user = update.effective_user
    db.upsert_student(
        telegram_id=user.id,
        name=context.user_data["name"],
        phone=context.user_data["phone"],
        course=course,
    )
    await update.message.reply_text(
        f"You're all set, Zenite, {context.user_data['name']}!\n\n"
        f"Course: {course}\n\n"
        "Use /find to see other students waiting for a study partner in the same course with you."
    )
    context.user_data.clear()
    return ConversationHandler.END


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    context.user_data.clear()
    await update.message.reply_text(
        "Cancelled. Send /start whenever you're ready to apply.",
        reply_markup=ReplyKeyboardRemove(),
    )
    return ConversationHandler.END


# ----------------------------------------------------------------------------
# /find — list waiting students in the same course, pick one to match with
# ----------------------------------------------------------------------------

async def find(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    me = db.get_student(user.id)

    if not me:
        await update.message.reply_text("You haven't applied yet — send /start first.")
        return

    if me["status"] == "matched":
        await update.message.reply_text(
            "You're already matched. Use /status to see your partner, or /reset to look again."
        )
        return

    candidates = db.list_waiting_in_course(me["course"], exclude_telegram_id=user.id)
    if not candidates:
        await update.message.reply_text(
            f"No one else is waiting for a partner in \"{me['course_display']}\" right now. "
            "Check back later, or ask a fellow Zenith Student to apply with /start!"
        )
        return

    buttons = [
        [InlineKeyboardButton(c["name"], callback_data=f"pick:{c['telegram_id']}")]
        for c in candidates
    ]
    await update.message.reply_text(
        f"Students waiting for a partner in \"{me['course_display']}\":",
        reply_markup=InlineKeyboardMarkup(buttons),
    )


async def pick_partner(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()

    me_id = query.from_user.id
    partner_id = int(query.data.split(":", 1)[1])

    me = db.get_student(me_id)
    partner = db.get_student(partner_id)

    if not me or me["status"] != "waiting":
        await query.edit_message_text("You're not currently waiting for a match.")
        return
    if not partner or partner["status"] != "waiting":
        await query.edit_message_text(
            "Sorry, that student just matched with someone else. Send /find to see who's left."
        )
        return

    ok = db.match_students(me_id, partner_id)
    if not ok:
        await query.edit_message_text(
            "Sorry, that student just matched with someone else. Send /find to see who's left."
        )
        return

    await query.edit_message_text(f"You're matched with {partner['name']}! 🎉")

    await context.bot.send_message(
        chat_id=me_id,
        text=(
            f"You're matched with your study partner! 🎉\n\n"
            f"Name: {partner['name']}\n"
            f"Phone: {partner['phone']}\n"
            f"Course: {partner['course_display']}"
        ),
    )
    await context.bot.send_message(
        chat_id=partner_id,
        text=(
            f"You've been matched with a study partner! 🎉\n\n"
            f"Name: {me['name']}\n"
            f"Phone: {me['phone']}\n"
            f"Course: {me['course_display']}"
        ),
    )


# ----------------------------------------------------------------------------
# /status and /reset
# ----------------------------------------------------------------------------

async def status(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    me = db.get_student(update.effective_user.id)
    if not me:
        await update.message.reply_text("You haven't applied yet — send /start first.")
        return

    if me["status"] == "waiting":
        await update.message.reply_text(
            f"Name: {me['name']}\nCourse: {me['course_display']}\n"
            "Status: waiting for a match. Use /find to see who's available."
        )
    else:
        partner = db.get_student(me["matched_with"])
        partner_line = (
            f"Partner: {partner['name']} ({partner['phone']})"
            if partner
            else "Partner: (no longer available)"
        )
        await update.message.reply_text(
            f"Name: {me['name']}\nCourse: {me['course_display']}\n"
            f"Status: matched\n{partner_line}\n\nUse /reset to find a different partner."
        )


async def reset(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user_id = update.effective_user.id
    me = db.get_student(user_id)
    if not me:
        await update.message.reply_text("You haven't applied yet — send /start first.")
        return

    if me["status"] != "matched":
        await update.message.reply_text("You're already waiting. Use /find to see candidates.")
        return

    partner_id = db.unmatch_student(user_id)
    await update.message.reply_text("You've been unmatched. Send /find to look for a new partner.")
    if partner_id:
        await context.bot.send_message(
            chat_id=partner_id,
            text="Your study partner unmatched from you. Send /find to look for a new partner.",
        )


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(
        "/start - apply with your name, phone and course\n"
        "/find - see others waiting in your course and pick a partner\n"
        "/status - see your application / current match\n"
        "/reset - unmatch and look for someone else\n"
        "/cancel - cancel the application you're filling in"
    )


def build_application(token: str) -> Application:
    """Create the python-telegram-bot Application with all handlers wired up.
    Does NOT start polling — callers decide how to run it (see main() below
    for a simple standalone run, or app.py for running under Uvicorn)."""
    # Longer timeouts than the library default (5s): free hosts like Render
    # can be slow to open a network connection right after waking from an
    # idle sleep, and the default was too short for that first request.
    request = HTTPXRequest(
        connect_timeout=20.0,
        read_timeout=20.0,
        write_timeout=20.0,
        pool_timeout=20.0,
    )
    application = Application.builder().token(token).request(request).build()

    conv_handler = ConversationHandler(
        entry_points=[CommandHandler("start", start)],
        states={
            NAME: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_name)],
            PHONE: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_phone)],
            COURSE: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_course)],
        },
        fallbacks=[CommandHandler("cancel", cancel)],
    )

    application.add_handler(conv_handler)
    application.add_handler(CommandHandler("find", find))
    application.add_handler(CommandHandler("status", status))
    application.add_handler(CommandHandler("reset", reset))
    application.add_handler(CommandHandler("help", help_command))
    application.add_handler(CallbackQueryHandler(pick_partner, pattern=r"^pick:\d+$"))
    return application


def main() -> None:
    """Standalone run for local testing: `python bot.py`. Not used by Pxxl —
    Pxxl runs app.py under Uvicorn instead (see app.py and the README)."""
    load_dotenv()
    token = os.environ.get("BOT_TOKEN")
    if not token:
        raise SystemExit(
            "BOT_TOKEN environment variable is not set. See .env.example / README.md."
        )

    db.init_db(os.environ.get("DB_PATH", "study_partners.db"))
    application = build_application(token)

    logger.info("Bot starting (standalone polling mode)...")
    application.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
