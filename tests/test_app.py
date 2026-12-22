"""알테크 알뜰폰 1분 계산기 단위·통합 테스트 (unittest).

실행:
    python3 -m unittest discover -s tests -v
    RUN_LIVE_TESTS=1 python3 -m unittest discover -s tests -v   # 모요 실시간 API 포함
"""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import app as app_module  # noqa: E402
from affiliates import (  # noqa: E402
    find_carrier_affiliate,
    load_config,
    resolve_unlocked_phone_link,
    resolve_usim_link,
)


SAMPLE_PLAN = {
    "plan_id": 12283,
    "name": "내맘대로S(200+5GB)",
    "operator": {"operator_id": 34, "name": "이야기모바일"},
    "mno": "SKT",
    "network": "LTE",
    "data": {
        "unlimited": False,
        "basic_gb": 5.0,
        "after_limit_policy": "BILLING",
        "after_limit_policy_label": "추가 과금",
    },
    "voice": {"unlimited": False, "minutes": 200.0},
    "messages": {"unlimited": False, "count": 200.0},
    "fee": {
        "phases": [
            {"start_month": 1, "end_month": 12, "monthly_fee": {"amount": 10, "currency": "KRW"}, "discount_type": "PERIOD"},
            {"start_month": 13, "monthly_fee": {"amount": 4800, "currency": "KRW"}, "discount_type": "LIFETIME"},
        ],
        "monthly_fee_after_discount": {"amount": 4800, "currency": "KRW"},
        "discount_type": "LIFETIME",
        "discount_type_label": "평생 할인",
        "discount_ends_after_month": 12,
        "fee_increase_after_discount": {"amount": 4790, "currency": "KRW"},
        "total_12_months": {"amount": 120, "currency": "KRW"},
        "total_24_months": {"amount": 57720, "currency": "KRW"},
    },
    "paybacks": [],
    "gift_totals": [],
    "join_conditions": {"esim_supported": True, "minor_allowed": False, "foreigner_allowed": False},
    "price_checked_at": "2026-12-20T21:06:06.490488433+09:00",
    "url": "https://www.moyoplan.com/plans/12283?utm_source=ai_public&utm_medium=ai_agent",
    "summary": "SKT LTE · 데이터 5GB · 월 10원",
    "benefits": {
        "tethering": {"status": "CONTACT_OPERATOR", "status_label": "통신사에 문의"},
        "usim_fee_status": "PAID",
        "usim_fee_status_label": "유료",
        "roaming_supported": True,
    },
}


class FakeMoyo:
    """테스트용 가짜 모요 클라이언트."""

    def __init__(self, plans=None, apply_url_template="https://moyoplan.com/apply/{plan_id}"):
        self.plans = plans if plans is not None else [SAMPLE_PLAN]
        self.apply_url_template = apply_url_template
        self.search_calls: list[dict] = []
        self.apply_calls: list[int] = []

    def search_mobile_plans(self, **arguments):
        self.search_calls.append(arguments)
        return {
            "plans": self.plans,
            "has_more": False,
            "price_checked_at": "2026-12-20T21:06:06+09:00",
        }

    def get_mobile_plan_apply_link(self, plan_id):
        self.apply_calls.append(plan_id)
        return {"plan_id": plan_id, "apply_url": self.apply_url_template.format(plan_id=plan_id)}

    def call_tool(self, name, arguments=None, use_cache=True):
        if name == "search_unlocked_phones":
            q = (arguments or {}).get("device")
            if q:
                return {
                    "device": q,
                    "matched_count": 1,
                    "phones": [
                        {
                            "sku_code": "GALAXY_S26",
                            "name": "갤럭시 S26",
                            "retail_price": {"amount": 1155000, "currency": "KRW"},
                            "lowest_price": {"amount": 999000, "currency": "KRW"},
                            "discount_rate": 14,
                            "discount_amount": {"amount": 156000, "currency": "KRW"},
                            "storage_price": None,
                        }
                    ],
                }
            return {
                "device": None,
                "matched_count": 1,
                "phones": [
                    {
                        "sku_code": "IPHONE17",
                        "name": "아이폰17",
                        "retail_price": {"amount": 1450000, "currency": "KRW"},
                        "lowest_price": {"amount": 1349950, "currency": "KRW"},
                        "discount_rate": 6,
                        "discount_amount": {"amount": 100050, "currency": "KRW"},
                        "storage_price": None,
                    }
                ],
            }
        if name == "get_unlocked_phone":
            return {
                "phone": {
                    "sku_code": "GALAXY_S26",
                    "name": "갤럭시 S26",
                    "retail_price": {"amount": 1155000, "currency": "KRW"},
                    "lowest_price": {"amount": 999000, "currency": "KRW"},
                    "discount_rate": 14,
                    "discount_amount": {"amount": 156000, "currency": "KRW"},
                },
                "storage_prices": [
                    {"storage": "256GB", "retail_price": {"amount": 1155000}, "lowest_price": {"amount": 999000}}
                ],
                "storages": [
                    {
                        "storage": "256GB",
                        "offers": [
                            {"seller": "G마켓", "color": "블랙", "sale_price": {"amount": 1010000}, "coupon_price": {"amount": 999000},
                             "max_benefit_price": {"amount": 999000}, "purchase_available": True, "shipping_fee": None,
                             "delivery_expected_on": "2026-12-22", "url": "https://example.com/offer1"},
                            {"seller": "11번가", "color": "블랙", "sale_price": {"amount": 1050000}, "coupon_price": {"amount": 1050000},
                             "max_benefit_price": {"amount": 1050000}, "purchase_available": True, "shipping_fee": {"amount": 0},
                             "delivery_expected_on": None, "url": "https://example.com/offer2"},
                            {"seller": "품절몰", "color": "블랙", "sale_price": {"amount": 900000}, "coupon_price": {"amount": 900000},
                             "max_benefit_price": {"amount": 900000}, "purchase_available": False, "shipping_fee": None,
                             "delivery_expected_on": None, "url": "https://example.com/offer3"},
                        ],
                    }
                ],
            }
        raise AssertionError(f"unexpected tool {name}")


class CalcHelpersTest(unittest.TestCase):
    def test_compute_total_12_months_uses_phases(self):
        phases = app_module._phase_list(SAMPLE_PLAN["fee"])
        self.assertEqual(app_module.compute_total_12_months(phases), 120)

    def test_compute_total_12_months_period_then_higher_fee(self):
        phases = [
            {"start_month": 1, "end_month": 4, "monthly_fee": 80},
            {"start_month": 5, "end_month": None, "monthly_fee": 5500},
        ]
        self.assertEqual(app_module.compute_total_12_months(phases), 4 * 80 + 8 * 5500)
        self.assertEqual(app_module.compute_total_24_months(phases), 4 * 80 + 20 * 5500)

    def test_compute_total_24_months_uses_phases(self):
        phases = app_module._phase_list(SAMPLE_PLAN["fee"])
        self.assertEqual(app_module.compute_total_24_months(phases), 12 * 10 + 12 * 4800)

    def test_format_phases(self):
        phases = app_module._phase_list(SAMPLE_PLAN["fee"])
        self.assertEqual(app_module.format_phases(phases), "1~12개월 월 10원 → 13개월~ 월 4,800원")

    def test_format_data_label(self):
        self.assertEqual(app_module.format_data_label(SAMPLE_PLAN["data"]), "5GB · 초과 시 추가 과금")
        self.assertEqual(app_module.format_data_label({"unlimited": True}), "데이터 완전 무제한")
        self.assertEqual(
            app_module.format_data_label(
                {"basic_gb": 11.0, "daily_gb": 2.0, "after_limit_policy": "LIMIT", "after_limit_speed_kbps": 3000.0}
            ),
            "11GB + 매일 2GB · 다 쓴 뒤 3Mbps 속도 제한",
        )

    def test_parse_recommend_request_ok(self):
        parsed, err = app_module.parse_recommend_request(
            {"current_fee": "60,000", "data_band": "10to15", "mno": "skt", "style": "period"}
        )
        self.assertIsNone(err)
        self.assertEqual(
            parsed,
            {"current_fee": 60000, "data_band": "10to15", "mno": "SKT", "style": "period", "sort": "12m"},
        )
        parsed24, err24 = app_module.parse_recommend_request(
            {"current_fee": 60000, "data_band": "10to15", "mno": "ALL", "style": "lifetime", "sort": "24m"}
        )
        self.assertIsNone(err24)
        self.assertEqual(parsed24["sort"], "24m")
        _, err_bad = app_module.parse_recommend_request(
            {"current_fee": 60000, "data_band": "10to15", "mno": "ALL", "style": "lifetime", "sort": "9m"}
        )
        self.assertTrue(err_bad)

    def test_parse_recommend_request_rejects_bad_fee_and_options(self):
        for payload in (
            {"current_fee": "abc", "data_band": "10to15", "mno": "ALL", "style": "lifetime"},
            {"current_fee": 100, "data_band": "10to15", "mno": "ALL", "style": "lifetime"},
            {"current_fee": 50000, "data_band": "nope", "mno": "ALL", "style": "lifetime"},
            {"current_fee": 50000, "data_band": "10to15", "mno": "XX", "style": "lifetime"},
            {"current_fee": 50000, "data_band": "10to15", "mno": "ALL", "style": "zzz"},
        ):
            parsed, err = app_module.parse_recommend_request(payload)
            self.assertIsNone(parsed)
            self.assertTrue(err)


class AffiliateTest(unittest.TestCase):
    def test_find_carrier_affiliate_by_id_and_name(self):
        carriers = [
            {"operator_id": 14, "operator_names": ["U+유모바일"], "mno": "LGU", "url": "https://aff/14", "enabled": True},
            {"operator_id": None, "operator_names": ["이야기모바일"], "mno": None, "url": "https://aff/talk", "enabled": True},
            {"operator_id": 3, "operator_names": ["KT엠모바일"], "mno": "KT", "url": "", "enabled": True},
        ]
        plan_talk = dict(SAMPLE_PLAN)
        self.assertEqual(find_carrier_affiliate(plan_talk, carriers)["url"], "https://aff/talk")

        plan_uplus = dict(SAMPLE_PLAN, operator={"operator_id": 14, "name": "U+유모바일"}, mno="LGU")
        self.assertEqual(find_carrier_affiliate(plan_uplus, carriers)["url"], "https://aff/14")

        # 이름은 맞지만 mno 불일치
        plan_uplus_skt = dict(SAMPLE_PLAN, operator={"operator_id": 99, "name": "U+유모바일"}, mno="SKT")
        self.assertIsNone(find_carrier_affiliate(plan_uplus_skt, carriers))

        # url 비어 있음
        plan_ktm = dict(SAMPLE_PLAN, operator={"operator_id": 3, "name": "KT엠모바일"}, mno="KT")
        self.assertIsNone(find_carrier_affiliate(plan_ktm, carriers))

    def test_resolve_usim_link_affiliate_and_fallback(self):
        coupang = {
            "enabled": True,
            "usim_urls": {"ALL": "https://link.coupang.com/a/all", "SKT": "https://link.coupang.com/a/skt"},
            "search_fallback": True,
        }
        link = resolve_usim_link(coupang, "SKT")
        self.assertTrue(link["is_affiliate"])
        self.assertEqual(link["url"], "https://link.coupang.com/a/skt")
        link_all = resolve_usim_link(coupang, "KT")
        self.assertEqual(link_all["url"], "https://link.coupang.com/a/all")

        fallback = resolve_usim_link({"enabled": True, "usim_urls": {}, "search_fallback": True}, "LGU")
        self.assertFalse(fallback["is_affiliate"])
        self.assertIn("coupang.com", fallback["url"])

        disabled = resolve_usim_link({"enabled": True, "usim_urls": {}, "search_fallback": False}, "LGU")
        self.assertIsNone(disabled)

    def test_load_config_env_overrides(self):
        env = {
            "COUPANG_USIM_URL": "https://link.coupang.com/a/env",
            "COUPANG_USIM_URL_KT": "https://link.coupang.com/a/kt",
            "AFFILIATE_CARRIERS_JSON": '[{"operator_id": 34, "operator_name": "이야기모바일", "url": "https://aff/talk", "enabled": true}]',
        }
        with mock.patch.dict(os.environ, env, clear=False):
            config = load_config()
        self.assertEqual(config["coupang"]["usim_urls"]["ALL"], "https://link.coupang.com/a/env")
        self.assertEqual(config["coupang"]["usim_urls"]["KT"], "https://link.coupang.com/a/kt")
        self.assertEqual(config["carriers"][0]["url"], "https://aff/talk")
        self.assertIn("제휴", config["disclosure"])

    def test_unlocked_phone_link(self):
        link = resolve_unlocked_phone_link({"enabled": True, "unlocked_phone_url": "https://link.coupang.com/a/phone"})
        self.assertTrue(link["is_affiliate"])
        self.assertIsNone(resolve_unlocked_phone_link({"enabled": False, "unlocked_phone_url": "x"}))


class PlanPayloadTest(unittest.TestCase):
    def test_build_plan_payload_defaults_to_moyo_apply(self):
        config = {"carriers": [], "coupang": {"enabled": True, "usim_urls": {}, "search_fallback": True}}
        payload = app_module.build_plan_payload(SAMPLE_PLAN, 1, 60000, config, "https://moyoplan.com/apply/12283")
        self.assertEqual(payload["apply"]["source"], "moyo")
        self.assertEqual(payload["apply"]["url"], "https://moyoplan.com/apply/12283")
        self.assertFalse(payload["apply"]["is_affiliate"])
        self.assertEqual(payload["fee"]["total_12_months"], 120)
        self.assertEqual(payload["fee"]["total_24_months"], 57720)
        self.assertEqual(payload["fee"]["monthly_avg_24"], 2405)
        self.assertEqual(payload["fee"]["savings_24"], 60000 * 24 - 57720)
        self.assertEqual(payload["fee"]["annual_savings"], 60000 * 12 - 120)
        self.assertEqual(payload["fee"]["monthly_avg_12"], 10)
        self.assertEqual(payload["fee"]["after_note"], "12개월 뒤 월 4,800원 (+4,790원) · 이후 평생 요금")
        self.assertIn("유심 유료", payload["benefit_tags"])
        self.assertTrue(payload["usim"]["is_affiliate"] or payload["usim"]["url"].startswith("https://www.coupang.com"))

    def test_build_plan_payload_prefers_carrier_affiliate(self):
        config = {
            "carriers": [
                {"operator_id": 34, "operator_names": ["이야기모바일"], "mno": "SKT", "url": "https://aff/talk",
                 "label": "이야기모바일 제휴 신청", "note": "", "enabled": True}
            ],
            "coupang": {"enabled": True, "usim_urls": {"SKT": "https://link.coupang.com/a/skt"}, "search_fallback": True},
        }
        payload = app_module.build_plan_payload(SAMPLE_PLAN, 1, 60000, config, "https://moyoplan.com/apply/12283")
        self.assertEqual(payload["apply"]["source"], "affiliate")
        self.assertEqual(payload["apply"]["url"], "https://aff/talk")
        self.assertEqual(payload["apply"]["label"], "이야기모바일 제휴 신청")
        self.assertTrue(payload["apply"]["is_affiliate"])
        self.assertEqual(payload["usim"]["url"], "https://link.coupang.com/a/skt")
        self.assertTrue(payload["usim"]["is_affiliate"])


class RecommendApiTest(unittest.TestCase):
    def setUp(self):
        self.client = app_module.app.test_client()

    def test_index_html(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)
        self.assertIn("알테크 알뜰폰 계산기", html)
        self.assertIn("/api/recommend", html)

    def test_index_html_has_exclusive_contract_choice_and_derived_installment(self):
        html = self.client.get("/").get_data(as_text=True)
        self.assertIn('data-c24-contract="subsidy"', html)
        self.assertIn('data-c24-contract="sel25"', html)
        self.assertIn('id="c24-carrier-retail"', html)
        self.assertIn('id="c24-carrier-subsidy"', html)
        self.assertIn('id="c24-device-calc"', html)
        self.assertIn('data-fee-note', html)
        self.assertNotIn('id="c24-sel25"', html)
        self.assertNotIn('id="c24-carrier-device"', html)

    def test_healthz(self):
        self.assertEqual(self.client.get("/healthz").get_json(), {"ok": True})

    def test_recommend_returns_top3_with_savings(self):
        plans = []
        for idx, (pid, total, operator_name) in enumerate(
            [(101, 120, "이야기모바일"), (102, 22800, "티플러스"), (103, 49200, "모빙"), (104, 60000, "모빙")], start=1
        ):
            p = dict(SAMPLE_PLAN)
            p = {**SAMPLE_PLAN, "plan_id": pid, "name": f"요금제{idx}",
                 "operator": {"operator_id": 30 + idx, "name": operator_name}}
            p["fee"] = {**SAMPLE_PLAN["fee"], "total_12_months": {"amount": total, "currency": "KRW"}}
            p["fee"]["phases"] = [
                {"start_month": 1, "end_month": 12, "monthly_fee": {"amount": total // 12}, "discount_type": "PERIOD"}
            ]
            p["fee"]["discount_ends_after_month"] = 12
            plans.append(p)

        fake = FakeMoyo(plans=plans)
        with mock.patch.object(app_module, "moyo", fake), mock.patch.object(app_module, "load_config", return_value={
            "blog_url": "https://blog.naver.com/kkg1018",
            "disclosure": "제휴 고지",
            "carriers": [],
            "coupang": {"enabled": True, "usim_urls": {}, "search_fallback": True},
        }):
            resp = self.client.post("/api/recommend", json={
                "current_fee": 60000, "data_band": "10to15", "mno": "ALL", "style": "lifetime"
            })

        self.assertEqual(resp.status_code, 200)
        body = resp.get_json()
        self.assertTrue(body["ok"])
        self.assertEqual(len(body["plans"]), 3)
        self.assertEqual([p["rank"] for p in body["plans"]], [1, 2, 3])
        self.assertEqual(body["plans"][0]["plan_id"], 101)
        self.assertEqual(body["summary"]["best_annual"], 120)
        self.assertEqual(body["summary"]["annual_savings"], 60000 * 12 - 120)
        self.assertEqual(body["summary"]["best_total_24"], 57720)
        self.assertEqual(body["summary"]["savings_24"], 60000 * 24 - 57720)
        self.assertEqual(body["plans"][0]["fee"]["total_24_months"], 57720)
        self.assertEqual(body["summary"]["price_checked_at_kst"], "2026-12-20 21:06:06")
        # 검색 인자 확인
        call = fake.search_calls[0]
        self.assertEqual(call["min_data_gb"], 10)
        self.assertEqual(call["discount_type"], "LIFETIME")
        self.assertEqual(call["sort"], "TOTAL_12_MONTHS")
        self.assertNotIn("mno", call)
        # 상위 3개만 신청 링크 조회
        self.assertEqual(fake.apply_calls, [101, 102, 103])
        self.assertEqual(body["plans"][0]["apply"]["url"], "https://moyoplan.com/apply/101")

    def test_recommend_mno_filter_and_period_style(self):
        fake = FakeMoyo(plans=[{**SAMPLE_PLAN, "mno": "KT"}])
        with mock.patch.object(app_module, "moyo", fake), mock.patch.object(app_module, "load_config", return_value={
            "blog_url": "", "disclosure": "", "carriers": [],
            "coupang": {"enabled": True, "usim_urls": {}, "search_fallback": True},
        }):
            resp = self.client.post("/api/recommend", json={
                "current_fee": 50000, "data_band": "100plus", "mno": "KT", "style": "period"
            })
        self.assertEqual(resp.status_code, 200)
        call = fake.search_calls[0]
        self.assertEqual(call["mno"], ["KT"])
        self.assertEqual(call["min_data_gb"], 100)
        self.assertEqual(call["discount_type"], "PERIOD")
        self.assertEqual(call["sort"], "TOTAL_12_MONTHS")

    def test_recommend_sort_24m_uses_24_month_after_payback(self):
        fake = FakeMoyo(plans=[SAMPLE_PLAN])
        with mock.patch.object(app_module, "moyo", fake), mock.patch.object(app_module, "load_config", return_value={
            "blog_url": "", "disclosure": "", "carriers": [],
            "coupang": {"enabled": True, "usim_urls": {}, "search_fallback": True},
        }):
            resp = self.client.post("/api/recommend", json={
                "current_fee": 50000, "data_band": "10to15", "mno": "ALL", "style": "lifetime", "sort": "24m"
            })
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(fake.search_calls[0]["sort"], "TOTAL_24_MONTHS_AFTER_PAYBACK")
        self.assertEqual(resp.get_json()["input"]["sort"], "24m")

    def test_recommend_validation_error(self):
        resp = self.client.post("/api/recommend", json={"current_fee": "x"})
        self.assertEqual(resp.status_code, 400)
        self.assertFalse(resp.get_json()["ok"])

    def test_recommend_moyo_error_returns_502(self):
        class BrokenMoyo:
            def search_mobile_plans(self, **kwargs):
                from moyo import MoyoError
                raise MoyoError("boom")

        with mock.patch.object(app_module, "moyo", BrokenMoyo()):
            resp = self.client.post("/api/recommend", json={
                "current_fee": 50000, "data_band": "10to15", "mno": "ALL", "style": "lifetime"
            })
        self.assertEqual(resp.status_code, 502)
        self.assertIn("불러오지 못했어요", resp.get_json()["error"])


class UnlockedPhonesApiTest(unittest.TestCase):
    def setUp(self):
        self.client = app_module.app.test_client()

    def test_search_unlocked_phones(self):
        with mock.patch.object(app_module, "moyo", FakeMoyo()):
            resp = self.client.get("/api/unlocked-phones?q=갤럭시 S26")
        self.assertEqual(resp.status_code, 200)
        body = resp.get_json()
        self.assertTrue(body["ok"])
        self.assertEqual(body["phones"][0]["sku_code"], "GALAXY_S26")
        self.assertEqual(body["phones"][0]["lowest_price"], 999000)
        self.assertEqual(body["phones"][0]["retail_price"], 1155000)

    def test_search_popular_without_query(self):
        with mock.patch.object(app_module, "moyo", FakeMoyo()):
            resp = self.client.get("/api/unlocked-phones")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json()["phones"][0]["sku_code"], "IPHONE17")

    def test_search_rejects_bad_query(self):
        resp = self.client.get("/api/unlocked-phones?q=<script>")
        self.assertEqual(resp.status_code, 400)
        self.assertFalse(resp.get_json()["ok"])

    def test_detail_returns_compact_offers_and_drops_unavailable(self):
        with mock.patch.object(app_module, "moyo", FakeMoyo()):
            resp = self.client.get("/api/unlocked-phones/GALAXY_S26")
        self.assertEqual(resp.status_code, 200)
        body = resp.get_json()
        self.assertTrue(body["ok"])
        self.assertEqual(body["phone"]["name"], "갤럭시 S26")
        offers = body["storages"][0]["offers"]
        self.assertEqual([o["seller"] for o in offers], ["G마켓", "11번가"])
        self.assertEqual(offers[0]["price"], 999000)

    def test_detail_rejects_bad_sku(self):
        resp = self.client.get("/api/unlocked-phones/bad-sku!")
        self.assertEqual(resp.status_code, 400)

    def test_search_moyo_error_returns_502(self):
        class BrokenMoyo:
            def call_tool(self, *args, **kwargs):
                from moyo import MoyoError
                raise MoyoError("boom")

        with mock.patch.object(app_module, "moyo", BrokenMoyo()):
            resp = self.client.get("/api/unlocked-phones?q=갤럭시")
        self.assertEqual(resp.status_code, 502)

    def test_detail_returns_lowest_offer_from_cheapest_vendor(self):
        class DetailMoyo(FakeMoyo):
            def call_tool(self, name, arguments=None, use_cache=True):
                if name == "get_unlocked_phone":
                    return {
                        "phone": {
                            "sku_code": "GALAXY_S26_PLUS", "name": "갤럭시 S26 플러스",
                            "retail_price": {"amount": 1452000}, "lowest_price": {"amount": 1409300},
                        },
                        "storages": [{"storage": "256GB", "offers": [
                            {"seller": "쿠팡", "color": "스카이 블루", "sale_price": {"amount": 1409300},
                             "coupon_price": {"amount": 1409300}, "max_benefit_price": {"amount": 1338940},
                             "card_discount_rate": 5, "purchase_available": True, "shipping_fee": {"amount": 0},
                             "url": "https://example.com/coupang"},
                            {"seller": "쓱닷컴", "color": "스카이 블루", "sale_price": {"amount": 1409410},
                             "coupon_price": {"amount": 1409410}, "max_benefit_price": {"amount": 1409410},
                             "purchase_available": True, "url": "https://example.com/ssg"},
                            {"seller": "품절몰", "sale_price": {"amount": 900000}, "coupon_price": {"amount": 900000},
                             "max_benefit_price": {"amount": 900000}, "purchase_available": False,
                             "url": "https://example.com/soldout"},
                        ]}],
                    }
                return super().call_tool(name, arguments, use_cache)

        with mock.patch.object(app_module, "moyo", DetailMoyo()):
            resp = self.client.get("/api/unlocked-phones/GALAXY_S26_PLUS")
        self.assertEqual(resp.status_code, 200)
        body = resp.get_json()
        self.assertEqual(body["phone"]["lowest_price"], 1409300)
        lo = body["lowest_offer"]
        self.assertEqual(lo["seller"], "쿠팡")
        self.assertEqual(lo["price"], 1338940)
        self.assertEqual(lo["storage"], "256GB")
        self.assertEqual(lo["card_discount_rate"], 5)
        offers = body["storages"][0]["offers"]
        self.assertEqual([o["seller"] for o in offers], ["쿠팡", "쓱닷컴"])
        self.assertEqual(offers[0]["price"], 1338940)


class OfferPriceTest(unittest.TestCase):
    def test_offer_price_picks_lowest_positive(self):
        self.assertEqual(
            app_module._offer_price(
                {"sale_price": {"amount": 1409300}, "coupon_price": {"amount": 1409300}, "max_benefit_price": {"amount": 1338940}}
            ),
            1338940,
        )
        self.assertEqual(app_module._offer_price({"sale_price": {"amount": 100}, "coupon_price": None, "max_benefit_price": None}), 100)
        self.assertEqual(app_module._offer_price({}), 0)


@unittest.skipUnless(os.environ.get("RUN_LIVE_TESTS") == "1", "RUN_LIVE_TESTS=1일 때만 모요 실시간 API 호출")
class LiveMoyoTest(unittest.TestCase):
    def test_live_recommend(self):
        client = app_module.app.test_client()
        resp = client.post("/api/recommend", json={
            "current_fee": 65000, "data_band": "10to15", "mno": "ALL", "style": "lifetime"
        })
        self.assertEqual(resp.status_code, 200)
        body = resp.get_json()
        self.assertTrue(body["ok"])
        self.assertGreaterEqual(len(body["plans"]), 1)
        for plan in body["plans"]:
            self.assertGreater(plan["fee"]["total_12_months"], 0)
            self.assertGreaterEqual(plan["fee"]["total_24_months"], plan["fee"]["total_12_months"])
            self.assertTrue(plan["apply"]["url"].startswith("https://"))
            self.assertTrue(plan["moyo_url"].startswith("https://www.moyoplan.com/plans/"))
        self.assertIn("price_checked_at_kst", body["summary"])

    def test_live_unlocked_phones(self):
        client = app_module.app.test_client()
        resp = client.get("/api/unlocked-phones")
        self.assertEqual(resp.status_code, 200)
        body = resp.get_json()
        self.assertTrue(body["ok"])
        self.assertTrue(body["phones"])
        sku = body["phones"][0]["sku_code"]
        detail = client.get(f"/api/unlocked-phones/{sku}")
        self.assertEqual(detail.status_code, 200)
        dbody = detail.get_json()
        self.assertTrue(dbody["ok"])
        self.assertEqual(dbody["phone"]["sku_code"], sku)


if __name__ == "__main__":
    unittest.main()
