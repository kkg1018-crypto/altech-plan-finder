"""로컬 서버 화면을 모바일 뷰포트로 캡처해 미리보기 PNG를 만든다.

사용:
    python3 scripts/screenshot.py http://127.0.0.1:5000/ preview.png [fee] [data_band] [mno] [style]
"""

from __future__ import annotations

import sys

from playwright.sync_api import sync_playwright


def main() -> None:
    url = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:5000/"
    out = sys.argv[2] if len(sys.argv) > 2 else "preview.png"
    fee = sys.argv[3] if len(sys.argv) > 3 else "65000"
    data_band = sys.argv[4] if len(sys.argv) > 4 else "10to15"
    mno = sys.argv[5] if len(sys.argv) > 5 else "ALL"
    style = sys.argv[6] if len(sys.argv) > 6 else "lifetime"

    with sync_playwright() as p:
        browser = p.chromium.launch()
        context = browser.new_context(
            viewport={"width": 390, "height": 844},
            device_scale_factor=2,
            is_mobile=True,
            has_touch=True,
            locale="ko-KR",
        )
        page = context.new_page()
        errors: list[str] = []
        page.on("console", lambda m: errors.append(f"console.{m.type}: {m.text}") if m.type == "error" else None)
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))

        page.goto(url, wait_until="networkidle")
        page.evaluate(
            """(cfg) => {
                const input = document.getElementById('fee-input');
                input.value = Number(cfg.fee).toLocaleString('ko-KR');
                input.dispatchEvent(new Event('input', { bubbles: true }));
                document.querySelectorAll('#data-options [data-value]').forEach(b => {
                    if (b.getAttribute('data-value') === cfg.band) b.click();
                });
                document.querySelectorAll('#mno-options [data-value]').forEach(b => {
                    if (b.getAttribute('data-value') === cfg.mno) b.click();
                });
                document.querySelectorAll('#style-options [data-value]').forEach(b => {
                    if (b.getAttribute('data-value') === cfg.style) b.click();
                });
            }""",
            {"fee": fee, "band": data_band, "mno": mno, "style": style},
        )
        page.click("#submit-btn")
        page.wait_for_selector(".plan-card.rank-1", timeout=25000)
        page.wait_for_timeout(1200)
        page.screenshot(path=out, full_page=True)
        # 결과 카드만 따로 한 장
        card = page.query_selector(".plan-card.rank-1")
        if card:
            card.screenshot(path=out.replace(".png", "-card.png"))
        print("saved", out, "| console/page errors:", errors or "none")
        browser.close()


if __name__ == "__main__":
    main()
