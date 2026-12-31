"""Кезекті үздіксіз бақылап, Telegram-нан расталған пакеттерді автоматты бастайтын watch режимі."""

from __future__ import annotations

import json
import logging
import mimetypes
import threading
import urllib.request
import uuid
from pathlib import Path
from typing import Callable

from .config import Settings
from .db import QueueDB
from .mektep_adapter import ApplyReport, MektepJournalAdapter
from .models import GradeBatch

logger = logging.getLogger(__name__)

# Бір мезгілде екі Chromium процесі бір browser_profile қалтасын ашпауы үшін ортақ құлып
BROWSER_PROFILE_LOCK = threading.Lock()


def _is_chat_allowed(settings: Settings, chat_id: int | None, user_id: int | None) -> bool:
    if chat_id is None:
        return False
    if not settings.telegram_allowed_user_ids:
        return False
    if user_id is not None and user_id in settings.telegram_allowed_user_ids:
        return True
    return chat_id in settings.telegram_allowed_user_ids


def send_telegram_notification(
    settings: Settings,
    chat_id: int | None,
    text: str,
    photo_path: str | None = None,
    user_id: int | None = None,
) -> bool:
    """Telegram Bot API арқылы нәтижені (және скриншотты) мұғалімге қайтарады."""
    token = settings.telegram_bot_token
    if not token or not _is_chat_allowed(settings, chat_id, user_id):
        return False

    base_url = f"https://api.telegram.org/bot{token}"
    try:
        img = Path(photo_path) if photo_path else None
        if img and img.exists():
            boundary = f"----MektepAgent{uuid.uuid4().hex}"
            mime, _ = mimetypes.guess_type(str(img))
            mime = mime or "image/png"
            parts: list[bytes] = []

            def _add_field(name: str, value: str) -> None:
                parts.append(
                    (
                        f"--{boundary}\r\n"
                        f'Content-Disposition: form-data; name="{name}"\r\n\r\n'
                        f"{value}\r\n"
                    ).encode("utf-8")
                )

            _add_field("chat_id", str(chat_id))
            _add_field("caption", text[:1020])
            file_bytes = img.read_bytes()
            parts.append(
                (
                    f"--{boundary}\r\n"
                    f'Content-Disposition: form-data; name="photo"; filename="{img.name}"\r\n'
                    f"Content-Type: {mime}\r\n\r\n"
                ).encode("utf-8")
                + file_bytes
                + b"\r\n"
            )
            parts.append(f"--{boundary}--\r\n".encode("utf-8"))
            body = b"".join(parts)
            req = urllib.request.Request(
                f"{base_url}/sendPhoto",
                data=body,
                headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
                method="POST",
            )
        else:
            payload = json.dumps({"chat_id": chat_id, "text": text}).encode("utf-8")
            req = urllib.request.Request(
                f"{base_url}/sendMessage",
                data=payload,
                headers={"Content-Type": "application/json"},
                method="POST",
            )

        with urllib.request.urlopen(req, timeout=15) as resp:
            return 200 <= resp.status < 300
    except Exception:
        # Токен URL ішінде болғандықтан, толық traceback/URL-ды емес, қысқа хабарды ғана жазамыз
        logger.warning("Telegram хабарламасын жіберу сәтсіз аяқталды (chat_id=%s).", chat_id)
        return False


def format_report_kk(batch: GradeBatch, report: ApplyReport) -> str:
    """Watch режиміндегі нәтиже хабарламасын қазақша құрастырады."""
    if report.cancelled_by_user:
        return f"⏸ #{batch.id} пакеті компьютерде расталмады — қайта кезекте (pending)."

    mode = "DRY-RUN (тек тексеру)" if report.dry_run else "ТОЛТЫРЫЛДЫ"
    save_txt = (
        "«Сақтау» батырмасы басылды ✅"
        if report.saved
        else ("тек тексеру режимі" if report.dry_run else "өзіңіз тексеріп «Сақтау» басыңыз 💾")
    )
    lines = [
        f"🤖 Watch-агент есебі — #{batch.id} ({mode})",
        f"🏫 {batch.class_name or '—'} | 📚 {batch.subject or '—'} | 📅 {batch.lesson_date or '—'}",
        f"✅ Орындалды: {report.applied_count} | ⏭ Өткізілді: {report.skipped_count} | ❌ Қате: {report.error_count}",
        f"💾 Сақтау күйі: {save_txt}",
    ]
    skipped = [a for a in report.actions if not a.will_apply or a.result_status in ("skipped", "error")]
    if skipped:
        lines.append("")
        lines.append("⚠️ Өткізілген / қате болғандар:")
        for act in skipped[:8]:
            lines.append(f"• {act.ocr_name} ({act.grade}): {act.reason}")
        if len(skipped) > 8:
            lines.append(f"... тағы {len(skipped) - 8}")
    return "\n".join(lines)


Notifier = Callable[[Settings, int | None, str, str | None, int | None], bool]
AdapterFactory = Callable[[Settings, str, bool], MektepJournalAdapter]


def process_next_pending(
    settings: Settings,
    db: QueueDB,
    profile_name: str | None = None,
    dry_run: bool = False,
    auto_save: bool = False,
    interactive: bool = False,
    require_confirm: bool = False,
    headless: bool = False,
    adapter_factory: AdapterFactory | None = None,
    notifier: Notifier | None = None,
) -> tuple[GradeBatch, ApplyReport] | None:
    """Кезектегі бір pending пакетті алып орындайды. Пакет жоқ болса None қайтарады."""
    if not BROWSER_PROFILE_LOCK.acquire(blocking=False):
        logger.debug("Браузер профилі бос емес, келесі циклді күтеміз.")
        return None

    batch: GradeBatch | None = None
    notify = notifier or send_telegram_notification
    make_adapter = adapter_factory or (
        lambda s, prof, hl: MektepJournalAdapter(s, profile_name=prof, headless=hl)
    )
    chosen_profile = profile_name or settings.mektep_profile

    try:
        batch = db.claim_next_pending(details=f"watch profile={chosen_profile}")
        if batch is None:
            return None

        logger.info(
            "👀 Жаңа пакет табылды: #%s (%s %s %s, %s оқушы)",
            batch.id,
            batch.class_name or "—",
            batch.subject or "—",
            batch.lesson_date or "—",
            len(batch.entries),
        )
        notify(
            settings,
            batch.telegram_chat_id,
            f"🚀 #{batch.id} пакетін компьютердегі агент бастады ({batch.class_name or '—'} {batch.subject or '—'})...",
            None,
            batch.telegram_user_id,
        )

        adapter = make_adapter(settings, chosen_profile, headless)
        report = adapter.apply_batch(
            batch,
            db=db,
            dry_run=dry_run,
            auto_save=auto_save,
            interactive=interactive,
            require_confirm=require_confirm,
        )

        # Dry-run болса да пакет applying күйінде қалып қоймасын
        if dry_run and batch.id is not None and not report.cancelled_by_user:
            db.set_status(batch.id, "pending", details="watch dry-run completed")

        summary = format_report_kk(batch, report)
        print("\n" + summary + "\n")
        notify(
            settings,
            batch.telegram_chat_id,
            summary,
            report.screenshot_path or None,
            batch.telegram_user_id,
        )
        return batch, report
    except Exception as exc:
        logger.exception("Watch режимінде қате шықты")
        if batch is not None and batch.id is not None:
            db.set_status(batch.id, "failed", details=f"watch error: {exc}")
            notify(
                settings,
                batch.telegram_chat_id,
                f"❌ #{batch.id} пакетін орындау кезінде қате шықты:\n{exc}",
                None,
                batch.telegram_user_id,
            )
        return None
    finally:
        BROWSER_PROFILE_LOCK.release()


def run_watcher(
    settings: Settings,
    profile_name: str | None = None,
    dry_run: bool = False,
    auto_save: bool = False,
    confirm: bool = False,
    headless: bool = False,
    interval_seconds: float | None = None,
    once: bool = False,
    stop_event: threading.Event | None = None,
) -> None:
    """data/queue.db кезегін үздіксіз бақылайтын негізгі цикл."""
    db = QueueDB(settings.db_path)
    interval = interval_seconds if interval_seconds is not None else settings.watch_interval_seconds
    interval = max(1.0, float(interval))
    chosen_profile = profile_name or settings.mektep_profile
    stopper = stop_event or threading.Event()

    print(
        f"👀 Watch режимі іске қосылды! "
        f"(профиль={chosen_profile}, аралық={interval:.1f}с, "
        f"dry_run={dry_run}, auto_save={auto_save}, confirm={confirm})"
    )
    print("Telegram-да «✅ Кезекке қосу» басқан сәтте агент өзі бастайды. Тоқтату: Ctrl+C")

    try:
        while not stopper.is_set():
            result = process_next_pending(
                settings=settings,
                db=db,
                profile_name=chosen_profile,
                dry_run=dry_run,
                auto_save=auto_save,
                interactive=confirm,
                require_confirm=confirm,
                headless=headless,
            )
            if once and result is not None:
                return
            stopper.wait(interval)
    except KeyboardInterrupt:
        print("\nWatch режимі тоқтатылды.")
