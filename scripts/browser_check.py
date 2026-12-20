"""헤드리스 브라우저로 24개월 비교 탭의 실시간 재계산을 검증하고 스크린샷을 남긴다.

사용:
    python3 scripts/browser_check.py http://127.0.0.1:5000/ [out_dir]
"""

from __future__ import annotations

import math
import re
import sys

from playwright.sync_api import sync_playwright


def won(n: int) -> str:
    return f"{round(n):,}원"


def main() -> None:
    url = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:5000/"
    out_dir = sys.argv[2] if len(sys.argv) > 2 else "."

    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(
            viewport={"width": 390, "height": 844},
            device_scale_factor=2,
            is_mobile=True,
            has_touch=True,
            locale="ko-KR",
        )
        page = ctx.new_page()
        errors: list[str] = []
        page.on("console", lambda m: errors.append(f"console.{m.type}: {m.text}") if m.type == "error" else None)
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))

        page.goto(url, wait_until="networkidle")
        page.wait_for_selector("#c24-plan-pick .plan-pick-btn", timeout=25000)

        # 1위 알뜰폰 24개월 총액 읽기
        plan_text = page.inner_text("#c24-plan-pick .plan-pick-btn[aria-pressed='true'] .pp-price")
        print("selected plan price:", plan_text)
        plan24 = int(re.sub(r"[^0-9]", "", plan_text.split("24개월")[-1]))

        def set_money(selector: str, value: int) -> None:
            page.fill(selector, "")
            page.type(selector, str(value), delay=5)

        # ---------- 탭 1
        out = page.inner_text("#c24-out-device")
        value_total = 1_200_000 + plan24
        carrier_total = 800_000 + 60_000 * 24
        assert won(value_total) in out, out
        assert won(carrier_total) in out, out
        assert "자급제 + 알뜰폰이" in out
        print("tab1 default verdict:", out.splitlines()[0:3])

        page.check("#c24-installment")
        out = page.inner_text("#c24-out-device")
        carrier_total_i = 800_000 + round(800_000 * 0.059 * 2) + 60_000 * 24
        assert won(carrier_total_i) in out, out
        print("tab1 +installment:", carrier_total_i)

        page.check("#c24-sel25")
        out = page.inner_text("#c24-out-device")
        carrier_total_s = 800_000 + round(800_000 * 0.059 * 2) + 45_000 * 24
        assert won(carrier_total_s) in out, out
        print("tab1 +sel25:", carrier_total_s)

        set_money("#c24-device-price", 500_000)
        out = page.inner_text("#c24-out-device")
        assert won(500_000 + plan24) in out, out

        # 자급제 검색 드로어
        page.click("#device-search-toggle")
        page.wait_for_selector("#device-results .device-item", timeout=20000)
        first_item = page.query_selector("#device-results .device-item")
        first_price = int(first_item.get_attribute("data-price"))
        first_item.click()
        page.wait_for_function("document.getElementById('c24-device-price').value.replace(/[^0-9]/g,'') !== ''", timeout=5000)
        price_val = int(re.sub(r"[^0-9]", "", page.input_value("#c24-device-price")))
        assert price_val == first_price, (price_val, first_price)
        print("device picked price:", price_val)
        page.wait_for_selector("#device-detail a", timeout=15000)

        # ---------- 탭 2
        page.click("#tab-plan")
        out = page.inner_text("#c24-out-plan")
        assert won(60_000 * 24) in out, out
        set_money("#c24-addon", 10_000)
        out = page.inner_text("#c24-out-plan")
        assert won(70_000 * 24) in out, out
        assert "이통사 요금제" in out and "1위" in out
        print("tab2 ok")

        # ---------- 탭 3
        page.click("#tab-bundle")
        out = page.inner_text("#c24-out-bundle")
        carrier_net = 60_000 - 20_000
        assert won(carrier_net * 24) in out, out
        assert "즉시 이득" in out, out
        set_money("#c24-onetime", 100_000)
        out = page.inner_text("#c24-out-bundle")
        monthly_saving = carrier_net - plan24 / 24
        be = math.ceil(100_000 / monthly_saving) if monthly_saving > 0 else None
        assert f"{be}개월째" in out, (be, out)
        print("tab3 break-even:", be)

        page.click("[data-c24-choice='internet_change'][data-value='reduce']")
        set_money("#c24-internet-amount", 15_000)
        out = page.inner_text("#c24-out-bundle")
        monthly_saving2 = carrier_net - (plan24 / 24 + 15_000)
        if monthly_saving2 > 0:
            be2 = math.ceil(100_000 / monthly_saving2)
            assert f"{be2}개월째" in out, (be2, out)
            print("tab3 reduce break-even:", be2)
        else:
            assert "없음" in out, out

        # 이통사가 유리한 경우
        set_money("#c24-t3-fee", 2000)
        set_money("#c24-bundle", 0)
        page.click("[data-c24-choice='internet_change'][data-value='keep']")
        out = page.inner_text("#c24-out-bundle")
        assert "이통사가" in out or "이통사 유지" in out or "이통사" in out, out
        assert "없음" in out, out
        print("tab3 carrier-win case ok")

        # 되돌리기 (스크린샷용 기본값)
        set_money("#c24-t3-fee", 60000)
        set_money("#c24-bundle", 20000)
        page.click("[data-c24-choice='internet_change'][data-value='keep']")
        set_money("#c24-onetime", 0)

        # 스크린샷: 탭1/탭2/탭3 + 전체
        page.click("#tab-device")
        set_money("#c24-device-price", 1_200_000)
        page.uncheck("#c24-installment")
        page.uncheck("#c24-sel25")
        set_money("#c24-carrier-device", 800000)
        page.locator("#compare24").screenshot(path=f"{out_dir}/preview-tab1.png")
        page.click("#tab-plan")
        page.locator("#compare24").screenshot(path=f"{out_dir}/preview-tab2.png")
        page.click("#tab-bundle")
        page.locator("#compare24").screenshot(path=f"{out_dir}/preview-tab3.png")

        print("console/page errors:", errors or "none")
        assert not errors, errors
        browser.close()
        print("BROWSER CHECK OK")


if __name__ == "__main__":
    main()
