"""Gemini Vision арқылы фотодан бағаларды тану (OCR) және мәтіндік тізім парсері."""

from __future__ import annotations

import json
import mimetypes
import re
from datetime import date
from pathlib import Path
from typing import Any

from .models import (
    GradeBatch,
    GradeEntry,
    normalize_date_str,
    normalize_grade_type,
    normalize_grade_value,
    validate_grade,
)

OCR_SYSTEM_PROMPT = """
Сен Қазақстан мектебіндегі мұғалімдерге көмектесетін дәл OCR-көмекшісің.
Міндетің: берілген фотосуреттен (қолжазба дәптер, жазбаша жұмыс парағы, қағаз журнал кестесі немесе баға тізімі)
оқушылардың аты-жөндерін және бағаларын (немесе қатысу белгілерін) ТАЗА JSON форматында шығарып беру.

Ережелер:
1. Қазақ және орыс тіліндегі кирилл әріптерін дұрыс сақта (ә, і, ң, ғ, ү, ұ, қ, ө, һ).
2. ФО бағалары әдетте 1-ден 10-ға дейін бүтін сан. БЖБ/ТЖБ болса балл сан ретінде (мысалы 14, макс. 20 болса max_points: 20).
3. Қатысу белгілері кездессе: "ж/ж", "ж", "н", "н/б", "а", "б", "с" түрінде бер.
4. Егер бір жолдағы жазу түсініксіз болса, болжап жаз, бірақ confidence мәнін 0.4–0.7 аралығына түсір және note өрісінде "қайта тексеріңіз" деп белгіле.
5. Фотосуретте сынып, пән, күні немесе баға түрі (ФО / БЖБ / ТЖБ) көрінсе толтыр; көрінбесе бос жол қалдыр.
6. ЖАУАПТЫ ТЕК JSON ОБЪЕКТ РЕТІНДЕ ҚАЙТАР (markdown жоқ, артық түсініктеме жоқ).

JSON схемасы:
{
  "class_name": "7А",
  "subject": "Математика",
  "lesson_date": "2026-12-15",
  "grade_type": "ФО",
  "max_points": null,
  "warnings": [],
  "entries": [
    {
      "student_name": "Әлібеков Айдос",
      "grade": "9",
      "confidence": 0.95,
      "note": ""
    }
  ]
}
""".strip()


def parse_caption_metadata(caption: str | None) -> dict[str, Any]:
    """Telegram caption немесе хабарламадан сынып, пән, күні, түрін ажыратады.

    Мысалы: "7А Математика 15.12 ФО" немесе "8 «Ә» Қазақ тілі БЖБ 20 балл"
    """
    meta: dict[str, Any] = {
        "class_name": "",
        "subject": "",
        "lesson_date": "",
        "grade_type": "",
        "max_points": None,
    }
    if not caption:
        return meta

    text = caption.strip()
    remaining = text

    # Күні (15.12, 15.12.2026, 2026-12-15)
    date_match = re.search(r"\b(\d{4}[-./]\d{1,2}[-./]\d{1,2}|\d{1,2}[-./]\d{1,2}(?:[-./]\d{2,4})?)\b", remaining)
    if date_match:
        meta["lesson_date"] = normalize_date_str(date_match.group(1))
        remaining = remaining[: date_match.start()] + " " + remaining[date_match.end() :]

    # Баға түрі
    type_match = re.search(r"\b(ФО|ҚБ|БЖБ|ТЖБ|СОР|СОЧ)\b", remaining, flags=re.IGNORECASE)
    if type_match:
        meta["grade_type"] = normalize_grade_type(type_match.group(1))
        remaining = remaining[: type_match.start()] + " " + remaining[type_match.end() :]

    # Макс балл ("20 б", "макс 20", "20 балл")
    pts_match = re.search(r"(?:макс\.?\s*)?(\d{1,2})\s*(?:балл|б\.?)\b", remaining, flags=re.IGNORECASE)
    if pts_match:
        meta["max_points"] = int(pts_match.group(1))
        remaining = remaining[: pts_match.start()] + " " + remaining[pts_match.end() :]

    # Сынып (7А, 7 «А», 11Б, 5-Ә)
    cls_match = re.search(
        r"\b(1[0-2]|[1-9])\s*[«\"'(-]?\s*([А-ЯӘІҢҒҮҰҚӨҺA-Z])\s*[»\"')-]?(?=\s|$|[,;:])",
        remaining,
        flags=re.IGNORECASE,
    )
    if cls_match:
        meta["class_name"] = f"{cls_match.group(1)}{cls_match.group(2).upper()}"
        remaining = remaining[: cls_match.start()] + " " + remaining[cls_match.end() :]

    # Қалғаны — пән атауы
    subject = re.sub(r"[,;:|«»\"'\n]+", " ", remaining)
    subject = re.sub(r"\s+", " ", subject).strip()
    if subject and len(subject) >= 2:
        meta["subject"] = subject

    return meta


def parse_text_grades(text: str) -> GradeBatch:
    """Мұғалім жіберген қарапайым мәтіннен бағалар тізімін шығарады.

    Қолдайтын форматтар:
    - Бір жолда тақырып + келесі жолдарда оқушылар:
        7А Математика 15.12 ФО
        Әлібеков Айдос - 9
        Мұратова Мәдина 10
        Серіков Ерлан ж/ж
    - Үтірмен бөлінген бір жол:
        Айдос 9, Мәдина 10, Ерлан ж/ж
    """
    raw_lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    entries: list[GradeEntry] = []
    warnings: list[str] = []

    meta: dict[str, Any] = {
        "class_name": "",
        "subject": "",
        "lesson_date": date.today().isoformat(),
        "grade_type": "ФО",
        "max_points": None,
    }

    # Әр жолда үтірмен бөлінген "Аты баға, Аты баға" форматын да қарастырамыз
    expanded_lines: list[str] = []
    for line in raw_lines:
        if line.count(",") >= 1 and len(re.findall(r"\s(?:10|[1-9]|ж/ж|н/б|ж|н|а|б|с)(?=,|$)", line, re.I)) >= 2:
            expanded_lines.extend(part.strip() for part in line.split(",") if part.strip())
        else:
            expanded_lines.append(line)

    entry_pattern = re.compile(
        r"^(?:\d+[.)]\s*)?(.+?)\s*(?:[-–—:=]\s*|\s+)(\d{1,2}(?:[.,]\d)?(?:/\d{1,2})?|ж/ж|жж|н/б|нб|ж|н|а/о|а|б|с|қ|жоқ|жок)\s*$",
        flags=re.IGNORECASE,
    )

    for idx, line in enumerate(expanded_lines):
        m = entry_pattern.match(line)
        if m:
            student_name = m.group(1).strip(" ,;-–—")
            grade_val = normalize_grade_value(m.group(2))
            if student_name and any(ch.isalpha() for ch in student_name):
                entries.append(GradeEntry(student_name=student_name, grade=grade_val, confidence=0.98))
                continue

        # Баға жолы болмаса — бірінші жолдардан метадеректерді іздейміз
        if idx == 0 or not entries:
            parsed = parse_caption_metadata(line)
            for k, v in parsed.items():
                if v:
                    meta[k] = v
        else:
            warnings.append(f"Танылмаған жол: {line}")

    gtype = normalize_grade_type(meta["grade_type"])
    for e in entries:
        ok, msg = validate_grade(e.grade, gtype, meta["max_points"])
        if not ok:
            warnings.append(f"{e.student_name}: {msg}")

    return GradeBatch(
        class_name=meta["class_name"],
        subject=meta["subject"],
        lesson_date=meta["lesson_date"] or date.today().isoformat(),
        grade_type=gtype,
        max_points=meta["max_points"],
        source="text",
        entries=entries,
        warnings=warnings,
    )


def _extract_json_object(raw_text: str) -> dict[str, Any]:
    text = (raw_text or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text)
    try:
        data = json.loads(text)
        if isinstance(data, dict):
            return data
    except json.JSONDecodeError:
        pass
    match = re.search(r"\{.*\}", text, flags=re.DOTALL)
    if match:
        return json.loads(match.group(0))
    raise ValueError("Gemini жауабынан JSON табылмады")


def analyze_grade_photo(
    image_path: Path,
    caption: str | None = None,
    api_key: str = "",
    model_name: str = "gemini-2.5-flash",
) -> GradeBatch:
    """Фотосуреттен Gemini Vision арқылы бағаларды таниды."""
    path = Path(image_path)
    if not path.exists():
        raise FileNotFoundError(f"Фото табылмады: {path}")

    caption_meta = parse_caption_metadata(caption)
    if not api_key:
        raise RuntimeError(
            "GEMINI_API_KEY орнатылмаған. .env файлына кілтті қосыңыз "
            "немесе Telegram-ға бағаларды мәтінмен жіберіңіз."
        )

    try:
        from google import genai  # type: ignore
        from google.genai import types  # type: ignore
    except ImportError as exc:
        raise RuntimeError(
            "google-genai кітапханасы орнатылмаған. Іске қосыңыз: pip install google-genai"
        ) from exc

    mime_type, _ = mimetypes.guess_type(str(path))
    if not mime_type or not mime_type.startswith("image/"):
        mime_type = "image/jpeg"

    image_bytes = path.read_bytes()
    extra_hint = f"\nМұғалімнің қосымша сипаттамасы: {caption}" if caption else ""

    client = genai.Client(api_key=api_key)
    response = client.models.generate_content(
        model=model_name,
        contents=[
            types.Part.from_bytes(data=image_bytes, mime_type=mime_type),
            OCR_SYSTEM_PROMPT + extra_hint,
        ],
        config=types.GenerateContentConfig(
            temperature=0.1,
            response_mime_type="application/json",
        ),
    )

    payload = _extract_json_object(response.text or "")
    entries_raw = payload.get("entries") or []
    entries: list[GradeEntry] = []
    warnings: list[str] = [str(w) for w in (payload.get("warnings") or []) if str(w).strip()]

    gtype = normalize_grade_type(caption_meta["grade_type"] or payload.get("grade_type") or "ФО")
    max_points = caption_meta["max_points"] if caption_meta["max_points"] is not None else payload.get("max_points")
    if max_points is not None:
        try:
            max_points = int(max_points)
        except (TypeError, ValueError):
            max_points = None

    for item in entries_raw:
        if not isinstance(item, dict):
            continue
        name = str(item.get("student_name", "")).strip()
        grade = normalize_grade_value(item.get("grade", ""))
        if not name:
            continue
        try:
            conf = float(item.get("confidence", 0.85))
        except (TypeError, ValueError):
            conf = 0.85
        note = str(item.get("note", "")).strip()
        entries.append(
            GradeEntry(
                student_name=name,
                grade=grade,
                confidence=max(0.0, min(1.0, conf)),
                note=note,
            )
        )
        ok, msg = validate_grade(grade, gtype, max_points)
        if not ok:
            warnings.append(f"{name}: {msg}")

    lesson_date = normalize_date_str(
        caption_meta["lesson_date"] or str(payload.get("lesson_date") or "") or date.today().isoformat()
    )

    return GradeBatch(
        class_name=caption_meta["class_name"] or str(payload.get("class_name") or "").strip(),
        subject=caption_meta["subject"] or str(payload.get("subject") or "").strip(),
        lesson_date=lesson_date,
        grade_type=gtype,
        max_points=max_points,
        source="ocr",
        photo_path=str(path),
        entries=entries,
        warnings=warnings,
    )


def create_demo_batch() -> GradeBatch:
    """Mock-журналмен толық тексеру үшін дайын қазақша демо пакет."""
    return GradeBatch(
        class_name="7А",
        subject="Математика",
        lesson_date="2026-12-15",
        grade_type="ФО",
        source="demo",
        status="pending",
        entries=[
            GradeEntry(student_name="Айтқалиев Нұрлан", grade="9", confidence=0.96),
            # Әдейі қазақша әріп айырмашылығы (ә -> а) — fuzzy match тексеру үшін
            GradeEntry(student_name="Алибеков А.", grade="10", confidence=0.88, note="қысқартылған"),
            GradeEntry(student_name="Болатқызы Айгерім", grade="8", confidence=0.94),
            GradeEntry(student_name="Ержанов Диас", grade="ж", confidence=0.91, note="сабақта жоқ"),
            GradeEntry(student_name="Қасымова Мәдина", grade="9", confidence=0.97),
            GradeEntry(student_name="Серикова Жанна", grade="7", confidence=0.90),
            GradeEntry(student_name="Төлегенов Арман", grade="10", confidence=0.95),
        ],
    )
