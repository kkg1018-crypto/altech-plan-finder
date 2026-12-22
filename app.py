"""알테크 알뜰폰 1분 계산기 — Flask 웹 서버.

- GET  /                 : 모바일 퍼스트 계산기 화면
- POST /api/recommend    : 모요 공개 MCP 실시간 조회 → 추천 TOP 3 + 12개월 총액·절약액
- GET  /api/config       : 제휴 고지·설정 상태
- GET  /healthz          : 헬스체크
"""

from __future__ import annotations

import os
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

from flask import Flask, jsonify, render_template, request

from affiliates import (
    MNO_LABELS,
    find_carrier_affiliate,
    load_config,
    resolve_unlocked_phone_link,
    resolve_usim_link,
)
from moyo import MoyoClient, MoyoError

app = Flask(__name__)
app.config["JSON_AS_ASCII"] = False

moyo = MoyoClient()
KST = timezone(timedelta(hours=9))

# 입력 옵션 -----------------------------------------------------------------
# min_data_gb: 모요 search_mobile_plans 의 '월 데이터 하한(GB)'.
#   - 5GB 이하 → 5GB 이상 요금제(5GB·6GB 등)와 무제한 포함
#   - 10~15GB → 10GB 이상
#   - 30~70GB → 30GB 이상
#   - 100GB+ 무제한 → 100GB 이상(무제한 포함)
DATA_BANDS = {
    "under5": {"label": "5GB 이하", "short": "가볍게", "min_data_gb": 5},
    "10to15": {"label": "10~15GB", "short": "보통", "min_data_gb": 10},
    "30to70": {"label": "30~70GB", "short": "넉넉히", "min_data_gb": 30},
    "100plus": {"label": "100GB+ 무제한", "short": "헤비", "min_data_gb": 100},
}
MNO_OPTIONS = {
    "ALL": {"label": "전체 통신망", "short": "전체", "mno": None},
    "SKT": {"label": "SKT 망", "short": "SKT", "mno": ["SKT"]},
    "KT": {"label": "KT 망", "short": "KT", "mno": ["KT"]},
    "LGU": {"label": "LG U+ 망", "short": "LG U+", "mno": ["LGU"]},
}
STYLES = {
    "lifetime": {
        "label": "평생할인",
        "desc": "요금이 안 올라가요 · 오래 쓸 요금제",
        "discount_type": "LIFETIME",
    },
    "period": {
        "label": "기간할인 메뚜기",
        "desc": "싸게 쓰고 갈아타요 · 할인 기간 중심",
        "discount_type": "PERIOD",
    },
}
MNO_LABEL_FOR_PLAN = {"SKT": "SKT", "KT": "KT", "LGU": "LG U+"}

# 정렬 기준: 기본은 12개월 청구 합계, 24개월 비교 모드는 24개월 실부담(페이백 반영) 순
SORT_OPTIONS = {
    "12m": "TOTAL_12_MONTHS",
    "24m": "TOTAL_24_MONTHS_AFTER_PAYBACK",
}

MIN_FEE = 1000
MAX_FEE = 1_000_000
TOP_N = 3
SEARCH_LIMIT = 20


# 포맷 도우미 ----------------------------------------------------------------
def _fmt_num(value: float | int | None) -> str:
    if value is None:
        return "0"
    number = float(value)
    if number.is_integer():
        return f"{int(number):,}"
    return f"{number:,.2f}".rstrip("0").rstrip(".")


def _fmt_gb(value: float | None) -> str:
    if value is None:
        return "0"
    number = float(value)
    if number.is_integer():
        return str(int(number))
    return f"{number:.2f}".rstrip("0").rstrip(".")


def _fmt_speed(kbps: float | int | None) -> str:
    if not kbps:
        return ""
    kbps = float(kbps)
    if kbps >= 1000:
        mbps = kbps / 1000
        return f"{_fmt_gb(mbps)}Mbps"
    return f"{int(kbps)}kbps"


def _amount(node: dict | None) -> int:
    if not isinstance(node, dict):
        return 0
    try:
        return int(node.get("amount") or 0)
    except (TypeError, ValueError):
        return 0


def _phase_list(fee: dict | None) -> list[dict]:
    fee = fee or {}
    phases = fee.get("phases") or []
    result = []
    for phase in phases:
        if not isinstance(phase, dict):
            continue
        result.append(
            {
                "start_month": int(phase.get("start_month") or 1),
                "end_month": phase.get("end_month"),
                "monthly_fee": _amount(phase.get("monthly_fee")),
                "discount_type": phase.get("discount_type"),
            }
        )
    result.sort(key=lambda p: p["start_month"])
    return result


def compute_total_12_months(phases: list[dict]) -> int:
    """1~12개월 월 요금을 구간별로 합산(할인 종료 후 오르는 요금 반영)."""
    return _compute_total_months(phases, 12)


def compute_total_24_months(phases: list[dict]) -> int:
    """1~24개월 월 요금을 구간별로 합산(할인 종료 후 오르는 요금 반영)."""
    return _compute_total_months(phases, 24)


def _compute_total_months(phases: list[dict], months: int) -> int:
    total = 0
    for month in range(1, months + 1):
        for phase in phases:
            start = phase.get("start_month") or 1
            end = phase.get("end_month")
            if start <= month and (end is None or month <= end):
                total += int(phase.get("monthly_fee") or 0)
                break
    return total


def format_phases(phases: list[dict]) -> str:
    if not phases:
        return ""
    parts = []
    for phase in phases:
        start = phase.get("start_month") or 1
        end = phase.get("end_month")
        fee = int(phase.get("monthly_fee") or 0)
        if end is None:
            rng = "평생" if start <= 1 else f"{start}개월~"
        elif start == end:
            rng = f"{start}개월"
        else:
            rng = f"{start}~{end}개월"
        parts.append(f"{rng} 월 {fee:,}원")
    return " → ".join(parts)


def format_data_label(data: dict | None) -> str:
    data = data or {}
    if data.get("unlimited"):
        return "데이터 완전 무제한"
    basic = data.get("basic_gb") or 0
    daily = data.get("daily_gb") or 0
    parts = []
    if basic:
        parts.append(f"{_fmt_gb(basic)}GB")
    if daily:
        parts.append(f"매일 {_fmt_gb(daily)}GB")
    label = " + ".join(parts) if parts else "데이터 없음"
    policy = data.get("after_limit_policy")
    if policy == "LIMIT" and data.get("after_limit_speed_kbps"):
        label += f" · 다 쓴 뒤 {_fmt_speed(data.get('after_limit_speed_kbps'))} 속도 제한"
    elif policy == "BILLING":
        label += " · 초과 시 추가 과금"
    return label


def format_voice_label(voice: dict | None) -> str:
    voice = voice or {}
    if voice.get("unlimited"):
        return "통화 무제한"
    minutes = voice.get("minutes")
    if minutes is None:
        return ""
    return f"통화 {_fmt_num(minutes)}분"


def format_messages_label(messages: dict | None) -> str:
    messages = messages or {}
    if messages.get("unlimited"):
        return "문자 무제한"
    count = messages.get("count")
    if count is None:
        return ""
    return f"문자 {_fmt_num(count)}건"


def _sum_amounts(items) -> int:
    total = 0
    for item in items or []:
        if isinstance(item, dict):
            total += _amount(item)
        elif isinstance(item, (int, float)):
            total += int(item)
    return total


# 요청 검증 ------------------------------------------------------------------
def parse_recommend_request(payload: dict) -> tuple[dict | None, str | None]:
    if not isinstance(payload, dict):
        return None, "요청 형식이 올바르지 않습니다."

    raw_fee = payload.get("current_fee")
    try:
        current_fee = int(float(str(raw_fee).replace(",", "").strip()))
    except (TypeError, ValueError):
        return None, "현재 월 통신비를 숫자로 입력해 주세요."
    if current_fee < MIN_FEE or current_fee > MAX_FEE:
        return None, f"현재 월 통신비는 {MIN_FEE:,}원~{MAX_FEE:,}원 사이로 입력해 주세요."

    data_band = str(payload.get("data_band") or "").strip()
    if data_band not in DATA_BANDS:
        return None, "월 데이터 사용량을 선택해 주세요."

    mno = str(payload.get("mno") or "ALL").strip().upper()
    if mno not in MNO_OPTIONS:
        return None, "선호 통신망을 선택해 주세요."

    style = str(payload.get("style") or "lifetime").strip().lower()
    if style not in STYLES:
        return None, "요금제 스타일을 선택해 주세요."

    sort_key = str(payload.get("sort") or "12m").strip().lower()
    if sort_key not in SORT_OPTIONS:
        return None, "정렬 기준이 올바르지 않습니다."

    return {
        "current_fee": current_fee,
        "data_band": data_band,
        "mno": mno,
        "style": style,
        "sort": sort_key,
    }, None


# 요금제 가공 ----------------------------------------------------------------
def _safe_apply_link(plan: dict) -> str:
    """모요 공식 신청 링크(get_mobile_plan_apply_link). 실패하면 요금제 URL로 폴백."""
    plan_id = plan.get("plan_id")
    fallback = (plan.get("url") or "").strip()
    if not plan_id:
        return fallback
    try:
        res = moyo.get_mobile_plan_apply_link(int(plan_id))
        url = (res or {}).get("apply_url") or ""
        return url.strip() or fallback
    except MoyoError:
        return fallback


def build_plan_payload(
    plan: dict,
    rank: int,
    current_fee: int,
    config: dict,
    moyo_apply_url: str,
) -> dict:
    fee = plan.get("fee") or {}
    phases = _phase_list(fee)
    total_12 = _amount(fee.get("total_12_months")) or compute_total_12_months(phases)
    total_24 = _amount(fee.get("total_24_months")) or compute_total_24_months(phases)

    current_monthly = phases[0]["monthly_fee"] if phases else _amount(fee.get("monthly_fee_after_discount"))
    final_monthly = _amount(fee.get("monthly_fee_after_discount")) or (
        phases[-1]["monthly_fee"] if phases else current_monthly
    )
    increase = _amount(fee.get("fee_increase_after_discount"))
    ends_after = fee.get("discount_ends_after_month")

    current_annual = current_fee * 12
    annual_savings = current_annual - total_12
    monthly_avg = round(total_12 / 12)
    monthly_savings = current_fee - monthly_avg
    monthly_avg_24 = round(total_24 / 24)
    savings_24 = current_fee * 24 - total_24

    operator = plan.get("operator") or {}
    mno = str(plan.get("mno") or "").upper()
    benefits = plan.get("benefits") or {}
    join = plan.get("join_conditions") or {}

    affiliate = find_carrier_affiliate(plan, config["carriers"])
    moyo_url = (plan.get("url") or "").strip()
    if affiliate:
        apply_info = {
            "url": affiliate["url"],
            "label": affiliate.get("label") or "제휴 신청하기",
            "source": "affiliate",
            "partner": affiliate["operator_names"][0] if affiliate.get("operator_names") else None,
            "note": affiliate.get("note") or "",
            "is_affiliate": True,
        }
    else:
        apply_info = {
            "url": moyo_apply_url or moyo_url,
            "label": "공식 신청하기",
            "source": "moyo",
            "partner": None,
            "note": "모요 공식 신청 페이지로 이동합니다.",
            "is_affiliate": False,
        }

    benefit_tags: list[str] = []
    usim_status = benefits.get("usim_fee_status_label")
    if usim_status:
        benefit_tags.append(f"유심 {usim_status}")
    tethering = benefits.get("tethering")
    if isinstance(tethering, dict) and tethering.get("status_label"):
        benefit_tags.append(f"테더링 {tethering['status_label']}")
    if join.get("esim_supported"):
        benefit_tags.append("eSIM 지원")
    if join.get("self_activation_supported") or join.get("new_self_activation_supported"):
        benefit_tags.append("셀프개통 가능")
    if benefits.get("roaming_supported"):
        benefit_tags.append("해외 로밍")
    if benefits.get("micro_payment_supported"):
        benefit_tags.append("소액결제")

    gift_total = _sum_amounts(plan.get("gift_totals"))
    payback_total = _sum_amounts(plan.get("paybacks"))

    if ends_after:
        after_note = (
            f"{ends_after}개월 뒤 월 {final_monthly:,}원"
            + (f" (+{increase:,}원)" if increase else "")
        )
        if fee.get("discount_type") == "LIFETIME":
            after_note += " · 이후 평생 요금"
        else:
            after_note += " · 이후 다시 갈아타세요"
    else:
        after_note = "평생 같은 월 요금"

    return {
        "rank": rank,
        "plan_id": plan.get("plan_id"),
        "name": plan.get("name") or "",
        "operator": {"id": operator.get("operator_id"), "name": operator.get("name") or ""},
        "mno": mno,
        "mno_label": MNO_LABEL_FOR_PLAN.get(mno, mno),
        "network": plan.get("network") or "",
        "data": {
            "unlimited": bool((plan.get("data") or {}).get("unlimited")),
            "basic_gb": (plan.get("data") or {}).get("basic_gb"),
            "daily_gb": (plan.get("data") or {}).get("daily_gb"),
            "after_limit_policy": (plan.get("data") or {}).get("after_limit_policy"),
            "after_limit_policy_label": (plan.get("data") or {}).get("after_limit_policy_label"),
            "after_limit_speed_kbps": (plan.get("data") or {}).get("after_limit_speed_kbps"),
            "label": format_data_label(plan.get("data")),
        },
        "voice_label": format_voice_label(plan.get("voice")),
        "messages_label": format_messages_label(plan.get("messages")),
        "fee": {
            "phases": phases,
            "phases_text": format_phases(phases),
            "current_monthly": current_monthly,
            "final_monthly": final_monthly,
            "total_12_months": total_12,
            "monthly_avg_12": monthly_avg,
            "total_24_months": total_24,
            "monthly_avg_24": monthly_avg_24,
            "savings_24": savings_24,
            "discount_type": fee.get("discount_type"),
            "discount_type_label": fee.get("discount_type_label") or "",
            "discount_ends_after_month": ends_after,
            "fee_increase_after_discount": increase,
            "after_note": after_note,
            "annual_savings": annual_savings,
            "monthly_savings": monthly_savings,
        },
        "benefit_tags": benefit_tags[:5],
        "gift_total": gift_total,
        "payback_total": payback_total,
        "join_conditions": {
            "esim_supported": bool(join.get("esim_supported")),
            "minor_allowed": bool(join.get("minor_allowed")),
            "foreigner_allowed": bool(join.get("foreigner_allowed")),
        },
        "moyo_url": moyo_url,
        "summary": plan.get("summary") or "",
        "price_checked_at": plan.get("price_checked_at") or "",
        "apply": apply_info,
        "usim": resolve_usim_link(config["coupang"], mno),
    }


# 라우트 ---------------------------------------------------------------------
@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/config")
def api_config():
    config = load_config()
    return jsonify(
        {
            "ok": True,
            "disclosure": config["disclosure"],
            "blog_url": config["blog_url"],
            "coupang_configured": any(config["coupang"]["usim_urls"].values()),
            "carrier_affiliate_count": sum(
                1 for c in config["carriers"] if c.get("enabled") and c.get("url")
            ),
            "options": {
                "data_bands": [
                    {"key": k, "label": v["label"], "short": v["short"]}
                    for k, v in DATA_BANDS.items()
                ],
                "mnos": [
                    {"key": k, "label": v["label"], "short": v["short"]} for k, v in MNO_OPTIONS.items()
                ],
                "styles": [
                    {"key": k, "label": v["label"], "desc": v["desc"]} for k, v in STYLES.items()
                ],
            },
        }
    )


@app.route("/api/recommend", methods=["POST"])
def api_recommend():
    parsed, error = parse_recommend_request(request.get_json(silent=True) or {})
    if error:
        return jsonify({"ok": False, "error": error}), 400

    current_fee = parsed["current_fee"]
    band = DATA_BANDS[parsed["data_band"]]
    mno_opt = MNO_OPTIONS[parsed["mno"]]
    style = STYLES[parsed["style"]]

    search_args = {
        "min_data_gb": band["min_data_gb"],
        "discount_type": style["discount_type"],
        "sort": SORT_OPTIONS[parsed["sort"]],
        "limit": SEARCH_LIMIT,
    }
    if mno_opt["mno"]:
        search_args["mno"] = mno_opt["mno"]

    try:
        search = moyo.search_mobile_plans(**search_args)
    except MoyoError as exc:
        return (
            jsonify(
                {
                    "ok": False,
                    "error": "모요 실시간 요금 정보를 불러오지 못했어요. 잠시 후 다시 시도해 주세요.",
                    "detail": str(exc)[:200],
                }
            ),
            502,
        )

    raw_plans = search.get("plans") or []
    # 중복 plan_id 제거 후 상위 TOP_N
    seen: set = set()
    top_plans: list[dict] = []
    for plan in raw_plans:
        pid = plan.get("plan_id")
        if pid in seen:
            continue
        seen.add(pid)
        top_plans.append(plan)
        if len(top_plans) >= TOP_N:
            break

    # 각 요금제의 모요 공식 신청 링크를 병렬로 조회(실패 시 요금제 URL 폴백)
    apply_urls: dict[int, str] = {}
    if top_plans:
        with ThreadPoolExecutor(max_workers=TOP_N) as pool:
            futures = {
                plan.get("plan_id"): pool.submit(_safe_apply_link, plan) for plan in top_plans
            }
            for pid, future in futures.items():
                apply_urls[pid] = future.result()

    config = load_config()
    plans = [
        build_plan_payload(plan, rank, current_fee, config, apply_urls.get(plan.get("plan_id"), ""))
        for rank, plan in enumerate(top_plans, start=1)
    ]

    price_checked_at = search.get("price_checked_at") or ""
    if not price_checked_at and plans:
        price_checked_at = plans[0].get("price_checked_at") or ""
    checked_kst = ""
    if price_checked_at:
        try:
            dt = datetime.fromisoformat(price_checked_at)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=KST)
            checked_kst = dt.astimezone(KST).strftime("%Y-%m-%d %H:%M:%S")
        except ValueError:
            checked_kst = price_checked_at

    best = plans[0] if plans else None
    current_annual = current_fee * 12
    summary = {
        "current_fee": current_fee,
        "current_annual": current_annual,
        "best_annual": best["fee"]["total_12_months"] if best else None,
        "best_monthly_avg": best["fee"]["monthly_avg_12"] if best else None,
        "annual_savings": max(0, (best["fee"]["annual_savings"] if best else 0)),
        "raw_annual_savings": best["fee"]["annual_savings"] if best else None,
        "monthly_savings": best["fee"]["monthly_savings"] if best else None,
        "best_total_24": best["fee"]["total_24_months"] if best else None,
        "best_monthly_avg_24": best["fee"]["monthly_avg_24"] if best else None,
        "savings_24": max(0, (best["fee"]["savings_24"] if best else 0)),
        "raw_savings_24": best["fee"]["savings_24"] if best else None,
        "price_checked_at": price_checked_at,
        "price_checked_at_kst": checked_kst,
        "candidate_count": len(raw_plans),
        "has_more": bool(search.get("has_more")),
    }

    has_affiliate = any(p["apply"]["is_affiliate"] for p in plans) or any(
        p["usim"] and p["usim"]["is_affiliate"] for p in plans
    )

    return jsonify(
        {
            "ok": True,
            "input": {
                "current_fee": current_fee,
                "data_band": parsed["data_band"],
                "data_band_label": band["label"],
                "mno": parsed["mno"],
                "mno_label": mno_opt["label"],
                "style": parsed["style"],
                "style_label": style["label"],
                "sort": parsed["sort"],
            },
            "summary": summary,
            "plans": plans,
            "disclosure": config["disclosure"],
            "blog_url": config["blog_url"],
            "has_affiliate": has_affiliate,
            "unlocked_phone": resolve_unlocked_phone_link(config["coupang"]),
            "moyo_home": "https://www.moyoplan.com",
        }
    )


@app.route("/healthz")
def healthz():
    return jsonify({"ok": True})


# 자급제 휴대폰(모요 공개 API) --------------------------------------------------
DEVICE_QUERY_RE = re.compile(r"^[0-9A-Za-z가-힣ㄱ-ㅎㅏ-ㅣ .,+/()&'_~%-]+$")
SKU_CODE_RE = re.compile(r"^[A-Z0-9_]{2,60}$")


def _price_amount(node: dict | None) -> int:
    return _amount(node)


def _offer_price(offer: dict) -> int:
    """판매처 오퍼의 실제 구매가(최대 혜택가·쿠폰가·판매가 중 가장 낮은 양수)."""
    prices = [
        _price_amount(offer.get("max_benefit_price")),
        _price_amount(offer.get("coupon_price")),
        _price_amount(offer.get("sale_price")),
    ]
    positive = [v for v in prices if v > 0]
    return min(positive) if positive else 0


def _compact_offer(offer: dict) -> dict:
    return {
        "seller": offer.get("seller") or "",
        "color": offer.get("color") or "",
        "price": _offer_price(offer),
        "sale_price": _price_amount(offer.get("sale_price")),
        "coupon_price": _price_amount(offer.get("coupon_price")),
        "max_benefit_price": _price_amount(offer.get("max_benefit_price")),
        "card_discount_rate": offer.get("card_discount_rate"),
        "shipping_fee": _price_amount(offer.get("shipping_fee")),
        "delivery_expected_on": offer.get("delivery_expected_on"),
        "url": offer.get("url") or "",
    }


def _compact_phone(item: dict) -> dict:
    return {
        "sku_code": item.get("sku_code") or "",
        "name": item.get("name") or "",
        "retail_price": _price_amount(item.get("retail_price")),
        "lowest_price": _price_amount(item.get("lowest_price")),
        "discount_rate": item.get("discount_rate"),
        "discount_amount": _price_amount(item.get("discount_amount")),
        "storage_price": item.get("storage_price"),
    }


@app.route("/api/unlocked-phones")
def api_unlocked_phones():
    """모요 자급제 휴대폰 검색(search_unlocked_phones). q가 없으면 인기 기종 목록."""
    query = (request.args.get("q") or "").strip()[:50]
    if query and not DEVICE_QUERY_RE.match(query):
        return jsonify({"ok": False, "error": "기종 이름에 쓸 수 없는 문자가 들어 있어요. (예: 갤럭시 S26, 아이폰17)"}), 400
    args = {"limit": 10, "sort": "POPULARITY"}
    if query:
        args["device"] = query
    try:
        res = moyo.call_tool("search_unlocked_phones", args)
    except MoyoError as exc:
        return jsonify({"ok": False, "error": "모요 자급제 검색을 불러오지 못했어요.", "detail": str(exc)[:200]}), 502
    phones = [_compact_phone(p) for p in (res.get("phones") or [])]
    return jsonify(
        {
            "ok": True,
            "query": query,
            "device_match": res.get("device_match"),
            "matched_count": res.get("matched_count"),
            "phones": phones,
            "available_devices": res.get("available_devices") or [],
        }
    )


@app.route("/api/unlocked-phones/<sku_code>")
def api_unlocked_phone_detail(sku_code: str):
    """모요 자급제 기종 상세·판매처(get_unlocked_phone)."""
    code = (sku_code or "").strip().upper()
    if not SKU_CODE_RE.match(code):
        return jsonify({"ok": False, "error": "기종 코드가 올바르지 않습니다."}), 400
    try:
        res = moyo.call_tool("get_unlocked_phone", {"sku_code": code})
    except MoyoError as exc:
        return jsonify({"ok": False, "error": "모요 자급제 상세 정보를 불러오지 못했어요.", "detail": str(exc)[:200]}), 502
    phone = res.get("phone") or {}
    storages = []
    lowest_offer = None
    for storage in res.get("storages") or []:
        storage_name = storage.get("storage") or ""
        offers = []
        for offer in storage.get("offers") or []:
            if not isinstance(offer, dict) or offer.get("purchase_available") is False:
                continue
            compact = _compact_offer(offer)
            if compact["price"] > 0 and (lowest_offer is None or compact["price"] < lowest_offer["price"]):
                lowest_offer = {
                    "seller": compact["seller"],
                    "storage": storage_name,
                    "color": compact["color"],
                    "price": compact["price"],
                    "sale_price": compact["sale_price"],
                    "card_discount_rate": compact["card_discount_rate"],
                    "shipping_fee": compact["shipping_fee"],
                    "url": compact["url"],
                }
            offers.append(compact)
        offers.sort(key=lambda o: (o["price"] or 10**12))
        storages.append({"storage": storage_name, "offers": offers[:5]})
    return jsonify(
        {
            "ok": True,
            "phone": _compact_phone(phone),
            "lowest_offer": lowest_offer,
            "storage_prices": [
                {
                    "storage": sp.get("storage"),
                    "retail_price": _price_amount(sp.get("retail_price")),
                    "lowest_price": _price_amount(sp.get("lowest_price")),
                }
                for sp in (res.get("storage_prices") or [])
            ],
            "storages": storages,
        }
    )


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5000"))
    app.run(host="0.0.0.0", port=port, debug=False)
