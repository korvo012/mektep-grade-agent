"""mektep.edu.kz журналының нақты DOM құрылымын зерттеп, selectors.json-ды баптау көмекшісі."""

from __future__ import annotations

import json
from .config import Settings


def run_calibration(settings: Settings) -> None:
    try:
        from playwright.sync_api import sync_playwright  # type: ignore
    except ImportError as exc:
        raise RuntimeError(
            "playwright орнатылмаған. Іске қосыңыз: pip install playwright && playwright install chromium"
        ) from exc

    settings.ensure_dirs()
    print("\n=== Mektep.edu.kz селектор калибрлеу көмекшісі ===")
    print("1) Ашылған браузерде mektep.edu.kz-ке ӨЗІҢІЗ кіріңіз.")
    print("2) Кез келген сыныптың электронды журнал кестесін ашыңыз.")

    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(
            user_data_dir=str(settings.browser_profile_dir),
            headless=False,
            viewport={"width": 1366, "height": 860},
        )
        page = context.pages[0] if context.pages else context.new_page()
        page.goto(settings.mektep_url, wait_until="domcontentloaded")
        input("3) Журнал кестесі ашылған кезде Enter басыңыз... ")

        info = page.evaluate(
            """() => {
                const tables = Array.from(document.querySelectorAll('table')).map((t, idx) => {
                    const headers = Array.from(t.querySelectorAll('thead th, thead td')).slice(0, 12).map(el => el.innerText.trim());
                    const rows = t.querySelectorAll('tbody tr').length;
                    const firstRowCells = Array.from(t.querySelectorAll('tbody tr:first-child td')).slice(0, 6).map(td => ({
                        cls: td.className,
                        text: td.innerText.trim().slice(0, 30),
                        hasInput: !!td.querySelector('input, select, textarea, [contenteditable="true"]')
                    }));
                    return { idx, id: t.id, className: t.className, rows, headers, firstRowCells };
                });
                const saveButtons = Array.from(document.querySelectorAll('button, input[type="submit"], a')).filter(el => {
                    const txt = (el.innerText || el.value || '').toLowerCase();
                    return txt.includes('сақта') || txt.includes('сохран') || txt.includes('save');
                }).map(el => ({ tag: el.tagName.toLowerCase(), id: el.id, className: el.className, text: (el.innerText || el.value || '').trim().slice(0, 40) }));
                return { url: location.href, title: document.title, tables, saveButtons };
            }"""
        )

        out_path = settings.data_dir / "calibration_snapshot.json"
        out_path.write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")

        print(f"\nURL: {info['url']}")
        print(f"Табылған кестелер саны: {len(info['tables'])}")
        for t in info["tables"]:
            print(f"  - Table #{t['idx']}: id={t['id']!r}, class={t['className']!r}, rows={t['rows']}")
            print(f"    headers: {t['headers'][:8]}")
        print(f"Табылған «Сақтау» батырмалары: {info['saveButtons']}")
        print(f"\n📄 Толық snapshot сақталды: {out_path}")
        print(f"Осы деректерді {settings.selectors_path} файлындағы 'mektep' профиліне қоюыңызға болады.")
        context.close()
