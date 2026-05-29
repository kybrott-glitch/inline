import logging
import json
import os
import uuid
from telegram import (
    Update,
    InlineQueryResultArticle,
    InputTextMessageContent,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
)
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    InlineQueryHandler,
    CallbackQueryHandler,
    ConversationHandler,
    filters,
    ContextTypes,
)

# ── Logging ──────────────────────────────────────────────────────────────────
logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

# ── Storage ───────────────────────────────────────────────────────────────────
DATA_FILE = "snippets.json"

def load_data() -> dict:
    if os.path.exists(DATA_FILE):
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}          # { user_id: { snippet_id: {name, text, emoji} } }

def save_data(data: dict) -> None:
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

def get_user_snippets(data: dict, user_id: str) -> dict:
    return data.get(user_id, {})

# ── Conversation states ───────────────────────────────────────────────────────
WAIT_NAME, WAIT_TEXT = range(2)

# ── /start ────────────────────────────────────────────────────────────────────
async def start(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    text = (
        "👋 *Welcome to Snippet Bot!*\n\n"
        "Save snippets of text or premium emojis and send them anywhere "
        "using inline mode.\n\n"
        "*Commands:*\n"
        "• /add — save a new snippet\n"
        "• /list — view all your snippets\n"
        "• /delete — remove a snippet\n"
        "• /help — show this message\n\n"
        "*Inline usage:*\n"
        "Type `@YourBotUsername` in any chat, optionally followed by a "
        "search term, and pick a snippet to send it instantly."
    )
    await update.message.reply_text(text, parse_mode="Markdown")

# ── /help ─────────────────────────────────────────────────────────────────────
async def help_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    await start(update, ctx)

# ── /add conversation ─────────────────────────────────────────────────────────
async def add_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    await update.message.reply_text(
        "📝 *Add a new snippet*\n\nStep 1 of 2 — Send me a *short name* "
        "(label) for this snippet.\nExample: `morning greeting`",
        parse_mode="Markdown",
    )
    return WAIT_NAME

async def add_name(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    name = update.message.text.strip()
    if not name:
        await update.message.reply_text("Name can't be empty. Try again:")
        return WAIT_NAME

    ctx.user_data["new_snippet_name"] = name
    await update.message.reply_text(
        f"✅ Name set to *{name}*\n\n"
        "Step 2 of 2 — Now send me the *snippet content* "
        "(text, emojis, anything you want to paste later).",
        parse_mode="Markdown",
    )
    return WAIT_TEXT

async def add_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    snippet_text = update.message.text  # keep original whitespace / emojis
    name = ctx.user_data.pop("new_snippet_name", "Untitled")
    user_id = str(update.effective_user.id)

    data = load_data()
    if user_id not in data:
        data[user_id] = {}

    snippet_id = str(uuid.uuid4())[:8]
    data[user_id][snippet_id] = {"name": name, "text": snippet_text}
    save_data(data)

    await update.message.reply_text(
        f"✅ Snippet *{name}* saved!\n\n"
        f"Use it inline by typing `@YourBotUsername {name}` in any chat.",
        parse_mode="Markdown",
    )
    return ConversationHandler.END

async def add_cancel(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    ctx.user_data.pop("new_snippet_name", None)
    await update.message.reply_text("❌ Cancelled.")
    return ConversationHandler.END

# ── /list ─────────────────────────────────────────────────────────────────────
async def list_snippets(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    user_id = str(update.effective_user.id)
    snippets = get_user_snippets(load_data(), user_id)

    if not snippets:
        await update.message.reply_text(
            "You have no snippets yet. Use /add to create one."
        )
        return

    lines = ["📋 *Your snippets:*\n"]
    for sid, s in snippets.items():
        preview = s["text"][:40].replace("\n", " ")
        ellipsis = "…" if len(s["text"]) > 40 else ""
        lines.append(f"• *{s['name']}* `[{sid}]`\n  _{preview}{ellipsis}_")

    await update.message.reply_text(
        "\n".join(lines), parse_mode="Markdown"
    )

# ── /delete ───────────────────────────────────────────────────────────────────
async def delete_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    user_id = str(update.effective_user.id)
    snippets = get_user_snippets(load_data(), user_id)

    if not snippets:
        await update.message.reply_text("You have no snippets to delete.")
        return

    buttons = [
        [InlineKeyboardButton(s["name"], callback_data=f"del:{sid}")]
        for sid, s in snippets.items()
    ]
    buttons.append([InlineKeyboardButton("❌ Cancel", callback_data="del:cancel")])

    await update.message.reply_text(
        "Which snippet do you want to delete?",
        reply_markup=InlineKeyboardMarkup(buttons),
    )

async def delete_callback(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()

    _, sid = query.data.split(":", 1)
    if sid == "cancel":
        await query.edit_message_text("Cancelled.")
        return

    user_id = str(update.effective_user.id)
    data = load_data()
    snippet = data.get(user_id, {}).pop(sid, None)
    save_data(data)

    if snippet:
        await query.edit_message_text(f"🗑 Deleted *{snippet['name']}*.", parse_mode="Markdown")
    else:
        await query.edit_message_text("Snippet not found.")

# ── Inline query ──────────────────────────────────────────────────────────────
async def inline_query(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    query_text = (update.inline_query.query or "").strip().lower()
    user_id = str(update.inline_query.from_user.id)
    snippets = get_user_snippets(load_data(), user_id)

    results = []
    for sid, s in snippets.items():
        # Filter by query text (searches name and content)
        if query_text and (
            query_text not in s["name"].lower()
            and query_text not in s["text"].lower()
        ):
            continue

        results.append(
            InlineQueryResultArticle(
                id=sid,
                title=s["name"],
                description=s["text"][:80],
                input_message_content=InputTextMessageContent(
                    message_text=s["text"]
                ),
            )
        )
        if len(results) >= 50:  # Telegram inline limit
            break

    if not results and not query_text:
        # Prompt new users
        results.append(
            InlineQueryResultArticle(
                id="help",
                title="No snippets yet",
                description="Open the bot and use /add to save your first snippet.",
                input_message_content=InputTextMessageContent(
                    "Use /add in @YourBotUsername to save snippets!"
                ),
            )
        )

    await update.inline_query.answer(results, cache_time=0)

# ── Main ──────────────────────────────────────────────────────────────────────
def main() -> None:
    token = os.environ.get("BOT_TOKEN")
    if not token:
        raise RuntimeError("Set the BOT_TOKEN environment variable.")

    app = Application.builder().token(token).build()

    # /add conversation
    add_conv = ConversationHandler(
        entry_points=[CommandHandler("add", add_start)],
        states={
            WAIT_NAME: [MessageHandler(filters.TEXT & ~filters.COMMAND, add_name)],
            WAIT_TEXT: [MessageHandler(filters.TEXT & ~filters.COMMAND, add_text)],
        },
        fallbacks=[CommandHandler("cancel", add_cancel)],
    )

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(CommandHandler("list", list_snippets))
    app.add_handler(CommandHandler("delete", delete_cmd))
    app.add_handler(CallbackQueryHandler(delete_callback, pattern=r"^del:"))
    app.add_handler(add_conv)
    app.add_handler(InlineQueryHandler(inline_query))

    logger.info("Bot is running…")
    app.run_polling(allowed_updates=Update.ALL_TYPES)

if __name__ == "__main__":
    main()
