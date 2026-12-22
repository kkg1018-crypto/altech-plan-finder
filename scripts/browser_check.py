"""헤드리스 브라우저로 24개월 비교 탭의 실시간 재계산을 검증하고 스크린샷을 남긴다.

검증 항목:
- 맨 위 '지금 내는 월 통신비' ↔ 이통사 월 요금 자동 연동 / 직접 수정 시 연동 해제·재연동
- 기종 선택 시 자급제 최저가(최저가 판매처 실제 구매가) + 이통사 출고가 자동 반영
- 약정 유형(공시지원금 vs 선택약정 25%) 상호 배타 전환 + 계산식 숫자 검산
- 할부이자 5.9%(24개월 단리)는 할부원금에만 적용
- 탭 2·3 계산, 모바일/데스크톱 스크린샷, 오버플로우·콘솔 오류 확인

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


def digits(text: str) -> int:
    return int(re.sub(r"[^0-9]", "", text or "0") or "0")


def set_money(page, selector: str, value: int) -> None:
    page.fill(selector, "")
    page.type(selector, str(value), delay=3)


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
        plan24 = digits(plan_text.split("24개월")[-1])

        # ---------- 기본값: 맨 위 통신비 60,000 ↔ 이통사 월 요금 연동
        assert page.input_value("#fee-input") == "60,000"
        assert page.input_value("#c24-carrier-fee") == "60,000", page.input_value("#c24-carrier-fee")
        note = page.inner_text("#panel-device [data-fee-note]")
        assert "연동 중" in note and "60,000원" in note, note
        out = page.inner_text("#c24-out-device")
        assert won(1_200_000 + plan24) in out, out
        assert won(800_000 + 60_000 * 24) in out, out
        print("default linked ok")

        # ---------- 맨 위 통신비 79,000 입력 → 이통사 월 요금(탭 1·2·3) 자동 연동
        page.fill("#fee-input", "79000")
        assert page.input_value("#c24-carrier-fee") == "79,000", page.input_value("#c24-carrier-fee")
        assert page.input_value("#c24-t2-fee") == "79,000"
        assert page.input_value("#c24-t3-fee") == "79,000"
        out = page.inner_text("#c24-out-device")
        assert won(800_000 + 79_000 * 24) in out, out
        for tab_fee in ("#c24-t2-fee", "#c24-t3-fee"):
            assert page.input_value(tab_fee) == "79,000", (tab_fee, page.input_value(tab_fee))
        print("top fee -> carrier fee link ok (79,000)")

        # ---------- 기종 선택: 갤럭시 S26 플러스
        page.click("#device-search-toggle")
        page.wait_for_selector("#device-results .device-item", timeout=20000)
        page.fill("#device-query", "갤럭시 S26 플러스")
        page.click("#device-search-btn")
        page.wait_for_selector("#device-results .device-item[data-sku='GALAXY_S26_PLUS']", timeout=20000)
        item = page.query_selector("#device-results .device-item[data-sku='GALAXY_S26_PLUS']")
        list_price = digits(item.get_attribute("data-price"))
        list_retail = digits(item.get_attribute("data-retail"))
        print("list item price/retail:", list_price, list_retail)
        item.click()
        # 상세(최저가 판매처) 로드 후 대표가보다 낮은 실제 구매가로 입력창이 갱신된다
        page.wait_for_function(
            "() => document.getElementById('c24-device-price').value.replace(/[^0-9]/g,'') === '1338940'",
            timeout=20000,
        )
        assert page.input_value("#c24-carrier-retail") == "1,452,000", page.input_value("#c24-carrier-retail")
        detail = page.inner_text("#device-detail")
        print("device detail:", detail.replace("\n", " | "))
        assert "쿠팡 최저가 1,338,940원을 입력했어요" in detail, detail
        assert "1,409,300원" in detail, detail  # 모요 대표 최저가와 다르다는 안내
        assert "이통사 출고가 1,452,000원" in detail, detail
        price_note = page.inner_text("#device-price-note")
        assert "쿠팡 최저가 1,338,940원" in price_note, price_note
        out = page.inner_text("#c24-out-device")
        assert won(1_338_940 + plan24) in out, out
        assert "자급제 단말기 1,338,940원 (쿠팡 최저가)" in out, out
        assert won(1_452_000 + 79_000 * 24) in out, out  # 공시지원금 0 기본
        assert "출고가 1,452,000원 − 공시지원금 0원 = 할부원금 1,452,000원" in page.inner_text("#c24-device-calc")
        print("device pick: lowest vendor price + carrier retail auto ok")

        # ---------- 공시지원금 모드: 공시지원금 500,000 → 할부원금 952,000
        assert page.is_visible("#c24-subsidy-field")
        set_money(page, "#c24-carrier-subsidy", 500000)
        calc_text = page.inner_text("#c24-device-calc")
        assert "출고가 1,452,000원 − 공시지원금 500,000원 = 할부원금 952,000원" in calc_text, calc_text
        out = page.inner_text("#c24-out-device")
        carrier_device = 1_452_000 - 500_000
        carrier_total = carrier_device + 79_000 * 24
        assert won(carrier_total) in out, out
        assert "단말기 할부원금 952,000원" in out, out
        assert "출고가 1,452,000원 − 공시지원금 500,000원" in out, out
        print("subsidy mode ok:", carrier_total)

        # 할부이자 5.9% (24개월 단리) = 할부원금 × 0.118
        page.check("#c24-installment")
        interest = round(carrier_device * 0.059 * 2)
        carrier_total_i = carrier_device + interest + 79_000 * 24
        out = page.inner_text("#c24-out-device")
        assert won(carrier_total_i) in out, (carrier_total_i, out)
        assert "이자 " + won(interest) in out, out
        print("subsidy + installment ok:", carrier_total_i, "interest", interest)

        # ---------- 선택약정 25% 모드로 전환 (공시지원금 상호 배타)
        page.click("[data-c24-contract='sel25']")
        assert page.get_attribute("[data-c24-contract='sel25']", "aria-pressed") == "true"
        assert page.get_attribute("[data-c24-contract='subsidy']", "aria-pressed") == "false"
        assert not page.is_visible("#c24-subsidy-field"), "선택약정 모드에서 공시지원금 입력칸이 보이면 안 됨"
        assert page.query_selector("#c24-sel25") is None, "예전 중복 체크박스(#c24-sel25)가 남아 있음"
        calc_text = page.inner_text("#c24-device-calc")
        assert "선택약정 25% · 단말기 할인 없음 → 할부원금 1,452,000원" in calc_text, calc_text
        monthly25 = round(79_000 * 0.75)
        interest25 = round(1_452_000 * 0.059 * 2)
        out = page.inner_text("#c24-out-device")
        assert "월 79,000원 → " + won(monthly25) in out, out
        assert won(1_452_000 + interest25 + monthly25 * 24) in out, out
        assert "952,000원" not in out, "선택약정 모드에서 공시지원금 할인이 적용되면 안 됨"
        print("sel25 mode ok (with installment):", 1_452_000 + interest25 + monthly25 * 24)

        page.uncheck("#c24-installment")
        carrier_total_sel25 = 1_452_000 + monthly25 * 24
        out = page.inner_text("#c24-out-device")
        assert won(carrier_total_sel25) in out, out
        print("sel25 mode ok (no installment):", carrier_total_sel25)
        print("VERIFY S26 PLUS 24M TOTALS | subsidy(500k):", carrier_total, "+interest:", carrier_total_i,
              "| sel25:", carrier_total_sel25, "+interest:", 1_452_000 + interest25 + monthly25 * 24)

        # 공시지원금 모드로 복귀 시 입력값 유지 확인
        page.click("[data-c24-contract='subsidy']")
        assert page.is_visible("#c24-subsidy-field")
        assert "할부원금 952,000원" in page.inner_text("#c24-device-calc")
        page.check("#c24-installment")
        page.uncheck("#c24-installment")

        # ---------- 탭 2: 이통사 요금제 vs 알뜰폰 요금제 (+ 직접 수정 시 연동 해제/재연동)
        page.click("#tab-plan")
        out = page.inner_text("#c24-out-plan")
        assert won(79_000 * 24) in out, out
        set_money(page, "#c24-t2-fee", 85000)
        out = page.inner_text("#c24-out-plan")
        assert won(85_000 * 24) in out, out
        note = page.inner_text("#panel-plan [data-fee-note]")
        assert "직접 입력" in note and "다시 연동" in note, note
        # 맨 위 통신비를 바꿔도 직접 수정한 값은 유지된다
        page.fill("#fee-input", "50000")
        assert page.input_value("#c24-carrier-fee") == "85,000", page.input_value("#c24-carrier-fee")
        assert page.input_value("#c24-t3-fee") == "85,000"
        print("manual carrier fee stays:", page.input_value("#c24-t2-fee"))
        # 다시 연동 버튼 → 맨 위 통신비(50,000)로 복귀
        page.click("#panel-plan [data-c24-relink]")
        assert page.input_value("#c24-carrier-fee") == "50,000", page.input_value("#c24-carrier-fee")
        assert "연동 중" in page.inner_text("#panel-plan [data-fee-note]")
        # 맨 위 통신비 79,000으로 복귀 → 다시 연동
        page.fill("#fee-input", "79000")
        assert page.input_value("#c24-carrier-fee") == "79,000"
        set_money(page, "#c24-addon", 10000)
        out = page.inner_text("#c24-out-plan")
        assert won(89_000 * 24) in out, out
        assert "이통사 요금제" in out and "1위" in out
        print("tab2 ok")

        # ---------- 탭 3
        page.click("#tab-bundle")
        out = page.inner_text("#c24-out-bundle")
        carrier_net = 79_000 - 20_000
        assert won(carrier_net * 24) in out, out
        assert "즉시 이득" in out, out
        set_money(page, "#c24-onetime", 100000)
        out = page.inner_text("#c24-out-bundle")
        monthly_saving = carrier_net - plan24 / 24
        be = math.ceil(100_000 / monthly_saving) if monthly_saving > 0 else None
        assert f"{be}개월째" in out, (be, out)
        print("tab3 break-even:", be)

        page.click("[data-c24-choice='internet_change'][data-value='reduce']")
        set_money(page, "#c24-internet-amount", 15000)
        out = page.inner_text("#c24-out-bundle")
        monthly_saving2 = carrier_net - (plan24 / 24 + 15_000)
        if monthly_saving2 > 0:
            be2 = math.ceil(100_000 / monthly_saving2)
            assert f"{be2}개월째" in out, (be2, out)
            print("tab3 reduce break-even:", be2)
        else:
            assert "없음" in out, out
        page.click("[data-c24-choice='internet_change'][data-value='keep']")
        set_money(page, "#c24-onetime", 0)

        # ---------- 모바일 오버플로우 확인
        overflow = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
        assert overflow <= 1, f"mobile horizontal overflow {overflow}px"
        print("mobile overflow px:", overflow)

        # ---------- 스크린샷 (모바일 390×844)
        page.click("#tab-device")
        page.click("[data-c24-contract='subsidy']")
        set_money(page, "#c24-carrier-subsidy", 500000)
        page.locator("#compare24").screenshot(path=f"{out_dir}/mobile-tab1-subsidy.png")
        page.click("[data-c24-contract='sel25']")
        page.locator("#compare24").screenshot(path=f"{out_dir}/mobile-tab1-sel25.png")
        page.click("[data-c24-contract='subsidy']")
        page.screenshot(path=f"{out_dir}/mobile-page.png", full_page=True)

        print("console/page errors:", errors or "none")
        assert not errors, errors
        ctx.close()

        # ---------- 데스크톱 1280×800
        ctx2 = browser.new_context(viewport={"width": 1280, "height": 800}, locale="ko-KR")
        page2 = ctx2.new_page()
        errors2: list[str] = []
        page2.on("console", lambda m: errors2.append(f"console.{m.type}: {m.text}") if m.type == "error" else None)
        page2.on("pageerror", lambda e: errors2.append(f"pageerror: {e}"))
        page2.goto(url, wait_until="networkidle")
        page2.wait_for_selector("#c24-plan-pick .plan-pick-btn", timeout=25000)
        page2.click("#device-search-toggle")
        page2.wait_for_selector("#device-results .device-item", timeout=20000)
        page2.fill("#device-query", "갤럭시 S26 플러스")
        page2.click("#device-search-btn")
        page2.wait_for_selector("#device-results .device-item[data-sku='GALAXY_S26_PLUS']", timeout=20000)
        page2.click("#device-results .device-item[data-sku='GALAXY_S26_PLUS']")
        page2.wait_for_function(
            "() => document.getElementById('c24-device-price').value.replace(/[^0-9]/g,'') === '1338940'",
            timeout=20000,
        )
        set_money(page2, "#c24-carrier-subsidy", 500000)
        page2.locator("#compare24").scroll_into_view_if_needed()
        page2.locator("#compare24").screenshot(path=f"{out_dir}/desktop-tab1-subsidy.png")
        page2.screenshot(path=f"{out_dir}/desktop-page.png")
        overflow2 = page2.evaluate("document.documentElement.scrollWidth - window.innerWidth")
        assert overflow2 <= 1, f"desktop horizontal overflow {overflow2}px"
        print("desktop overflow px:", overflow2)
        print("desktop console/page errors:", errors2 or "none")
        assert not errors2, errors2
        ctx2.close()
        browser.close()
        print("BROWSER CHECK OK")


if __name__ == "__main__":
    main()
