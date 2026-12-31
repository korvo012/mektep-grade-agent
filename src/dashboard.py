"""Компьютерде баға пакеттерін тексеруге, түзетуге және растауға арналған локалды веб-панель."""

from __future__ import annotations

import json
import mimetypes
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from .config import Settings
from .db import QueueDB
from .mektep_adapter import MektepJournalAdapter
from .models import (
    GradeBatch,
    GradeEntry,
    normalize_date_str,
    normalize_grade_type,
    normalize_grade_value,
    validate_grade,
)
from .ocr import create_demo_batch, parse_text_grades

DASHBOARD_HTML = r"""<!DOCTYPE html>
<html lang="kk">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Mektep.edu.kz Баға Агенті — Басқару панелі</title>
  <style>
    :root {
      --bg: #f1f5f9;
      --surface: #ffffff;
      --ink: #0f172a;
      --muted: #64748b;
      --line: #e2e8f0;
      --primary: #2563eb;
      --primary-hover: #1d4ed8;
      --green: #16a34a;
      --green-soft: #dcfce7;
      --amber: #d97706;
      --amber-soft: #fef3c7;
      --red: #dc2626;
      --red-soft: #fee2e2;
      --radius: 14px;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: var(--bg);
      color: var(--ink);
    }
    header {
      background: linear-gradient(120deg, #0f172a 0%, #1e3a8a 60%, #2563eb 100%);
      color: #fff;
      padding: 20px 28px;
      display: flex;
      justify-content: space-between;
      align-items: center;
      flex-wrap: wrap;
      gap: 12px;
    }
    header h1 { margin: 0; font-size: 20px; }
    header p { margin: 4px 0 0; font-size: 13px; opacity: 0.85; }
    .container {
      max-width: 1260px;
      margin: 22px auto;
      padding: 0 20px 40px;
      display: grid;
      grid-template-columns: 360px 1fr;
      gap: 20px;
    }
    @media (max-width: 960px) {
      .container { grid-template-columns: 1fr; }
    }
    .card {
      background: var(--surface);
      border: 1px solid var(--line);
      border-radius: var(--radius);
      padding: 18px;
      box-shadow: 0 4px 14px rgba(15, 23, 42, 0.04);
    }
    .card h2 {
      margin: 0 0 12px;
      font-size: 16px;
      display: flex;
      justify-content: space-between;
      align-items: center;
    }
    .btn {
      border: none;
      border-radius: 9px;
      padding: 9px 14px;
      font-size: 13px;
      font-weight: 600;
      cursor: pointer;
      transition: background 0.15s, opacity 0.15s;
    }
    .btn:disabled { opacity: 0.55; cursor: not-allowed; }
    .btn-primary { background: var(--primary); color: #fff; }
    .btn-primary:hover { background: var(--primary-hover); }
    .btn-green { background: var(--green); color: #fff; }
    .btn-ghost { background: #eef2f7; color: var(--ink); }
    .btn-danger { background: var(--red-soft); color: var(--red); }
    .btn-sm { padding: 6px 10px; font-size: 12px; }
    .toolbar { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 12px; }
    .batch-list { display: flex; flex-direction: column; gap: 10px; max-height: 560px; overflow-y: auto; }
    .batch-item {
      border: 1px solid var(--line);
      border-radius: 11px;
      padding: 12px;
      cursor: pointer;
      background: #fff;
      transition: border-color 0.15s, background 0.15s;
    }
    .batch-item:hover { border-color: #93c5fd; }
    .batch-item.active { border-color: var(--primary); background: #eff6ff; }
    .batch-top { display: flex; justify-content: space-between; align-items: center; gap: 8px; }
    .batch-title { font-weight: 700; font-size: 14px; }
    .batch-meta { font-size: 12px; color: var(--muted); margin-top: 4px; }
    .status {
      display: inline-block;
      padding: 2px 8px;
      border-radius: 999px;
      font-size: 11px;
      font-weight: 700;
    }
    .status-pending { background: var(--amber-soft); color: #92400e; }
    .status-draft { background: #e2e8f0; color: #334155; }
    .status-applied { background: var(--green-soft); color: #166534; }
    .status-partial { background: #ffedd5; color: #9a3412; }
    .status-failed, .status-cancelled { background: var(--red-soft); color: #991b1b; }
    .status-applying { background: #dbeafe; color: #1e40af; }
    .form-grid {
      display: grid;
      grid-template-columns: repeat(4, 1fr);
      gap: 10px;
      margin-bottom: 14px;
    }
    @media (max-width: 720px) { .form-grid { grid-template-columns: repeat(2, 1fr); } }
    label { display: block; font-size: 11px; font-weight: 600; color: var(--muted); margin-bottom: 4px; }
    input, select, textarea {
      width: 100%;
      padding: 8px 10px;
      border: 1px solid #cbd5e1;
      border-radius: 8px;
      font-size: 13px;
      font-family: inherit;
    }
    table { width: 100%; border-collapse: collapse; margin-top: 10px; }
    th, td { border-bottom: 1px solid var(--line); padding: 8px 6px; text-align: left; font-size: 13px; }
    th { font-size: 12px; color: var(--muted); font-weight: 600; }
    .grade-cell input { width: 72px; text-align: center; font-weight: 700; }
    .photo-preview {
      max-width: 100%;
      max-height: 260px;
      border-radius: 10px;
      border: 1px solid var(--line);
      margin-top: 10px;
      display: block;
    }
    .toast {
      margin-top: 12px;
      padding: 10px 14px;
      border-radius: 9px;
      font-size: 13px;
      background: #eff6ff;
      color: #1e3a8a;
      display: none;
    }
    .toast.show { display: block; }
    .toast.error { background: var(--red-soft); color: #991b1b; }
    .toast.ok { background: var(--green-soft); color: #166534; }
    .empty { color: var(--muted); font-size: 13px; padding: 20px 0; text-align: center; }
    .logs { margin-top: 20px; }
    .log-row { font-size: 12px; color: var(--muted); padding: 5px 0; border-bottom: 1px dashed var(--line); }
    .modal-bg {
      position: fixed; inset: 0; background: rgba(15, 23, 42, 0.45);
      display: none; align-items: center; justify-content: center; padding: 16px;
    }
    .modal-bg.show { display: flex; }
    .modal { background: #fff; border-radius: 14px; max-width: 520px; width: 100%; padding: 20px; }
  </style>
</head>
<body>
  <header>
    <div>
      <h1>🎓 Mektep.edu.kz Баға Агенті</h1>
      <p>Telegram-нан келген бағаларды тексеру, түзету және журналға қауіпсіз енгізу</p>
    </div>
    <div class="toolbar" style="margin:0;">
      <button class="btn btn-ghost" onclick="openTextModal()">+ Мәтінмен қосу</button>
      <button class="btn btn-primary" onclick="createDemo()">Демо-пакет</button>
    </div>
  </header>

  <main class="container">
    <section class="card">
      <h2>
        <span>Баға пакеттері</span>
        <button class="btn btn-ghost btn-sm" onclick="loadAll()">Жаңарту</button>
      </h2>
      <div id="batchList" class="batch-list">
        <div class="empty">Жүктелуде...</div>
      </div>

      <div class="logs">
        <h2 style="margin-top:16px;">Соңғы әрекеттер</h2>
        <div id="auditLogs"></div>
      </div>
    </section>

    <section class="card">
      <div id="detailArea">
        <div class="empty">Сол жақтан пакетті таңдаңыз немесе «Демо-пакет» батырмасын басыңыз.</div>
      </div>
      <div id="toast" class="toast"></div>
    </section>
  </main>

  <div id="textModal" class="modal-bg">
    <div class="modal">
      <h2 style="margin-top:0;">Мәтінмен баға тізімін қосу</h2>
      <textarea id="quickText" rows="7" placeholder="7А Математика 15.12 ФО&#10;Әлібеков Айдос 9&#10;Қасымова Мәдина 10&#10;Ержанов Диас ж"></textarea>
      <div class="toolbar" style="justify-content:flex-end; margin-top:12px; margin-bottom:0;">
        <button class="btn btn-ghost" onclick="closeTextModal()">Болдырмау</button>
        <button class="btn btn-primary" onclick="submitQuickText()">Кезекке қосу</button>
      </div>
    </div>
  </div>

  <script>
    let batches = [];
    let selectedId = null;

    function esc(s) {
      return String(s ?? "")
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;");
    }

    function showToast(msg, kind = "") {
      const el = document.getElementById("toast");
      el.textContent = msg;
      el.className = "toast show" + (kind ? " " + kind : "");
    }

    function statusLabel(st) {
      const map = {
        draft: "Жоба",
        pending: "Кезекте",
        applying: "Толтырылуда",
        applied: "Қойылды",
        partial: "Ішінара",
        failed: "Қате",
        cancelled: "Болдырылды"
      };
      return map[st] || st;
    }

    async function api(url, opts = {}) {
      const res = await fetch(url, {
        headers: { "Content-Type": "application/json" },
        ...opts
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || "Қате орын алды");
      return data;
    }

    async function loadAll() {
      const data = await api("/api/batches");
      batches = data.batches || [];
      renderList();
      renderLogs(data.logs || []);
      if (selectedId && !batches.some(b => b.id === selectedId)) {
        selectedId = batches[0] ? batches[0].id : null;
      } else if (!selectedId && batches.length > 0) {
        selectedId = batches[0].id;
      }
      renderDetail();
    }

    function renderList() {
      const list = document.getElementById("batchList");
      if (!batches.length) {
        list.innerHTML = `<div class="empty">Кезек бос. Telegram-ботқа фото жіберіңіз немесе «Демо-пакет» басыңыз.</div>`;
        return;
      }
      list.innerHTML = batches.map(b => `
        <div class="batch-item ${b.id === selectedId ? "active" : ""}" onclick="selectBatch(${b.id})">
          <div class="batch-top">
            <span class="batch-title">#${b.id} • ${esc(b.class_name || "—")} ${esc(b.subject || "Пәнсіз")}</span>
            <span class="status status-${esc(b.status)}">${esc(statusLabel(b.status))}</span>
          </div>
          <div class="batch-meta">
            📅 ${esc(b.lesson_date || "—")} • ${esc(b.grade_type)} • ${b.entries.length} оқушы (${esc(b.source)})
          </div>
        </div>
      `).join("");
    }

    function renderLogs(logs) {
      const box = document.getElementById("auditLogs");
      if (!logs.length) {
        box.innerHTML = `<div class="log-row">Әзірше журнал бос.</div>`;
        return;
      }
      box.innerHTML = logs.slice(0, 8).map(l => `
        <div class="log-row">
          <b>${esc(l.action)}</b> ${l.batch_id ? "(#" + l.batch_id + ")" : ""} — ${esc(l.details)}
        </div>
      `).join("");
    }

    function selectBatch(id) {
      selectedId = id;
      renderList();
      renderDetail();
    }

    function renderDetail() {
      const area = document.getElementById("detailArea");
      const b = batches.find(x => x.id === selectedId);
      if (!b) {
        area.innerHTML = `<div class="empty">Пакет таңдалмаған.</div>`;
        return;
      }
      const photoHtml = b.has_photo
        ? `<img class="photo-preview" src="/api/batches/${b.id}/photo" alt="Түпнұсқа фото" />`
        : "";
      const rowsHtml = b.entries.map((e, i) => `
        <tr>
          <td>${i + 1}</td>
          <td><input type="text" data-field="name" data-idx="${i}" value="${esc(e.student_name)}" /></td>
          <td class="grade-cell"><input type="text" data-field="grade" data-idx="${i}" value="${esc(e.grade)}" /></td>
          <td>${Math.round((e.confidence || 0) * 100)}%</td>
          <td><input type="text" data-field="note" data-idx="${i}" value="${esc(e.note)}" placeholder="ескертпе" /></td>
          <td><button class="btn btn-danger btn-sm" onclick="removeRow(${i})">✕</button></td>
        </tr>
      `).join("");

      area.innerHTML = `
        <div class="toolbar" style="justify-content:space-between; align-items:center;">
          <h2 style="margin:0;">Пакет #${b.id} <span class="status status-${esc(b.status)}" style="margin-left:6px;">${esc(statusLabel(b.status))}</span></h2>
          <button class="btn btn-danger btn-sm" onclick="deleteBatch(${b.id})">Өшіру</button>
        </div>

        <div class="form-grid">
          <div>
            <label>Сынып</label>
            <input id="fClass" value="${esc(b.class_name)}" placeholder="7А" />
          </div>
          <div>
            <label>Пән</label>
            <input id="fSubject" value="${esc(b.subject)}" placeholder="Математика" />
          </div>
          <div>
            <label>Сабақ күні</label>
            <input id="fDate" type="date" value="${esc(b.lesson_date)}" />
          </div>
          <div>
            <label>Баға түрі</label>
            <select id="fType">
              <option value="ФО" ${b.grade_type === "ФО" ? "selected" : ""}>ФО (1–10)</option>
              <option value="БЖБ" ${b.grade_type === "БЖБ" ? "selected" : ""}>БЖБ (балл)</option>
              <option value="ТЖБ" ${b.grade_type === "ТЖБ" ? "selected" : ""}>ТЖБ (балл)</option>
            </select>
          </div>
        </div>

        ${photoHtml}

        <table>
          <thead>
            <tr>
              <th>№</th>
              <th>Оқушының аты-жөні</th>
              <th>Баға</th>
              <th>OCR</th>
              <th>Ескертпе</th>
              <th></th>
            </tr>
          </thead>
          <tbody id="entriesBody">${rowsHtml}</tbody>
        </table>

        <div class="toolbar" style="margin-top:12px;">
          <button class="btn btn-ghost btn-sm" onclick="addRow()">+ Оқушы қосу</button>
          <button class="btn btn-ghost btn-sm" onclick="saveEdits()">Өзгерістерді сақтау</button>
        </div>

        <hr style="border:none; border-top:1px solid var(--line); margin:16px 0;" />

        <div class="toolbar">
          <button class="btn btn-ghost" onclick="runApply(${b.id}, true, 'mock')">🧪 Mock Dry-Run</button>
          <button class="btn btn-primary" onclick="runApply(${b.id}, false, 'mock')">🧪 Mock журналға қою</button>
          <button class="btn btn-green" onclick="runApply(${b.id}, false, 'mektep')">🚀 Mektep.edu.kz-ке толтыру</button>
        </div>
        <div style="font-size:12px; color:var(--muted);">
          «Mektep.edu.kz-ке толтыру» басылғанда компьютерде Chromium браузері ашылады. Логин/ЭЦҚ арқылы өзіңіз кіріп, журнал кестесін ашыңыз — соңғы «Сақтау» батырмасын өзіңіз көзбен тексеріп басасыз.
        </div>
      `;
    }

    function collectCurrentEntries() {
      const b = batches.find(x => x.id === selectedId);
      if (!b) return [];
      const entries = b.entries.map(e => ({ ...e }));
      document.querySelectorAll("#entriesBody input").forEach(inp => {
        const idx = Number(inp.dataset.idx);
        const f = inp.dataset.field;
        if (!entries[idx]) return;
        if (f === "name") entries[idx].student_name = inp.value.trim();
        if (f === "grade") entries[idx].grade = inp.value.trim();
        if (f === "note") entries[idx].note = inp.value.trim();
      });
      return entries.filter(e => e.student_name);
    }

    async function saveEdits(silent = false) {
      const b = batches.find(x => x.id === selectedId);
      if (!b) return;
      const payload = {
        class_name: document.getElementById("fClass").value.trim(),
        subject: document.getElementById("fSubject").value.trim(),
        lesson_date: document.getElementById("fDate").value.trim(),
        grade_type: document.getElementById("fType").value,
        entries: collectCurrentEntries()
      };
      await api(`/api/batches/${b.id}`, { method: "PUT", body: JSON.stringify(payload) });
      if (!silent) showToast(`#${b.id} пакеті сақталды.`, "ok");
      await loadAll();
    }

    function addRow() {
      const b = batches.find(x => x.id === selectedId);
      if (!b) return;
      b.entries = collectCurrentEntries();
      b.entries.push({ student_name: "", grade: "", confidence: 1, note: "қолмен" });
      renderDetail();
    }

    function removeRow(idx) {
      const b = batches.find(x => x.id === selectedId);
      if (!b) return;
      b.entries = collectCurrentEntries();
      b.entries.splice(idx, 1);
      renderDetail();
    }

    async function deleteBatch(id) {
      if (!confirm(`#${id} пакетін өшіресіз бе?`)) return;
      await api(`/api/batches/${id}`, { method: "DELETE" });
      selectedId = null;
      showToast(`#${id} өшірілді.`);
      await loadAll();
    }

    async function createDemo() {
      const res = await api("/api/demo", { method: "POST" });
      selectedId = res.id;
      showToast(`Демо-пакет #${res.id} жасалды.`, "ok");
      await loadAll();
    }

    async function runApply(id, dryRun, profile) {
      try {
        await saveEdits(true);
        showToast(`Playwright іске қосылды (${profile}${dryRun ? ", dry-run" : ""})... Браузерді және терминалды тексеріңіз.`);
        const res = await api(`/api/batches/${id}/apply`, {
          method: "POST",
          body: JSON.stringify({ dry_run: dryRun, profile })
        });
        showToast(res.message, "ok");
        setTimeout(loadAll, 2500);
      } catch (err) {
        showToast(err.message, "error");
      }
    }

    function openTextModal() { document.getElementById("textModal").classList.add("show"); }
    function closeTextModal() { document.getElementById("textModal").classList.remove("show"); }

    async function submitQuickText() {
      const text = document.getElementById("quickText").value.trim();
      if (!text) return;
      try {
        const res = await api("/api/from-text", { method: "POST", body: JSON.stringify({ text }) });
        closeTextModal();
        document.getElementById("quickText").value = "";
        selectedId = res.id;
        showToast(`#${res.id} пакеті кезекке қосылды.`, "ok");
        await loadAll();
      } catch (err) {
        showToast(err.message, "error");
      }
    }

    loadAll();
    setInterval(loadAll, 15000);
  </script>
</body>
</html>
"""


def _batch_to_json(batch: GradeBatch) -> dict[str, Any]:
    photo_exists = bool(batch.photo_path) and Path(batch.photo_path).exists()
    return {
        "id": batch.id,
        "class_name": batch.class_name,
        "subject": batch.subject,
        "lesson_date": batch.lesson_date,
        "grade_type": batch.grade_type,
        "max_points": batch.max_points,
        "source": batch.source,
        "has_photo": photo_exists,
        "status": batch.status,
        "warnings": batch.warnings,
        "notes": batch.notes,
        "entries": [e.to_dict() for e in batch.entries],
        "created_at": batch.created_at,
        "updated_at": batch.updated_at,
    }


def run_dashboard(settings: Settings) -> None:
    db = QueueDB(settings.db_path)
    photos_root = settings.photos_dir.resolve()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def _send_json(self, data: Any, status: int = 200) -> None:
            raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _read_json(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0") or 0)
            body = self.rfile.read(length) if length > 0 else b"{}"
            return json.loads(body.decode("utf-8") or "{}")

        def do_GET(self) -> None:  # noqa: N802
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path

            if path in ("/", "/index.html"):
                raw = DASHBOARD_HTML.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return

            if path == "/api/batches":
                batches = [_batch_to_json(b) for b in db.list_batches(limit=50)]
                logs = db.get_audit_logs(limit=25)
                self._send_json({"batches": batches, "logs": logs})
                return

            if path.startswith("/api/batches/") and path.endswith("/photo"):
                parts = path.strip("/").split("/")
                if len(parts) == 4 and parts[2].isdigit():
                    batch = db.get_batch(int(parts[2]))
                    if not batch or not batch.photo_path:
                        self._send_json({"error": "Фото жоқ"}, 404)
                        return
                    img_path = Path(batch.photo_path).resolve()
                    if not str(img_path).startswith(str(photos_root)) or not img_path.exists():
                        self._send_json({"error": "Фото қолжетімсіз"}, 404)
                        return
                    mime, _ = mimetypes.guess_type(str(img_path))
                    data = img_path.read_bytes()
                    self.send_response(200)
                    self.send_header("Content-Type", mime or "image/jpeg")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return

            self._send_json({"error": "Табылмады"}, 404)

        def do_POST(self) -> None:  # noqa: N802
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path

            try:
                if path == "/api/demo":
                    demo = create_demo_batch()
                    bid = db.create_batch(demo)
                    self._send_json({"id": bid}, 201)
                    return

                if path == "/api/from-text":
                    payload = self._read_json()
                    batch = parse_text_grades(str(payload.get("text", "")))
                    if not batch.entries:
                        self._send_json({"error": "Баға тізімі танылмады"}, 400)
                        return
                    batch.status = "pending"
                    bid = db.create_batch(batch)
                    self._send_json({"id": bid}, 201)
                    return

                if path.startswith("/api/batches/") and path.endswith("/apply"):
                    parts = path.strip("/").split("/")
                    if len(parts) == 4 and parts[2].isdigit():
                        bid = int(parts[2])
                        batch = db.get_batch(bid)
                        if not batch:
                            self._send_json({"error": "Пакет табылмады"}, 404)
                            return
                        payload = self._read_json()
                        dry_run = bool(payload.get("dry_run", False))
                        profile = str(payload.get("profile", settings.mektep_profile))
                        if profile not in ("mektep", "mock"):
                            self._send_json({"error": "Жарамсыз профиль"}, 400)
                            return

                        from .watcher import BROWSER_PROFILE_LOCK

                        if not BROWSER_PROFILE_LOCK.acquire(blocking=False):
                            self._send_json(
                                {"error": "Браузер қазір басқа пакетті толтырып жатыр. Сәл күтіңіз."},
                                409,
                            )
                            return

                        def _worker() -> None:
                            try:
                                adapter = MektepJournalAdapter(settings, profile_name=profile, headless=False)
                                adapter.apply_batch(
                                    batch,
                                    db=db,
                                    dry_run=dry_run,
                                    auto_save=False,
                                    interactive=True,
                                    require_confirm=True,
                                )
                            finally:
                                BROWSER_PROFILE_LOCK.release()

                        t = threading.Thread(target=_worker, daemon=True)
                        t.start()
                        self._send_json(
                            {
                                "ok": True,
                                "message": (
                                    f"#{bid} пакеті үшін Chromium іске қосылды ({profile}). "
                                    "Терминалда сәйкестікті растап жалғастырыңыз."
                                ),
                            }
                        )
                        return
            except Exception as exc:
                self._send_json({"error": str(exc)}, 500)
                return

            self._send_json({"error": "Табылмады"}, 404)

        def do_PUT(self) -> None:  # noqa: N802
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            parts = path.strip("/").split("/")
            if len(parts) == 3 and parts[0] == "api" and parts[1] == "batches" and parts[2].isdigit():
                bid = int(parts[2])
                batch = db.get_batch(bid)
                if not batch:
                    self._send_json({"error": "Пакет табылмады"}, 404)
                    return
                payload = self._read_json()
                batch.class_name = str(payload.get("class_name", batch.class_name)).strip()
                batch.subject = str(payload.get("subject", batch.subject)).strip()
                batch.lesson_date = normalize_date_str(str(payload.get("lesson_date", batch.lesson_date)))
                batch.grade_type = normalize_grade_type(str(payload.get("grade_type", batch.grade_type)))
                raw_entries = payload.get("entries", [])
                entries: list[GradeEntry] = []
                warnings: list[str] = []
                for item in raw_entries:
                    name = str(item.get("student_name", "")).strip()
                    grade = normalize_grade_value(item.get("grade", ""))
                    if not name:
                        continue
                    entries.append(
                        GradeEntry(
                            student_name=name,
                            grade=grade,
                            confidence=float(item.get("confidence", 1.0) or 1.0),
                            note=str(item.get("note", "")).strip(),
                        )
                    )
                    ok, msg = validate_grade(grade, batch.grade_type, batch.max_points)
                    if not ok:
                        warnings.append(f"{name}: {msg}")
                batch.entries = entries
                batch.warnings = warnings
                if batch.status == "draft":
                    batch.status = "pending"
                db.update_batch(batch)
                db.log("edited_in_web", f"entries={len(entries)}", batch_id=bid)
                self._send_json({"ok": True})
                return
            self._send_json({"error": "Табылмады"}, 404)

        def do_DELETE(self) -> None:  # noqa: N802
            parsed = urllib.parse.urlparse(self.path)
            parts = parsed.path.strip("/").split("/")
            if len(parts) == 3 and parts[0] == "api" and parts[1] == "batches" and parts[2].isdigit():
                deleted = db.delete_batch(int(parts[2]))
                self._send_json({"ok": deleted}, 200 if deleted else 404)
                return
            self._send_json({"error": "Табылмады"}, 404)

    server = ThreadingHTTPServer((settings.dashboard_host, settings.dashboard_port), Handler)
    url = f"http://{settings.dashboard_host}:{settings.dashboard_port}"
    print(f"🌐 Локалды веб-панель іске қосылды: {url}")
    print("Тоқтату үшін Ctrl+C басыңыз.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nПанель тоқтатылды.")
        server.server_close()
