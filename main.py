#!/usr/bin/env python3
"""Mektep.edu.kz электронды журналына баға енгізу агентінің басқару CLI-і."""

from __future__ import annotations

import argparse
import logging
import sys
import threading

from src.calibrate import run_calibration
from src.config import load_settings
from src.dashboard import run_dashboard
from src.db import QueueDB
from src.mektep_adapter import MektepJournalAdapter
from src.ocr import create_demo_batch


def cmd_status() -> None:
    settings = load_settings()
    db = QueueDB(settings.db_path)
    batches = db.list_batches(limit=20)
    if not batches:
        print("Кезек бос. Демо жасау үшін: python3 main.py demo")
        return
    print(f"{'ID':<5} {'Күйі':<11} {'Сынып':<7} {'Пән':<18} {'Күні':<12} {'Түрі':<5} {'Саны'}")
    print("-" * 70)
    for b in batches:
        print(
            f"#{b.id:<4} {b.status:<11} {(b.class_name or '—'):<7} "
            f"{(b.subject or '—')[:17]:<18} {(b.lesson_date or '—'):<12} {b.grade_type:<5} {len(b.entries)}"
        )


def cmd_apply(args: argparse.Namespace) -> None:
    settings = load_settings()
    db = QueueDB(settings.db_path)

    if args.batch_id is not None:
        batch = db.get_batch(args.batch_id)
        if not batch:
            print(f"❌ #{args.batch_id} пакеті табылмады.", file=sys.stderr)
            sys.exit(1)
    else:
        pending = db.list_batches(statuses=["pending", "draft"], limit=1)
        if not pending:
            print("Кезекте орындалмаған пакет жоқ. Демо жасау: python3 main.py demo")
            return
        batch = pending[0]

    profile = "mock" if args.mock else (args.profile or settings.mektep_profile)
    dry_run = bool(args.dry_run or settings.dry_run)
    auto_save = bool(args.auto_save or settings.auto_save)

    adapter = MektepJournalAdapter(settings, profile_name=profile, headless=args.headless)
    report = adapter.apply_batch(
        batch,
        db=db,
        dry_run=dry_run,
        auto_save=auto_save,
        interactive=not args.yes,
        require_confirm=not args.yes,
    )
    print(
        f"\nҚорытынды: орындалды={report.applied_count}, "
        f"өткізілді={report.skipped_count}, қате={report.error_count}, "
        f"сақталды={report.saved}"
    )
    if report.screenshot_path:
        print(f"Скриншот: {report.screenshot_path}")


def cmd_demo(args: argparse.Namespace) -> None:
    settings = load_settings()
    db = QueueDB(settings.db_path)
    demo = create_demo_batch()
    bid = db.create_batch(demo)
    demo.id = bid
    print(f"✅ Демо-пакет #{bid} жасалды:")
    print(demo.format_summary_kk())
    if args.run:
        adapter = MektepJournalAdapter(settings, profile_name="mock", headless=args.headless)
        report = adapter.apply_batch(
            demo,
            db=db,
            dry_run=args.dry_run,
            auto_save=args.auto_save,
            interactive=not args.yes,
            require_confirm=not args.yes,
        )
        print(
            f"\nMock-журнал қорытындысы: орындалды={report.applied_count}, "
            f"өткізілді={report.skipped_count}, қате={report.error_count}"
        )


def cmd_run_all() -> None:
    settings = load_settings()
    from src.bot import run_telegram_bot

    web_thread = threading.Thread(target=run_dashboard, args=(settings,), daemon=True)
    web_thread.start()
    run_telegram_bot(settings)


def cmd_watch(args: argparse.Namespace) -> None:
    settings = load_settings()
    from src.watcher import run_watcher

    profile = "mock" if args.mock else (args.profile or settings.mektep_profile)
    dry_run = bool(args.dry_run or settings.dry_run)
    auto_save = bool(args.auto_save or settings.auto_save)
    interval = args.interval if args.interval is not None else settings.watch_interval_seconds

    watch_kwargs = {
        "settings": settings,
        "profile_name": profile,
        "dry_run": dry_run,
        "auto_save": auto_save,
        "confirm": bool(args.confirm),
        "headless": bool(args.headless),
        "interval_seconds": interval,
        "once": bool(args.once),
    }

    if args.no_bot or args.once:
        if not args.no_web and not args.once:
            threading.Thread(target=run_dashboard, args=(settings,), daemon=True).start()
        run_watcher(**watch_kwargs)
        return

    from src.bot import run_telegram_bot

    stop_event = threading.Event()
    if not args.no_web:
        threading.Thread(target=run_dashboard, args=(settings,), daemon=True).start()
    watch_thread = threading.Thread(
        target=run_watcher,
        kwargs={**watch_kwargs, "stop_event": stop_event},
        daemon=True,
    )
    watch_thread.start()
    try:
        run_telegram_bot(settings)
    finally:
        stop_event.set()
        watch_thread.join(timeout=3.0)


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    parser = argparse.ArgumentParser(
        prog="mektep-grade-agent",
        description="Mektep.edu.kz электронды журналына баға енгізетін Telegram-бот + локалды агент",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("bot", help="Telegram-ботты іске қосу")
    sub.add_parser("web", help="Локалды веб-панельді ашу (http://127.0.0.1:8765)")
    sub.add_parser("run", help="Telegram-бот пен веб-панельді бірге іске қосу")
    sub.add_parser("status", help="Кезектегі пакеттерді көру")
    sub.add_parser("calibrate", help="mektep.edu.kz кесте селекторларын калибрлеу")

    p_watch = sub.add_parser("watch", help="Telegram-нан расталған пакеттерді автоматты бақылап толтыру")
    p_watch.add_argument("--profile", choices=["mektep", "mock"], default=None, help="Селектор профилі")
    p_watch.add_argument("--mock", action="store_true", help="Жергілікті демо-журналда тексеру")
    p_watch.add_argument("--dry-run", action="store_true", help="Тек салыстыру, ұяшыққа жазбау")
    p_watch.add_argument("--auto-save", action="store_true", help="«Сақтау» батырмасын автоматты басу")
    p_watch.add_argument("--confirm", action="store_true", help="Әр пакет алдында терминалда қайта сұрау")
    p_watch.add_argument("--headless", action="store_true", help="Браузер терезесінсіз іске қосу")
    p_watch.add_argument("--interval", type=float, default=None, help="Тексеру аралығы (секунд)")
    p_watch.add_argument("--once", action="store_true", help="Бір пакетті өңдеп аяқтау")
    p_watch.add_argument("--no-bot", action="store_true", help="Telegram-ботты іске қоспай тек кезекті бақылау")
    p_watch.add_argument("--no-web", action="store_true", help="Веб-панельді іске қоспау")

    p_apply = sub.add_parser("apply", help="Кезектегі баға пакетін браузерде толтыру")
    p_apply.add_argument("--batch-id", type=int, default=None, help="Пакет нөмірі")
    p_apply.add_argument("--profile", choices=["mektep", "mock"], default=None, help="Селектор профилі")
    p_apply.add_argument("--mock", action="store_true", help="Жергілікті демо-журналда тексеру")
    p_apply.add_argument("--dry-run", action="store_true", help="Тек салыстыру, ұяшыққа жазбау")
    p_apply.add_argument("--auto-save", action="store_true", help="«Сақтау» батырмасын автоматты басу")
    p_apply.add_argument("--headless", action="store_true", help="Браузер терезесінсіз іске қосу")
    p_apply.add_argument("--yes", action="store_true", help="Терминалда растау сұрамау (тек тест үшін)")

    p_demo = sub.add_parser("demo", help="Қазақша демо-пакет жасау (және mock журналда сынау)")
    p_demo.add_argument("--run", action="store_true", help="Жасап болған соң mock-журналда бірден орындау")
    p_demo.add_argument("--dry-run", action="store_true")
    p_demo.add_argument("--auto-save", action="store_true")
    p_demo.add_argument("--headless", action="store_true")
    p_demo.add_argument("--yes", action="store_true")

    args = parser.parse_args()
    if args.command == "bot":
        from src.bot import run_telegram_bot

        run_telegram_bot(load_settings())
    elif args.command == "web":
        run_dashboard(load_settings())
    elif args.command == "run":
        cmd_run_all()
    elif args.command == "watch":
        cmd_watch(args)
    elif args.command == "status":
        cmd_status()
    elif args.command == "calibrate":
        run_calibration(load_settings())
    elif args.command == "apply":
        cmd_apply(args)
    elif args.command == "demo":
        cmd_demo(args)


if __name__ == "__main__":
    main()
