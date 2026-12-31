"""SQLite негізіндегі кезек және аудит журналы."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .models import GradeBatch, GradeEntry, normalize_date_str, normalize_grade_type


def _now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


class QueueDB:
    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    def init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS batches (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    class_name TEXT NOT NULL DEFAULT '',
                    subject TEXT NOT NULL DEFAULT '',
                    lesson_date TEXT NOT NULL DEFAULT '',
                    grade_type TEXT NOT NULL DEFAULT 'ФО',
                    max_points INTEGER,
                    source TEXT NOT NULL DEFAULT 'ocr',
                    photo_path TEXT NOT NULL DEFAULT '',
                    telegram_user_id INTEGER,
                    telegram_chat_id INTEGER,
                    status TEXT NOT NULL DEFAULT 'draft',
                    warnings_json TEXT NOT NULL DEFAULT '[]',
                    notes TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS grade_entries (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    batch_id INTEGER NOT NULL,
                    row_index INTEGER NOT NULL,
                    student_name TEXT NOT NULL,
                    grade TEXT NOT NULL,
                    confidence REAL NOT NULL DEFAULT 0.9,
                    note TEXT NOT NULL DEFAULT '',
                    matched_student TEXT NOT NULL DEFAULT '',
                    match_score REAL NOT NULL DEFAULT 0.0,
                    status TEXT NOT NULL DEFAULT 'pending',
                    FOREIGN KEY (batch_id) REFERENCES batches(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS audit_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    batch_id INTEGER,
                    action TEXT NOT NULL,
                    details TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (batch_id) REFERENCES batches(id) ON DELETE SET NULL
                );
                """
            )

    def create_batch(self, batch: GradeBatch) -> int:
        now = _now_iso()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO batches (
                    class_name, subject, lesson_date, grade_type, max_points,
                    source, photo_path, telegram_user_id, telegram_chat_id,
                    status, warnings_json, notes, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    batch.class_name.strip(),
                    batch.subject.strip(),
                    normalize_date_str(batch.lesson_date),
                    normalize_grade_type(batch.grade_type),
                    batch.max_points,
                    batch.source,
                    batch.photo_path,
                    batch.telegram_user_id,
                    batch.telegram_chat_id,
                    batch.status,
                    json.dumps(batch.warnings, ensure_ascii=False),
                    batch.notes,
                    now,
                    now,
                ),
            )
            batch_id = int(cur.lastrowid)
            self._replace_entries(conn, batch_id, batch.entries)
            conn.execute(
                "INSERT INTO audit_logs (batch_id, action, details, created_at) VALUES (?, ?, ?, ?)",
                (
                    batch_id,
                    "created",
                    f"source={batch.source}, entries={len(batch.entries)}, status={batch.status}",
                    now,
                ),
            )
            return batch_id

    def _replace_entries(self, conn: sqlite3.Connection, batch_id: int, entries: list[GradeEntry]) -> None:
        conn.execute("DELETE FROM grade_entries WHERE batch_id = ?", (batch_id,))
        for idx, entry in enumerate(entries, start=1):
            conn.execute(
                """
                INSERT INTO grade_entries (
                    batch_id, row_index, student_name, grade, confidence,
                    note, matched_student, match_score, status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    batch_id,
                    idx,
                    entry.student_name.strip(),
                    entry.grade.strip(),
                    float(entry.confidence),
                    entry.note.strip(),
                    entry.matched_student.strip(),
                    float(entry.match_score),
                    entry.status,
                ),
            )

    def update_batch(self, batch: GradeBatch) -> None:
        if batch.id is None:
            raise ValueError("batch.id бос болмауы керек")
        now = _now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE batches SET
                    class_name = ?,
                    subject = ?,
                    lesson_date = ?,
                    grade_type = ?,
                    max_points = ?,
                    status = ?,
                    warnings_json = ?,
                    notes = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (
                    batch.class_name.strip(),
                    batch.subject.strip(),
                    normalize_date_str(batch.lesson_date),
                    normalize_grade_type(batch.grade_type),
                    batch.max_points,
                    batch.status,
                    json.dumps(batch.warnings, ensure_ascii=False),
                    batch.notes,
                    now,
                    batch.id,
                ),
            )
            self._replace_entries(conn, batch.id, batch.entries)

    def set_status(self, batch_id: int, status: str, details: str = "") -> None:
        now = _now_iso()
        with self._connect() as conn:
            conn.execute(
                "UPDATE batches SET status = ?, updated_at = ? WHERE id = ?",
                (status, now, batch_id),
            )
            conn.execute(
                "INSERT INTO audit_logs (batch_id, action, details, created_at) VALUES (?, ?, ?, ?)",
                (batch_id, f"status:{status}", details, now),
            )

    def log(self, action: str, details: str = "", batch_id: int | None = None) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO audit_logs (batch_id, action, details, created_at) VALUES (?, ?, ?, ?)",
                (batch_id, action, details, _now_iso()),
            )

    def _row_to_batch(self, conn: sqlite3.Connection, row: sqlite3.Row) -> GradeBatch:
        entries_rows = conn.execute(
            "SELECT * FROM grade_entries WHERE batch_id = ? ORDER BY row_index ASC",
            (row["id"],),
        ).fetchall()
        entries = [
            GradeEntry(
                student_name=er["student_name"],
                grade=er["grade"],
                confidence=er["confidence"],
                note=er["note"],
                matched_student=er["matched_student"],
                match_score=er["match_score"],
                status=er["status"],
            )
            for er in entries_rows
        ]
        try:
            warnings = json.loads(row["warnings_json"] or "[]")
        except json.JSONDecodeError:
            warnings = []

        return GradeBatch(
            id=int(row["id"]),
            class_name=row["class_name"],
            subject=row["subject"],
            lesson_date=row["lesson_date"],
            grade_type=row["grade_type"],
            max_points=row["max_points"],
            source=row["source"],
            photo_path=row["photo_path"],
            telegram_user_id=row["telegram_user_id"],
            telegram_chat_id=row["telegram_chat_id"],
            status=row["status"],
            warnings=warnings,
            notes=row["notes"],
            entries=entries,
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def get_batch(self, batch_id: int) -> GradeBatch | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM batches WHERE id = ?", (batch_id,)).fetchone()
            if not row:
                return None
            return self._row_to_batch(conn, row)

    def list_batches(self, statuses: list[str] | None = None, limit: int = 50) -> list[GradeBatch]:
        with self._connect() as conn:
            if statuses:
                placeholders = ",".join("?" for _ in statuses)
                rows = conn.execute(
                    f"SELECT * FROM batches WHERE status IN ({placeholders}) ORDER BY id DESC LIMIT ?",
                    (*statuses, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM batches ORDER BY id DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            return [self._row_to_batch(conn, row) for row in rows]

    def get_audit_logs(self, limit: int = 40) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, batch_id, action, details, created_at FROM audit_logs ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    def claim_next_pending(self, details: str = "claimed by watcher") -> GradeBatch | None:
        """Кезектегі ең ескі pending пакетті атомарлы түрде 'applying' күйіне ауыстырып қайтарады."""
        now = _now_iso()
        conn = self._connect()
        try:
            conn.isolation_level = None
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT * FROM batches WHERE status = 'pending' ORDER BY id ASC LIMIT 1"
            ).fetchone()
            if not row:
                conn.execute("COMMIT")
                return None
            batch_id = int(row["id"])
            conn.execute(
                "UPDATE batches SET status = 'applying', updated_at = ? WHERE id = ? AND status = 'pending'",
                (now, batch_id),
            )
            conn.execute(
                "INSERT INTO audit_logs (batch_id, action, details, created_at) VALUES (?, ?, ?, ?)",
                (batch_id, "status:applying", details, now),
            )
            batch = self._row_to_batch(conn, row)
            batch.status = "applying"
            batch.updated_at = now
            conn.execute("COMMIT")
            return batch
        except Exception:
            try:
                conn.execute("ROLLBACK")
            except Exception:
                pass
            raise
        finally:
            conn.close()

    def delete_batch(self, batch_id: int) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM batches WHERE id = ?", (batch_id,))
            return cur.rowcount > 0
