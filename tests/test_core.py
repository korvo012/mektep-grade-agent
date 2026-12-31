"""Агенттің негізгі логикасын тексеретін модульдік тесттер."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from src.bot import apply_edit_command
from src.db import QueueDB
from src.matcher import match_student, normalize_name, similarity_score
from src.mektep_adapter import build_action_plan, find_date_column
from src.models import (
    GradeBatch,
    GradeEntry,
    normalize_date_str,
    normalize_grade_type,
    normalize_grade_value,
    validate_grade,
)
from src.ocr import create_demo_batch, parse_caption_metadata, parse_text_grades


class TestModelsAndValidation(unittest.TestCase):
    def test_grade_normalization(self) -> None:
        self.assertEqual(normalize_grade_value("9"), "9")
        self.assertEqual(normalize_grade_value("14/20"), "14")
        self.assertEqual(normalize_grade_value("жж"), "ж/ж")
        self.assertEqual(normalize_grade_value("жоқ"), "ж")
        self.assertEqual(normalize_grade_value(10.0), "10")

    def test_grade_validation_fo(self) -> None:
        ok, _ = validate_grade("9", "ФО")
        self.assertTrue(ok)
        ok, _ = validate_grade("ж", "ФО")
        self.assertTrue(ok)
        ok, _ = validate_grade("11", "ФО")
        self.assertFalse(ok)
        ok, _ = validate_grade("0", "ФО")
        self.assertFalse(ok)

    def test_grade_validation_bjb(self) -> None:
        ok, _ = validate_grade("18", "БЖБ", max_points=20)
        self.assertTrue(ok)
        ok, _ = validate_grade("25", "БЖБ", max_points=20)
        self.assertFalse(ok)

    def test_date_normalization(self) -> None:
        self.assertEqual(normalize_date_str("15.12.2026"), "2026-12-15")
        self.assertEqual(normalize_date_str("2026-12-15"), "2026-12-15")
        self.assertEqual(normalize_grade_type("СОР"), "БЖБ")
        self.assertEqual(normalize_grade_type("ТЖБ"), "ТЖБ")


class TestMatcher(unittest.TestCase):
    def setUp(self) -> None:
        self.roster = [
            "Айтқалиев Нұрлан Серікұлы",
            "Әлібеков Айдос Маратұлы",
            "Болатқызы Айгерім",
            "Ержанов Диас Қайратұлы",
            "Қасымова Мәдина Бауыржанқызы",
            "Серікова Жанна Асылханқызы",
        ]

    def test_kazakh_folding(self) -> None:
        self.assertEqual(normalize_name("Әлібеков Қ."), normalize_name("Алибеков К."))

    def test_abbreviated_match(self) -> None:
        m = match_student("Алибеков А.", self.roster, threshold=0.78)
        self.assertTrue(m.confident)
        self.assertEqual(m.matched_name, "Әлібеков Айдос Маратұлы")
        self.assertEqual(m.matched_index, 1)

    def test_swapped_order_match(self) -> None:
        sc = similarity_score("Мәдина Қасымова", "Қасымова Мәдина Бауыржанқызы")
        self.assertGreaterEqual(sc, 0.80)

    def test_unknown_student_rejected(self) -> None:
        m = match_student("Иванов Петр", self.roster, threshold=0.78)
        self.assertFalse(m.confident)

    def test_ambiguous_match_flagged(self) -> None:
        roster = ["Әлібеков Айдос", "Әлібеков Айдар"]
        m = match_student("Әлібеков А.", roster, threshold=0.78)
        self.assertTrue(m.ambiguous)
        self.assertFalse(m.confident)


class TestOCRAndParser(unittest.TestCase):
    def test_caption_metadata(self) -> None:
        meta = parse_caption_metadata("7 «Ә» Математика 15.12.2026 БЖБ 20 балл")
        self.assertEqual(meta["class_name"], "7Ә")
        self.assertEqual(meta["subject"], "Математика")
        self.assertEqual(meta["lesson_date"], "2026-12-15")
        self.assertEqual(meta["grade_type"], "БЖБ")
        self.assertEqual(meta["max_points"], 20)

    def test_text_grade_list_multiline(self) -> None:
        text = (
            "7А Математика 15.12.2026 ФО\n"
            "Әлібеков Айдос - 9\n"
            "Қасымова Мәдина 10\n"
            "Ержанов Диас ж\n"
        )
        batch = parse_text_grades(text)
        self.assertEqual(batch.class_name, "7А")
        self.assertEqual(batch.subject, "Математика")
        self.assertEqual(batch.lesson_date, "2026-12-15")
        self.assertEqual(len(batch.entries), 3)
        self.assertEqual(batch.entries[2].grade, "ж")

    def test_text_grade_list_comma_separated(self) -> None:
        batch = parse_text_grades("Айдос 9, Мәдина 10, Ерлан ж/ж")
        self.assertEqual(len(batch.entries), 3)
        self.assertEqual(batch.entries[0].grade, "9")
        self.assertEqual(batch.entries[2].grade, "ж/ж")


class TestEditCommands(unittest.TestCase):
    def test_edit_grade_add_delete_meta(self) -> None:
        batch = create_demo_batch()
        ok, _ = apply_edit_command(batch, "#1 10")
        self.assertTrue(ok)
        self.assertEqual(batch.entries[0].grade, "10")

        ok, _ = apply_edit_command(batch, "+ Мұратова Әсем 8")
        self.assertTrue(ok)
        self.assertEqual(batch.entries[-1].student_name, "Мұратова Әсем")

        ok, _ = apply_edit_command(batch, "сынып 8Б")
        self.assertTrue(ok)
        self.assertEqual(batch.class_name, "8Б")

        before = len(batch.entries)
        ok, _ = apply_edit_command(batch, "өшіру #2")
        self.assertTrue(ok)
        self.assertEqual(len(batch.entries), before - 1)


class TestDateColumnAndPlan(unittest.TestCase):
    def test_find_date_column(self) -> None:
        headers = ["№", "Оқушының аты-жөні", "10.12", "12.12", "15.12", "17.12"]
        idx, label = find_date_column(headers, "2026-12-15")
        self.assertEqual(idx, 4)
        self.assertEqual(label, "15.12")

    def test_action_plan_blocks_duplicate_and_invalid(self) -> None:
        roster = ["Әлібеков Айдос Маратұлы", "Қасымова Мәдина"]
        batch = GradeBatch(
            class_name="7А",
            subject="Математика",
            lesson_date="2026-12-15",
            grade_type="ФО",
            entries=[
                GradeEntry("Әлібеков Айдос", "9"),
                GradeEntry("Алибеков А.", "8"),  # қайталанатын оқушы
                GradeEntry("Қасымова Мәдина", "15"),  # жарамсыз ФО баға
            ],
        )
        plan = build_action_plan(batch, roster, col_index=4, threshold=0.78)
        self.assertTrue(plan[0].will_apply)
        self.assertFalse(plan[1].will_apply)
        self.assertIn("қайталанатын", plan[1].reason)
        self.assertFalse(plan[2].will_apply)
        self.assertIn("жарамсыз", plan[2].reason)


class TestQueueDB(unittest.TestCase):
    def test_crud_lifecycle(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = QueueDB(Path(tmp) / "test.db")
            batch = create_demo_batch()
            bid = db.create_batch(batch)
            loaded = db.get_batch(bid)
            self.assertIsNotNone(loaded)
            assert loaded is not None
            self.assertEqual(loaded.class_name, "7А")
            self.assertEqual(len(loaded.entries), 7)

            db.set_status(bid, "applied", details="unit test")
            updated = db.get_batch(bid)
            assert updated is not None
            self.assertEqual(updated.status, "applied")

            logs = db.get_audit_logs()
            self.assertGreaterEqual(len(logs), 2)
            self.assertTrue(db.delete_batch(bid))
            self.assertIsNone(db.get_batch(bid))

    def test_claim_next_pending_fifo_and_ignores_draft(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = QueueDB(Path(tmp) / "test.db")
            draft = create_demo_batch()
            draft.status = "draft"
            db.create_batch(draft)

            first = create_demo_batch()
            first.subject = "Алгебра"
            first.status = "pending"
            id1 = db.create_batch(first)

            second = create_demo_batch()
            second.subject = "Физика"
            second.status = "pending"
            id2 = db.create_batch(second)

            c1 = db.claim_next_pending()
            assert c1 is not None
            self.assertEqual(c1.id, id1)
            self.assertEqual(c1.status, "applying")

            c2 = db.claim_next_pending()
            assert c2 is not None
            self.assertEqual(c2.id, id2)

            self.assertIsNone(db.claim_next_pending())


class TestWatcher(unittest.TestCase):
    def test_process_next_pending_success_and_notification(self) -> None:
        from src.config import Settings
        from src.mektep_adapter import ApplyReport
        from src.watcher import process_next_pending

        with tempfile.TemporaryDirectory() as tmp:
            settings = Settings(
                data_dir=Path(tmp),
                telegram_bot_token="fake-token",
                telegram_allowed_user_ids={123},
            )
            db = QueueDB(settings.db_path)
            b = create_demo_batch()
            b.status = "pending"
            b.telegram_user_id = 123
            b.telegram_chat_id = 123
            bid = db.create_batch(b)

            sent_messages: list[tuple[str, str | None]] = []

            class FakeAdapter:
                def apply_batch(self, batch, db=None, dry_run=False, **kwargs):
                    if db and batch.id is not None and not dry_run:
                        db.set_status(batch.id, "applied", details="fake")
                    return ApplyReport(
                        batch_id=batch.id,
                        profile="mock",
                        dry_run=dry_run,
                        applied_count=7,
                        saved=False,
                        screenshot_path=str(Path(tmp) / "shot.png"),
                    )

            def fake_notify(s, chat_id, text, photo_path=None, user_id=None):
                sent_messages.append((text, photo_path))
                return True

            res = process_next_pending(
                settings=settings,
                db=db,
                profile_name="mock",
                adapter_factory=lambda s, p, h: FakeAdapter(),
                notifier=fake_notify,
            )
            self.assertIsNotNone(res)
            updated = db.get_batch(bid)
            assert updated is not None
            self.assertEqual(updated.status, "applied")
            self.assertEqual(len(sent_messages), 2)
            self.assertIn("бастады", sent_messages[0][0])
            self.assertIn("Орындалды: 7", sent_messages[1][0])
            self.assertTrue(sent_messages[1][1].endswith("shot.png"))

    def test_process_next_pending_error_marks_failed(self) -> None:
        from src.config import Settings
        from src.watcher import process_next_pending

        with tempfile.TemporaryDirectory() as tmp:
            settings = Settings(data_dir=Path(tmp))
            db = QueueDB(settings.db_path)
            b = create_demo_batch()
            b.status = "pending"
            bid = db.create_batch(b)

            class BoomAdapter:
                def apply_batch(self, *args, **kwargs):
                    raise RuntimeError("кесте табылмады")

            errors: list[str] = []

            def fake_notify(s, chat_id, text, photo_path=None, user_id=None):
                errors.append(text)
                return True

            res = process_next_pending(
                settings=settings,
                db=db,
                profile_name="mock",
                adapter_factory=lambda s, p, h: BoomAdapter(),
                notifier=fake_notify,
            )
            self.assertIsNone(res)
            updated = db.get_batch(bid)
            assert updated is not None
            self.assertEqual(updated.status, "failed")
            self.assertTrue(any("қате" in m.lower() for m in errors))

    def test_process_next_pending_dry_run_restores_pending(self) -> None:
        from src.config import Settings
        from src.mektep_adapter import ApplyReport
        from src.watcher import process_next_pending

        with tempfile.TemporaryDirectory() as tmp:
            settings = Settings(data_dir=Path(tmp))
            db = QueueDB(settings.db_path)
            b = create_demo_batch()
            b.status = "pending"
            bid = db.create_batch(b)

            class DryAdapter:
                def apply_batch(self, batch, dry_run=False, **kwargs):
                    return ApplyReport(batch_id=batch.id, profile="mock", dry_run=dry_run, applied_count=7)

            res = process_next_pending(
                settings=settings,
                db=db,
                profile_name="mock",
                dry_run=True,
                adapter_factory=lambda s, p, h: DryAdapter(),
                notifier=lambda *a, **kw: True,
            )
            self.assertIsNotNone(res)
            updated = db.get_batch(bid)
            assert updated is not None
            self.assertEqual(updated.status, "pending")


if __name__ == "__main__":
    unittest.main()
