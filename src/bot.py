"""Телефоннан фото/мәтін қабылдайтын Telegram-бот."""

from __future__ import annotations

import logging
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from .config import Settings
from .db import QueueDB
from .models import (
    GradeBatch,
    GradeEntry,
    normalize_date_str,
    normalize_grade_type,
    normalize_grade_value,
    validate_grade,
)
from .ocr import analyze_grade_photo, parse_text_grades

logger = logging.getLogger(__name__)

HELP_TEXT_KK = """
👋 Сәлем! Мен <b>Mektep.edu.kz</b> журналына баға дайындайтын көмекші ботпын.

<b>Қалай қолдануға болады:</b>
1. <b>Фото жіберу</b> — дәптер, жазбаша жұмыс немесе қағаз журнал фотосын жіберіңіз.
   Сипаттамасына (caption) жазсаңыз тіпті дәл болады:
   <code>7А Математика 15.12 ФО</code>
2. <b>Мәтінмен жіберу</b>:
   <code>7А Математика 15.12 ФО
Әлібеков Айдос 9
Қасымова Мәдина 10
Ержанов Диас ж</code>
3. Бот таныған кестені көрсетеді → тексеріп, қажет болса түзетесіз → <b>«✅ Кезекке қосу»</b> басасыз.
4. Компьютердегі панельден (<code>python3 main.py web</code>) немесе терминалдан (<code>python3 main.py apply</code>) соңғы рет растап, Mektep.edu.kz журналына толтырасыз.

<b>Түзету командалары (жоба сатысында):</b>
• <code>#3 8</code> — 3-ші оқушының бағасын 8-ге ауыстыру
• <code>+ Мұратов Әли 9</code> — жаңа оқушы қосу
• <code>өшіру #3</code> — 3-ші жолды өшіру
• <code>сынып 7Ә</code>, <code>пән Алгебра</code>, <code>күні 16.12</code>, <code>түрі БЖБ</code>

<b>Командалар:</b>
/status — кезектегі пакеттер
/help — нұсқаулық
""".strip()


def apply_edit_command(batch: GradeBatch, text: str) -> tuple[bool, str]:
    """Жоба (draft) пакетіне мұғалімнің жылдам түзетуін қолданады."""
    raw = (text or "").strip()
    if not raw:
        return False, "Бос команда"

    # #3 8 немесе 3) 8
    m_grade = re.fullmatch(r"#?(\d{1,3})[).:\s]+(\S+)", raw)
    if m_grade:
        idx = int(m_grade.group(1))
        if not (1 <= idx <= len(batch.entries)):
            return False, f"#{idx} нөмірлі оқушы жоқ (1..{len(batch.entries)})"
        new_grade = normalize_grade_value(m_grade.group(2))
        batch.entries[idx - 1].grade = new_grade
        batch.entries[idx - 1].confidence = 1.0
        batch.entries[idx - 1].note = "қолмен түзетілді"
        ok, msg = validate_grade(new_grade, batch.grade_type, batch.max_points)
        extra = f" ⚠️ ({msg})" if not ok else ""
        return True, f"#{idx} {batch.entries[idx - 1].student_name} → {new_grade}{extra}"

    # өшіру #3 / удалить 3
    m_del = re.fullmatch(r"(?:өшіру|оширу|удалить|del|remove)\s+#?(\d{1,3})", raw, flags=re.IGNORECASE)
    if m_del:
        idx = int(m_del.group(1))
        if not (1 <= idx <= len(batch.entries)):
            return False, f"#{idx} нөмірлі оқушы жоқ"
        removed = batch.entries.pop(idx - 1)
        return True, f"Өшірілді: {removed.student_name}"

    # + Аты-жөні 9 / қосу Аты-жөні 9
    m_add = re.fullmatch(
        r"(?:\+|қосу|косу|add)\s+(.+?)\s+(\S+)",
        raw,
        flags=re.IGNORECASE,
    )
    if m_add:
        name = m_add.group(1).strip()
        grade = normalize_grade_value(m_add.group(2))
        batch.entries.append(GradeEntry(student_name=name, grade=grade, confidence=1.0, note="қолмен қосылды"))
        return True, f"Қосылды: {name} → {grade}"

    # Метадеректер
    m_meta = re.fullmatch(r"(сынып|пән|пан|күні|куни|түрі|тури|макс)\s*[:=]?\s+(.+)", raw, flags=re.IGNORECASE)
    if m_meta:
        key = m_meta.group(1).lower()
        val = m_meta.group(2).strip()
        if key == "сынып":
            batch.class_name = val
            return True, f"Сынып жаңартылды: {val}"
        if key in ("пән", "пан"):
            batch.subject = val
            return True, f"Пән жаңартылды: {val}"
        if key in ("күні", "куни"):
            batch.lesson_date = normalize_date_str(val)
            return True, f"Күні жаңартылды: {batch.lesson_date}"
        if key in ("түрі", "тури"):
            batch.grade_type = normalize_grade_type(val)
            return True, f"Баға түрі жаңартылды: {batch.grade_type}"
        if key == "макс" and val.isdigit():
            batch.max_points = int(val)
            return True, f"Макс. балл жаңартылды: {batch.max_points}"

    return False, "Түзету форматы танылмады (мысалы: #3 8, сынып 7Ә, өшіру #2, + Аты 9)"


def _is_authorized(user_id: int | None, settings: Settings) -> bool:
    if user_id is None:
        return False
    # Қауіпсіздік: allowlist бос болса ешкімге рұқсат бермейміз
    if not settings.telegram_allowed_user_ids:
        return False
    return user_id in settings.telegram_allowed_user_ids


def run_telegram_bot(settings: Settings) -> None:
    """Telegram-ботты polling режимінде іске қосады."""
    if not settings.telegram_bot_token:
        raise RuntimeError(
            "TELEGRAM_BOT_TOKEN орнатылмаған! .env файлына @BotFather берген токенді жазыңыз."
        )
    if not settings.telegram_allowed_user_ids:
        logger.warning(
            "TELEGRAM_ALLOWED_USER_IDS бос! Қауіпсіздік үшін барлық сұраулар бұғатталады. "
            ".env файлына өз Telegram ID-іңізді жазыңыз."
        )

    try:
        from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update  # type: ignore
        from telegram.constants import ParseMode  # type: ignore
        from telegram.ext import (  # type: ignore
            ApplicationBuilder,
            CallbackQueryHandler,
            CommandHandler,
            ContextTypes,
            MessageHandler,
            filters,
        )
    except ImportError as exc:
        raise RuntimeError(
            "python-telegram-bot орнатылмаған. Іске қосыңыз: pip install python-telegram-bot"
        ) from exc

    db = QueueDB(settings.db_path)
    active_drafts: dict[int, int] = {}  # user_id -> batch_id

    def build_keyboard(batch_id: int) -> InlineKeyboardMarkup:
        return InlineKeyboardMarkup(
            [
                [
                    InlineKeyboardButton("✅ Кезекке қосу", callback_data=f"approve:{batch_id}"),
                    InlineKeyboardButton("❌ Болдырмау", callback_data=f"cancel:{batch_id}"),
                ],
                [
                    InlineKeyboardButton("✏️ Түзету нұсқаулығы", callback_data=f"edithelp:{batch_id}"),
                ],
            ]
        )

    async def guard(update: Update) -> bool:
        uid = update.effective_user.id if update.effective_user else None
        if not _is_authorized(uid, settings):
            msg = update.effective_message
            if msg:
                await msg.reply_text(
                    f"⛔ Қолжетімділік шектелген.\nСіздің Telegram ID: <code>{uid}</code>\n"
                    "Оны .env файлындағы TELEGRAM_ALLOWED_USER_IDS өрісіне қосыңыз.",
                    parse_mode=ParseMode.HTML,
                )
            return False
        return True

    async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not await guard(update):
            return
        await update.effective_message.reply_text(HELP_TEXT_KK, parse_mode=ParseMode.HTML)

    async def cmd_status(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not await guard(update):
            return
        batches = db.list_batches(limit=10)
        if not batches:
            await update.effective_message.reply_text("Кезек бос. Фото немесе баға тізімін жіберіңіз.")
            return
        icons = {
            "draft": "📝",
            "pending": "⏳",
            "applying": "🔄",
            "applied": "✅",
            "partial": "⚠️",
            "failed": "❌",
            "cancelled": "🚫",
        }
        lines = ["📊 <b>Соңғы пакеттер:</b>"]
        for b in batches:
            icon = icons.get(b.status, "•")
            lines.append(
                f"{icon} #{b.id} | {b.class_name or '—'} {b.subject or '—'} | "
                f"{b.lesson_date or '—'} | {len(b.entries)} оқушы | <i>{b.status}</i>"
            )
        await update.effective_message.reply_text("\n".join(lines), parse_mode=ParseMode.HTML)

    async def handle_photo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not await guard(update):
            return
        msg = update.effective_message
        user = update.effective_user
        photo = msg.photo[-1]
        status_msg = await msg.reply_text("🔍 Фото жүктеліп, ЖИ арқылы танылуда...")

        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        local_path: Path = settings.photos_dir / f"tg_{user.id}_{stamp}.jpg"
        tg_file = await context.bot.get_file(photo.file_id)
        await tg_file.download_to_drive(custom_path=str(local_path))

        try:
            batch = analyze_grade_photo(
                image_path=local_path,
                caption=msg.caption,
                api_key=settings.gemini_api_key,
                model_name=settings.gemini_model,
            )
        except Exception as exc:
            logger.exception("OCR error")
            await status_msg.edit_text(f"❌ Фотоны тану кезінде қате шықты:\n{exc}")
            return

        if not batch.entries:
            await status_msg.edit_text(
                "⚠️ Фотодан бағалар танылмады. Жарығырақ, анығырақ фото жіберіңіз немесе "
                "бағаларды мәтінмен жазыңыз."
            )
            return

        batch.telegram_user_id = user.id
        batch.telegram_chat_id = msg.chat_id
        batch.status = "draft"
        batch_id = db.create_batch(batch)
        batch.id = batch_id
        active_drafts[user.id] = batch_id

        await status_msg.edit_text(
            batch.format_summary_kk(),
            reply_markup=build_keyboard(batch_id),
        )

    async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not await guard(update):
            return
        msg = update.effective_message
        user = update.effective_user
        text = (msg.text or "").strip()
        if not text:
            return

        # Егер ашық draft болса, алдымен түзету командасы ма екенін тексереміз
        draft_id = active_drafts.get(user.id)
        if draft_id is not None:
            draft = db.get_batch(draft_id)
            if draft and draft.status == "draft":
                changed, reply = apply_edit_command(draft, text)
                if changed:
                    db.update_batch(draft)
                    await msg.reply_text(
                        f"✏️ {reply}\n\n{draft.format_summary_kk()}",
                        reply_markup=build_keyboard(draft.id),
                    )
                    return

        # Әйтпесе жаңа бағалар тізімі ретінде парс жасаймыз
        batch = parse_text_grades(text)
        if not batch.entries:
            await msg.reply_text(
                "Тізім танылмады. Мысалы былай жіберіңіз:\n"
                "<code>7А Математика 15.12 ФО\nӘлібеков Айдос 9\nҚасымова Мәдина 10</code>",
                parse_mode=ParseMode.HTML,
            )
            return

        batch.telegram_user_id = user.id
        batch.telegram_chat_id = msg.chat_id
        batch.status = "draft"
        batch_id = db.create_batch(batch)
        batch.id = batch_id
        active_drafts[user.id] = batch_id

        await msg.reply_text(
            batch.format_summary_kk(),
            reply_markup=build_keyboard(batch_id),
        )

    async def handle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        query = update.callback_query
        if not await guard(update):
            await query.answer("Қолжетімділік жоқ", show_alert=True)
            return
        await query.answer()

        data = query.data or ""
        if ":" not in data:
            return
        action, id_str = data.split(":", 1)
        if not id_str.isdigit():
            return
        batch_id = int(id_str)
        batch = db.get_batch(batch_id)
        if not batch:
            await query.edit_message_text(f"⚠️ #{batch_id} пакеті табылмады.")
            return

        user_id = update.effective_user.id
        if action == "approve":
            if batch.status not in ("draft", "cancelled"):
                await query.edit_message_text(f"ℹ️ #{batch_id} пакеті бұрыннан «{batch.status}» күйінде.")
                return
            db.set_status(batch_id, "pending", details=f"approved_in_telegram by {user_id}")
            if active_drafts.get(user_id) == batch_id:
                active_drafts.pop(user_id, None)
            await query.edit_message_text(
                f"✅ #{batch_id} пакеті кезекке қосылды!\n"
                f"Сынып: {batch.class_name or '—'} | Пән: {batch.subject or '—'} | Күні: {batch.lesson_date or '—'}\n"
                f"Оқушы саны: {len(batch.entries)}\n\n"
                "👀 Егер компьютерде <code>watch</code> режимі қосулы болса, агент қазір өзі браузерде толтыруды бастайды.\n"
                "Әйтпесе компьютерден іске қосыңыз:\n"
                "• Авто-бақылау: python3 main.py watch\n"
                "• Веб-панель: python3 main.py web\n"
                "• Терминал: python3 main.py apply",
                parse_mode=ParseMode.HTML,
            )
        elif action == "cancel":
            db.set_status(batch_id, "cancelled", details=f"cancelled_in_telegram by {user_id}")
            if active_drafts.get(user_id) == batch_id:
                active_drafts.pop(user_id, None)
            await query.edit_message_text(f"🚫 #{batch_id} пакеті болдырылмады.")
        elif action == "edithelp":
            active_drafts[user_id] = batch_id
            await query.message.reply_text(
                f"✏️ <b>#{batch_id} пакетін түзету мысалдары:</b>\n"
                "• <code>#2 10</code> — 2-ші оқушының бағасын 10 ету\n"
                "• <code>+ Жаңа Оқушы 9</code> — оқушы қосу\n"
                "• <code>өшіру #3</code> — 3-ші жолды өшіру\n"
                "• <code>сынып 7Ә</code>\n"
                "• <code>пән Алгебра</code>\n"
                "• <code>күні 16.12</code>\n"
                "• <code>түрі БЖБ</code>",
                parse_mode=ParseMode.HTML,
            )

    app = ApplicationBuilder().token(settings.telegram_bot_token).build()
    app.add_handler(CommandHandler(["start", "help"], cmd_start))
    app.add_handler(CommandHandler("status", cmd_status))
    app.add_handler(MessageHandler(filters.PHOTO, handle_photo))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))
    app.add_handler(CallbackQueryHandler(handle_callback))

    logger.info("Telegram-бот іске қосылды (polling)...")
    app.run_polling(drop_pending_updates=True)
