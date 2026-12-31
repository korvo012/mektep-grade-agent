"""Баға пакеті мен оқушы жазбаларының деректер модельдері."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

# Қазақстан мектептерінде қолданылатын баға/қатысу белгілері
ATTENDANCE_ALIASES: dict[str, str] = {
    "ж/ж": "ж/ж",
    "жж": "ж/ж",
    "ж": "ж",
    "жоқ": "ж",
    "жок": "ж",
    "н": "н",
    "н/б": "н/б",
    "нб": "н/б",
    "а": "а",
    "ауру": "а",
    "б": "б",
    "с": "с",
    "себепті": "с",
    "себепти": "с",
    "а/о": "а/о",
    "қ": "қ",
}

GRADE_TYPES = ("ФО", "БЖБ", "ТЖБ")


def normalize_grade_type(value: str | None) -> str:
    if not value:
        return "ФО"
    raw = value.strip().upper()
    if any(tok in raw for tok in ("БЖБ", "СОР", "BZB", "BJB", "SOR")):
        return "БЖБ"
    if any(tok in raw for tok in ("ТЖБ", "СОЧ", "TZB", "TJB", "SOCH")):
        return "ТЖБ"
    if any(tok in raw for tok in ("ФО", "ҚБ", "КБ", "FORM", "FO")):
        return "ФО"
    return raw[:10] if raw else "ФО"


def normalize_grade_value(value: str | int | float | None) -> str:
    """Бағаны немесе қатысу белгісін бірыңғай форматқа келтіреді."""
    if value is None:
        return ""
    if isinstance(value, float):
        if value.is_integer():
            return str(int(value))
        return f"{value:g}"
    if isinstance(value, int):
        return str(value)

    text = str(value).strip()
    if not text:
        return ""

    low = text.lower().replace("\\", "/").replace(" ", "")
    if low in ATTENDANCE_ALIASES:
        return ATTENDANCE_ALIASES[low]

    # Сандық баға немесе балл: "9", "10", "14/20" -> сақтаймыз
    score_match = re.fullmatch(r"(\d{1,3}(?:[.,]\d)?)(?:/\d{1,3})?", low)
    if score_match:
        num_str = score_match.group(1).replace(",", ".")
        if "/" in low:
            # БЖБ/ТЖБ мысалы "14/20" болса тек қойылатын балл бөлігі
            num_part = low.split("/", 1)[0].replace(",", ".")
            return num_part.rstrip("0").rstrip(".") if "." in num_part else num_part
        return num_str.rstrip("0").rstrip(".") if "." in num_str else num_str

    return text


def validate_grade(value: str, grade_type: str = "ФО", max_points: int | None = None) -> tuple[bool, str]:
    """Бағаның дұрыстығын тексереді. (valid, message)"""
    norm = normalize_grade_value(value)
    if not norm:
        return False, "бос баға"
    if norm.lower() in ATTENDANCE_ALIASES.values():
        return True, "қатысу белгісі"
    try:
        num = float(norm)
    except ValueError:
        return False, f"белгісіз баға: {value}"

    gtype = normalize_grade_type(grade_type)
    if gtype == "ФО":
        if 1 <= num <= 10 and num.is_integer():
            return True, "жарамды ФО"
        return False, f"ФО бағасы 1..10 бүтін сан болуы керек (берілді: {norm})"

    # БЖБ / ТЖБ баллдары
    limit = max_points if max_points and max_points > 0 else 40
    if 0 <= num <= limit:
        return True, f"жарамды {gtype} балл"
    return False, f"{gtype} баллы 0..{limit} аралығында болуы керек (берілді: {norm})"


def normalize_date_str(value: str | None) -> str:
    """Күнді YYYY-MM-DD форматына келтіреді (қолмен жазылған 15.12, 15.12.2026 т.б.)."""
    if not value:
        return ""
    text = value.strip()
    m = re.fullmatch(r"(\d{4})[-./](\d{1,2})[-./](\d{1,2})", text)
    if m:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if 1 <= mo <= 12 and 1 <= d <= 31:
            return f"{y:04d}-{mo:02d}-{d:02d}"
    m = re.fullmatch(r"(\d{1,2})[-./](\d{1,2})(?:[-./](\d{2,4}))?", text)
    if m:
        d, mo = int(m.group(1)), int(m.group(2))
        y_raw = m.group(3)
        if y_raw:
            y = int(y_raw)
            if y < 100:
                y += 2000
        else:
            from datetime import date

            y = date.today().year
        if 1 <= mo <= 12 and 1 <= d <= 31:
            return f"{y:04d}-{mo:02d}-{d:02d}"
    return text


def format_date_short(date_iso: str) -> str:
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", (date_iso or "").strip())
    if m:
        return f"{m.group(3)}.{m.group(2)}"
    return date_iso or "—"


@dataclass
class GradeEntry:
    student_name: str
    grade: str
    confidence: float = 0.9
    note: str = ""
    matched_student: str = ""
    match_score: float = 0.0
    status: str = "pending"  # pending | applied | skipped | error

    def to_dict(self) -> dict[str, Any]:
        return {
            "student_name": self.student_name,
            "grade": self.grade,
            "confidence": round(float(self.confidence), 3),
            "note": self.note,
            "matched_student": self.matched_student,
            "match_score": round(float(self.match_score), 3),
            "status": self.status,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "GradeEntry":
        return cls(
            student_name=str(data.get("student_name", "")).strip(),
            grade=normalize_grade_value(data.get("grade", "")),
            confidence=float(data.get("confidence", 0.9) or 0.9),
            note=str(data.get("note", "")).strip(),
            matched_student=str(data.get("matched_student", "")).strip(),
            match_score=float(data.get("match_score", 0.0) or 0.0),
            status=str(data.get("status", "pending")).strip() or "pending",
        )


@dataclass
class GradeBatch:
    class_name: str = ""
    subject: str = ""
    lesson_date: str = ""
    grade_type: str = "ФО"
    max_points: int | None = None
    source: str = "ocr"  # ocr | text | demo | manual
    photo_path: str = ""
    telegram_user_id: int | None = None
    telegram_chat_id: int | None = None
    entries: list[GradeEntry] = field(default_factory=list)
    status: str = "draft"  # draft | pending | applying | applied | partial | failed | cancelled
    warnings: list[str] = field(default_factory=list)
    notes: str = ""
    id: int | None = None
    created_at: str = ""
    updated_at: str = ""

    def format_summary_kk(self, max_rows: int = 40) -> str:
        lines = [
            f"📋 Бағалар пакеті #{self.id or 'жаңа'}",
            f"🏫 Сынып: {self.class_name or 'көрсетілмеген'}",
            f"📚 Пән: {self.subject or 'көрсетілмеген'}",
            f"📅 Күні: {self.lesson_date or 'көрсетілмеген'}",
            f"🏷 Түрі: {self.grade_type}" + (f" (макс. {self.max_points} б.)" if self.max_points else ""),
            f"👥 Оқушы саны: {len(self.entries)}",
            "",
        ]
        for idx, entry in enumerate(self.entries[:max_rows], start=1):
            ok, msg = validate_grade(entry.grade, self.grade_type, self.max_points)
            flag = ""
            if not ok:
                flag = f" ⚠️ ({msg})"
            elif entry.confidence < 0.75:
                flag = f" ❓ ({int(entry.confidence * 100)}%)"
            note_txt = f" — {entry.note}" if entry.note else ""
            lines.append(f"{idx}. {entry.student_name}: {entry.grade}{flag}{note_txt}")

        if len(self.entries) > max_rows:
            lines.append(f"... тағы {len(self.entries) - max_rows} оқушы")

        if self.warnings:
            lines.append("")
            lines.append("⚠️ Ескертулер:")
            for w in self.warnings[:5]:
                lines.append(f"• {w}")

        return "\n".join(lines)
