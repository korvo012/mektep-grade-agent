"""Playwright арқылы mektep.edu.kz (немесе mock) журналына баға енгізу адаптері."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from .config import Settings
from .db import QueueDB
from .matcher import StudentMatch, match_student
from .models import GradeBatch, format_date_short, validate_grade


@dataclass
class PlannedAction:
    entry_index: int
    ocr_name: str
    grade: str
    match: StudentMatch
    row_index: int | None = None
    col_index: int | None = None
    valid_grade: bool = True
    validation_msg: str = ""
    will_apply: bool = False
    reason: str = ""
    result_status: str = "pending"  # pending | applied | dry_run | skipped | error


@dataclass
class ApplyReport:
    batch_id: int | None
    profile: str
    dry_run: bool
    matched_date_header: str = ""
    matched_col_index: int | None = None
    applied_count: int = 0
    skipped_count: int = 0
    error_count: int = 0
    saved: bool = False
    cancelled_by_user: bool = False
    screenshot_path: str = ""
    actions: list[PlannedAction] = field(default_factory=list)


def load_selector_profile(selectors_path: Path, profile_name: str) -> dict[str, Any]:
    data = json.loads(selectors_path.read_text(encoding="utf-8"))
    profiles = data.get("profiles", {})
    if profile_name not in profiles:
        raise KeyError(f"Селектор профилі табылмады: {profile_name}. Бар профильдер: {list(profiles)}")
    return profiles[profile_name]


def _extract_date_tokens(date_iso: str) -> list[str]:
    """2026-12-15 -> ['15.12', '15.12.2026', '2026-12-15', '15/12', '15 12', '15'] іздеу токендері."""
    raw = (date_iso or "").strip()
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", raw)
    if not m:
        return [raw] if raw else []
    y, mo, d = m.group(1), m.group(2), m.group(3)
    d_i, mo_i = str(int(d)), str(int(mo))
    return [
        f"{d}.{mo}.{y}",
        f"{d}.{mo}",
        f"{d_i}.{mo_i}",
        f"{d}/{mo}",
        f"{d_i}/{mo_i}",
        raw,
        f"{d} {mo}",
    ]


def find_date_column(headers: list[str], lesson_date: str) -> tuple[int | None, str]:
    """Кесте тақырыбынан сабақ күніне сәйкес баған индексін табады."""
    tokens = _extract_date_tokens(lesson_date)
    if not tokens:
        return None, ""

    # 1) Нақты сәйкестік (толық күн, DD.MM, DD/MM)
    for tok in tokens:
        tok_low = tok.lower()
        for idx, h in enumerate(headers):
            h_clean = re.sub(r"\s+", " ", (h or "").strip()).lower()
            if tok_low in h_clean:
                return idx, h.strip()

    # 2) Тек күн саны бойынша соңғы резерв (мысалы тақырыпта "15" жазылса)
    m = re.fullmatch(r"\d{4}-\d{2}-(\d{2})", (lesson_date or "").strip())
    if m:
        day_str = str(int(m.group(1)))
        day_pat = re.compile(rf"(?<!\d){re.escape(day_str)}(?!\d)")
        for idx, h in enumerate(headers):
            h_clean = (h or "").strip()
            if day_pat.search(h_clean) and len(h_clean) <= 12:
                return idx, h_clean

    return None, ""


def build_action_plan(
    batch: GradeBatch,
    roster: list[str],
    col_index: int | None,
    threshold: float = 0.78,
) -> list[PlannedAction]:
    """Әр оқушы жазбасы бойынша тексерілген орындау жоспарын жасайды."""
    actions: list[PlannedAction] = []
    used_rows: set[int] = set()

    for idx, entry in enumerate(batch.entries, start=1):
        valid, vmsg = validate_grade(entry.grade, batch.grade_type, batch.max_points)
        match = match_student(entry.student_name, roster, threshold=threshold)

        will_apply = True
        reason = "дайын"
        if col_index is None:
            will_apply = False
            reason = f"'{format_date_short(batch.lesson_date)}' күнінің бағаны табылмады"
        elif not valid:
            will_apply = False
            reason = f"жарамсыз баға: {vmsg}"
        elif match.matched_index is None:
            will_apply = False
            reason = "оқушы журнал тізімінен табылмады"
        elif match.ambiguous:
            will_apply = False
            alts = ", ".join(n for n, _ in match.alternatives)
            reason = f"бірнеше ұқсас оқушы бар ({match.matched_name}, {alts})"
        elif not match.confident:
            will_apply = False
            reason = f"сәйкестік төмен ({int(match.score * 100)}% < {int(threshold * 100)}%)"
        elif match.matched_index in used_rows:
            will_apply = False
            reason = f"қайталанатын оқушы ({match.matched_name})"

        if will_apply and match.matched_index is not None:
            used_rows.add(match.matched_index)

        actions.append(
            PlannedAction(
                entry_index=idx,
                ocr_name=entry.student_name,
                grade=entry.grade,
                match=match,
                row_index=match.matched_index,
                col_index=col_index,
                valid_grade=valid,
                validation_msg=vmsg,
                will_apply=will_apply,
                reason=reason,
            )
        )
    return actions


def print_action_plan(plan: list[PlannedAction], batch: GradeBatch, date_header: str) -> None:
    print("\n" + "=" * 78)
    print(
        f"Пакет #{batch.id or '—'} | Сынып: {batch.class_name or '—'} | "
        f"Пән: {batch.subject or '—'} | Күні: {batch.lesson_date} "
        f"(баған: {date_header or 'ТАБЫЛМАДЫ'}) | Түрі: {batch.grade_type}"
    )
    print("=" * 78)
    print(f"{'#':<3} {'OCR / Тізім аты':<24} {'Журналдағы оқушы':<26} {'%':<5} {'Баға':<6} Күйі")
    print("-" * 78)
    for act in plan:
        m_name = act.match.matched_name or "—"
        pct = f"{int(act.match.score * 100)}%"
        icon = "✅" if act.will_apply else "⚠️"
        print(f"{act.entry_index:<3} {act.ocr_name[:23]:<24} {m_name[:25]:<26} {pct:<5} {act.grade:<6} {icon} {act.reason}")
    print("=" * 78)


class MektepJournalAdapter:
    """Playwright persistent profile негізіндегі журнал толтырушы."""

    def __init__(self, settings: Settings, profile_name: str | None = None, headless: bool = False) -> None:
        self.settings = settings
        self.profile_name = profile_name or settings.mektep_profile
        self.profile = load_selector_profile(settings.selectors_path, self.profile_name)
        self.headless = headless

    def _target_url(self) -> str:
        if self.profile_name == "mock":
            return self.settings.mock_journal_path.resolve().as_uri()
        return self.profile.get("login_url") or self.settings.mektep_url

    def _wait_for_table(self, page: Any, interactive: bool = True) -> Any:
        table_sel = self.profile["journal_table"]
        try:
            locator = page.locator(table_sel).first
            locator.wait_for(state="visible", timeout=5000)
            return locator
        except Exception:
            if not interactive:
                raise RuntimeError(
                    "Журнал кестесі табылмады. Браузерде mektep.edu.kz-ке кіріп, керекті сынып/пән журналын ашыңыз."
                )
            print("\n🔐 Браузер ашылды.")
            print("1) Егер кірмеген болсаңыз — mektep.edu.kz жүйесіне ӨЗІҢІЗ кіріңіз (логин/құпия сөз, eGov немесе ЭЦҚ).")
            print("2) Керекті сынып пен пәннің электронды журнал кестесін ашыңыз.")
            input("3) Журнал беті дайын болғанда Enter басыңыз... ")
            locator = page.locator(table_sel).first
            locator.wait_for(state="visible", timeout=15000)
            return locator

    def _read_table_structure(self, page: Any) -> tuple[list[str], list[str], list[Any]]:
        header_sel = self.profile["header_row"]
        row_sel = self.profile["student_rows"]
        name_sel = self.profile["student_name_cell"]

        headers: list[str] = []
        header_loc = page.locator(header_sel)
        for i in range(header_loc.count()):
            txt = (header_loc.nth(i).inner_text() or "").strip()
            headers.append(re.sub(r"\s+", " ", txt))

        row_loc = page.locator(row_sel)
        roster: list[str] = []
        rows: list[Any] = []
        for i in range(row_loc.count()):
            row = row_loc.nth(i)
            name_cell = row.locator(name_sel).first
            if name_cell.count() == 0:
                continue
            student_name = re.sub(r"\s+", " ", (name_cell.inner_text() or "").strip())
            if not student_name:
                continue
            roster.append(student_name)
            rows.append(row)

        return headers, roster, rows

    def _write_grade_to_cell(self, cell: Any, grade: str) -> None:
        input_sel = self.profile["cell_input"]
        inner = cell.locator(input_sel).first
        if inner.count() > 0:
            tag = inner.evaluate("el => el.tagName.toLowerCase()")
            is_editable = inner.evaluate("el => el.isContentEditable")
            if tag == "select":
                inner.select_option(label=grade)
            elif tag in ("input", "textarea"):
                inner.click()
                inner.fill(grade)
                inner.dispatch_event("input")
                inner.dispatch_event("change")
                inner.blur()
            elif is_editable:
                inner.click()
                inner.fill(grade)
                inner.dispatch_event("input")
                inner.dispatch_event("change")
                inner.blur()
            else:
                inner.click()
                inner.type(grade)
        else:
            # Ұяшықтың өзі кликпен өңделетін болса
            cell.click()
            cell.page.keyboard.press("Control+A")
            cell.page.keyboard.type(grade)
            cell.page.keyboard.press("Enter")

        # Мұғалім көзбен тексеруі үшін ұяшықты жұмсақ жасылмен белгілейміз
        cell.evaluate("el => { el.style.outline = '2px solid #16a34a'; el.style.backgroundColor = '#dcfce7'; }")

    def apply_batch(
        self,
        batch: GradeBatch,
        db: QueueDB | None = None,
        dry_run: bool = False,
        auto_save: bool = False,
        interactive: bool = True,
        require_confirm: bool = True,
    ) -> ApplyReport:
        try:
            from playwright.sync_api import sync_playwright  # type: ignore
        except ImportError as exc:
            raise RuntimeError(
                "playwright орнатылмаған. Орнату:\n"
                "pip install playwright && playwright install chromium"
            ) from exc

        report = ApplyReport(batch_id=batch.id, profile=self.profile_name, dry_run=dry_run)
        self.settings.ensure_dirs()

        with sync_playwright() as p:
            context = p.chromium.launch_persistent_context(
                user_data_dir=str(self.settings.browser_profile_dir),
                headless=self.headless,
                viewport={"width": 1366, "height": 860},
            )
            page = context.pages[0] if context.pages else context.new_page()
            target_url = self._target_url()
            page.goto(target_url, wait_until="domcontentloaded")

            self._wait_for_table(page, interactive=interactive)
            headers, roster, rows = self._read_table_structure(page)

            col_idx, date_header = find_date_column(headers, batch.lesson_date)
            report.matched_col_index = col_idx
            report.matched_date_header = date_header

            # Егер күн табылмаса және интерактивті режимде болсақ, мұғалімнен қайта ашуын/баған таңдауын сұраймыз
            if col_idx is None and interactive and headers:
                print("\n⚠️ Күн бағаны автоматты табылмады. Журналдағы бағандар:")
                for i, h in enumerate(headers):
                    print(f"  [{i}] {h}")
                choice = input("Баған нөмірін енгізіңіз (немесе бос қалдырып бас тартыңыз): ").strip()
                if choice.isdigit() and 0 <= int(choice) < len(headers):
                    col_idx = int(choice)
                    date_header = headers[col_idx]
                    report.matched_col_index = col_idx
                    report.matched_date_header = date_header

            plan = build_action_plan(batch, roster, col_idx, threshold=self.settings.match_threshold)
            report.actions = plan
            print_action_plan(plan, batch, date_header)

            ready_count = sum(1 for a in plan if a.will_apply)
            if ready_count == 0:
                print("⚠️ Қоюға дайын баға жоқ.")
                report.skipped_count = len(plan)
                if db and batch.id is not None and not dry_run:
                    db.set_status(batch.id, "failed", details="0 ready entries after matching")
                context.close()
                return report

            if require_confirm and interactive:
                mode_label = "DRY-RUN (тек тексеру)" if dry_run else "НАҚТЫ ТОЛТЫРУ"
                ans = input(f"\n{ready_count} бағаны орындау керек пе? [{mode_label}] (y/N): ").strip().lower()
                if ans not in ("y", "yes", "и", "иә", "ия"):
                    print("🚫 Пайдаланушы бас тартты. Ештеңе өзгертілмеді.")
                    report.cancelled_by_user = True
                    report.skipped_count = len(plan)
                    if db and batch.id is not None and not dry_run:
                        db.set_status(batch.id, "pending", details="cancelled_at_confirm")
                    context.close()
                    return report

            offset = int(self.profile.get("grade_cell_offset", 0))
            if db and batch.id is not None and not dry_run:
                db.set_status(batch.id, "applying", details=f"profile={self.profile_name}, date_col={date_header}")

            for act in plan:
                if not act.will_apply or act.row_index is None or act.col_index is None:
                    act.result_status = "skipped"
                    report.skipped_count += 1
                    continue

                if dry_run:
                    act.result_status = "dry_run"
                    report.applied_count += 1
                    continue

                try:
                    row = rows[act.row_index]
                    cell = row.locator("td, th").nth(act.col_index + offset)
                    self._write_grade_to_cell(cell, act.grade)
                    act.result_status = "applied"
                    report.applied_count += 1

                    entry = batch.entries[act.entry_index - 1]
                    entry.matched_student = act.match.matched_name or ""
                    entry.match_score = act.match.score
                    entry.status = "applied"
                except Exception as exc:
                    act.result_status = "error"
                    act.reason = f"қате: {exc}"
                    report.error_count += 1
                    batch.entries[act.entry_index - 1].status = "error"

            # Скриншот сақтау (тексеру және аудит үшін)
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            shot_path = self.settings.screenshots_dir / f"batch_{batch.id or 'demo'}_{stamp}.png"
            try:
                page.screenshot(path=str(shot_path), full_page=True)
                report.screenshot_path = str(shot_path)
            except Exception:
                pass

            # «Сақтау» батырмасы — әдепкі бойынша АВТОМАТТЫ БАСЫЛМАЙДЫ
            save_sel = self.profile.get("save_button", "")
            if not dry_run and save_sel and report.applied_count > 0:
                should_save = auto_save
                if not should_save and interactive:
                    s_ans = input("\n💾 Браузердегі бағаларды тексеріңіз. «Сақтау» батырмасын басу керек пе? (y/N): ").strip().lower()
                    should_save = s_ans in ("y", "yes", "и", "иә", "ия")
                if should_save:
                    try:
                        btn = page.locator(save_sel).first
                        btn.wait_for(state="visible", timeout=5000)
                        btn.click()
                        page.wait_for_timeout(1200)
                        report.saved = True
                        print("✅ «Сақтау» батырмасы басылды.")
                    except Exception as exc:
                        print(f"⚠️ «Сақтау» батырмасын басу мүмкін болмады: {exc}. Өзіңіз қолмен сақтаңыз.")
                elif interactive:
                    input("Бағаларды браузерде өзіңіз тексеріп сақтаған соң, терезені жабу үшін Enter басыңыз... ")

            if db and batch.id is not None and not dry_run:
                if report.error_count == 0 and report.skipped_count == 0:
                    new_status = "applied"
                elif report.applied_count > 0:
                    new_status = "partial"
                else:
                    new_status = "failed"
                batch.status = new_status
                db.update_batch(batch)
                db.log(
                    action=f"apply:{new_status}",
                    details=(
                        f"profile={self.profile_name}, applied={report.applied_count}, "
                        f"skipped={report.skipped_count}, errors={report.error_count}, "
                        f"saved={report.saved}, screenshot={report.screenshot_path}"
                    ),
                    batch_id=batch.id,
                )

            context.close()
        return report
