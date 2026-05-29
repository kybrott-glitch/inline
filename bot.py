"""
Telegram Snippet Bot — with full premium custom-emoji support.

HOW CUSTOM EMOJIS WORK IN INLINE MODE
──────────────────────────────────────
Telegram does NOT allow custom_emoji entities in the *initial* inline result.
The workaround (official Telegram advice):
  1. Answer the inline query with plain text (emoji placeholder chars kept).
  2. Listen for the chosen_inline_result update.
  3. Immediately edit the sent message to re-apply the stored entities
     (including custom_emoji entities).

This requires:
  • "inline feedback" enabled in @BotFather  →  /setinlinefeedback  → 100%
  • The bot owner must have Telegram Premium (for custom emoji in non-Fragment bots).
"""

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
    MessageEntity,
)
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    InlineQueryHandler,
    CallbackQueryHandler,
    ChosenInlineResultHandler,
    ConversationHandler,
    filters,
    ContextTypes,
)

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
    return {}


def save_data(data: dict) -> None:
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def get_user_snippets(data: dict, user_id: str) -> dict:
    return data.get(user_id, {})


# ── Entity helpers ────────────────────────────────────────────────────────────

def entities_to_json(entities: list[MessageEntity]) -> list[dict]:
    """Serialize MessageEntity list to plain dicts for storage."""
    result = []
    for e in entities:
        d = {
            "type": e.type,
            "offset": e.offset,
            "length": e.length,
        }
        if e.custom_emoji_id:
            d["custom_emoji_id"] = e.custom_emoji_id
        if e.url:
            d["url"] = e.url
        if e.language:
            d["language"] = e.language
        result.append(d)
    return result


def json_to_entities(raw: list[dict]) -> list[MessageEntity]:
    """Deserialize stored dicts back to MessageEntity objects."""
    entities = []
    for d in raw:
        entities.append(
            MessageEntity(
                type=d["type"],
                offset=d["offset"],
                length=d["length"],
                custom_emoji_id=d.get("custom_emoji_id"),
                url=d.get("url"),
                language=d.get("language"),
            )
        )
    return entities


def has_custom_emoji(entities: list[dict]) -> bool:
    return any(e.get("type") == MessageEntity.CUSTOM_EMOJI for e in entities)


# ── Conversation states ───────────────────────────────────────────────────────
WAIT_NAME, WAIT_TEXT = range(2)


# ── /start & /help ────────────────────────────────────────────────────────────
async def start(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    text = (
        "👋 *Welcome to Snippet Bot!*\n\n"
        "Save text snippets (including premium custom emojis 🌟) and send "
        "them anywhere using inline mode.\n\n"
        "*Commands:*\n"
        "• /add — save a new snippet\n"
        "• /list — view all your snippets\n"
        "• /delete — remove a snippet\n"
        "• /help — show this message\n\n"
        "*Inline usage:*\n"
        "Type `@YourBotUsername` (optionally followed by a search term) in "
        "any chat and tap a snippet to send it.\n\n"
        "⚠️ *Custom emoji requirement:* The bot owner must have Telegram "
        "Premium for custom emojis to display correctly."
    )
    await update.message.reply_text(text, parse_mode="Markdown")


async def help_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    await start(update, ctx)


# ── /add conversation ─────────────────────────────────────────────────────────
async def add_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    await update.message.reply_text(
        "📝 *Add a new snippet* — Step 1 of 2\n\n"
        "Send me a *short name* (label) for this snippet.\n"
        "Example: `morning greeting`",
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
        f"✅ Name: *{name}*\n\n"
        "Step 2 of 2 — Send me the snippet content.\n"
        "You can include text, regular emojis, or *premium custom emojis* — "
        "just send the message normally and they'll be saved.",
        parse_mode="Markdown",
    )
    return WAIT_TEXT


async def add_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    msg = update.message
    snippet_text = msg.text or msg.caption or ""
    raw_entities = entities_to_json(list(msg.entities or []))

    name = ctx.user_data.pop("new_snippet_name", "Untitled")
    user_id = str(update.effective_user.id)

    data = load_data()
    if user_id not in data:
        data[user_id] = {}

    snippet_id = str(uuid.uuid4())[:8]
    data[user_id][snippet_id] = {
        "name": name,
        "text": snippet_text,
        "entities": raw_entities,  # ← persisted for later editing
    }
    save_data(data)

    has_ce = has_custom_emoji(raw_entities)
    emoji_note = (
        "\n✨ Custom emoji detected and saved!" if has_ce else ""
    )
    await msg.reply_text(
        f"✅ Snippet *{name}* saved!{emoji_note}\n\n"
        "Use inline mode: type `@YourBotUsername` in any chat.",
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
        ce_badge = " ✨" if has_custom_emoji(s.get("entities", [])) else ""
        lines.append(f"• *{s['name']}*{ce_badge} `[{sid}]`\n  _{preview}{ellipsis}_")

    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")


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
        await query.edit_message_text(
            f"🗑 Deleted *{snippet['name']}*.", parse_mode="Markdown"
        )
    else:
        await query.edit_message_text("Snippet not found.")


# ── Inline query ──────────────────────────────────────────────────────────────
async def inline_query(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    query_text = (update.inline_query.query or "").strip().lower()
    user_id = str(update.inline_query.from_user.id)
    snippets = get_user_snippets(load_data(), user_id)

    results = []
    for sid, s in snippets.items():
        if query_text and (
            query_text not in s["name"].lower()
            and query_text not in s["text"].lower()
        ):
            continue

        # Build description — show ✨ badge for custom emoji snippets
        ce = has_custom_emoji(s.get("entities", []))
        description = ("✨ " if ce else "") + s["text"][:80]

        results.append(
            InlineQueryResultArticle(
                id=sid,
                title=s["name"],
                description=description,
                # Plain text sent first; custom emoji entities applied in
                # chosen_inline_result handler via editMessageText.
                input_message_content=InputTextMessageContent(
                    message_text=s["text"]
                ),
            )
        )
        if len(results) >= 50:
            break

    if not results:
        results.append(
            InlineQueryResultArticle(
                id="help",
                title="No snippets found",
                description="Open the bot and use /add to save snippets.",
                input_message_content=InputTextMessageContent(
                    "Use /add in the bot to save snippets!"
                ),
            )
        )

    await update.inline_query.answer(results, cache_time=0)


# ── chosen_inline_result — re-apply entities (custom emoji fix) ───────────────
async def chosen_inline_result(
    update: Update, ctx: ContextTypes.DEFAULT_TYPE
) -> None:
    result = update.chosen_inline_result
    sid = result.result_id
    if sid == "help":
        return

    user_id = str(result.from_user.id)
    data = load_data()
    snippet = data.get(user_id, {}).get(sid)
    if not snippet:
        return

    raw_entities = snippet.get("entities", [])
    if not raw_entities:
        return  # No entities to apply — plain text is already correct

    entities = json_to_entities(raw_entities)
    inline_message_id = result.inline_message_id
    if not inline_message_id:
        return

    try:
        await ctx.bot.edit_message_text(
            inline_message_id=inline_message_id,
            text=snippet["text"],
            entities=entities,
        )
    except Exception as e:
        logger.warning("Could not edit inline message to apply entities: %s", e)


# ── Main ──────────────────────────────────────────────────────────────────────
def main() -> None:
    token = os.environ.get("BOT_TOKEN")
    if not token:
        raise RuntimeError("Set the BOT_TOKEN environment variable.")

    app = Application.builder().token(token).build()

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
    app.add_handler(ChosenInlineResultHandler(chosen_inline_result))

    logger.info("Bot is running…")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
