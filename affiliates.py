"""제휴 링크 설정 로더 및 매칭 로직.

- 기본값은 같은 폴더의 affiliates.json (또는 AFFILIATES_FILE 경로).
- Render 환경변수로도 덮어쓸 수 있다.
  - AFFILIATE_CARRIERS_JSON : 사업자 제휴 링크 배열(JSON) — 파일의 carriers 앞에 합쳐진다.
  - COUPANG_PARTNERS_ID / COUPANG_USIM_URL / COUPANG_USIM_URL_{SKT|KT|LGU} / COUPANG_UNLOCKED_URL
  - AFFILIATE_DISCLOSURE / BLOG_URL
- 제휴 링크가 설정된 사업자는 모요 공식 신청 링크 대신 제휴 링크를 우선 사용하고,
  설정이 없으면 모요 공식 신청 링크(get_mobile_plan_apply_link)를 그대로 쓴다.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from urllib.parse import quote

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_CONFIG_PATH = BASE_DIR / "affiliates.json"

DEFAULT_BLOG_URL = "https://blog.naver.com/kkg1018"
DEFAULT_DISCLOSURE = (
    "이 페이지는 알테크 스토리의 제휴(쿠팡 파트너스·통신사 추천 링크) 활동으로 수수료를 받을 수 있습니다. "
    "요금제 정보는 모요(Moyo) 공개 API에서 실시간으로 제공되며, 표시된 절약 금액은 입력하신 현재 요금 기준 추정치입니다. "
    "가입 전 사업자 신청 화면에서 최종 요금·혜택·조건을 꼭 확인하세요."
)

MNO_LABELS = {"SKT": "SKT", "KT": "KT", "LGU": "LG U+", "ALL": "전체 통신망"}


def _env(name: str, default: str = "") -> str:
    return (os.environ.get(name) or default).strip()


def _normalize_name(value: str | None) -> str:
    return re.sub(r"\s+", "", str(value or "")).lower()


def _load_json_file(path: Path) -> dict:
    try:
        with path.open("r", encoding="utf-8") as fp:
            data = json.load(fp)
        return data if isinstance(data, dict) else {}
    except FileNotFoundError:
        return {}
    except (OSError, json.JSONDecodeError):
        return {}


def load_config(config_path: str | os.PathLike | None = None) -> dict:
    """환경변수·파일을 합쳐 정규화된 설정을 돌려준다."""
    path = Path(config_path or _env("AFFILIATES_FILE") or DEFAULT_CONFIG_PATH)
    raw = _load_json_file(path)

    raw_coupang = raw.get("coupang") if isinstance(raw.get("coupang"), dict) else {}
    usim_urls = {"ALL": "", "SKT": "", "KT": "", "LGU": ""}
    for key, value in (raw_coupang.get("usim_urls") or {}).items():
        k = str(key).upper()
        if k in usim_urls and isinstance(value, str):
            usim_urls[k] = value.strip()

    env_usim_all = _env("COUPANG_USIM_URL") or _env("COUPANG_USIM_URL_ALL")
    if env_usim_all:
        usim_urls["ALL"] = env_usim_all
    for mno in ("SKT", "KT", "LGU"):
        env_url = _env(f"COUPANG_USIM_URL_{mno}")
        if env_url:
            usim_urls[mno] = env_url

    coupang = {
        "enabled": bool(raw_coupang.get("enabled", True)),
        "partners_id": _env("COUPANG_PARTNERS_ID") or str(raw_coupang.get("partners_id") or "").strip(),
        "usim_urls": usim_urls,
        "unlocked_phone_url": _env("COUPANG_UNLOCKED_URL")
        or str(raw_coupang.get("unlocked_phone_url") or "").strip(),
        "search_fallback": bool(raw_coupang.get("search_fallback", True)),
    }

    carriers: list[dict] = []
    env_carriers_raw = _env("AFFILIATE_CARRIERS_JSON")
    if env_carriers_raw:
        try:
            env_carriers = json.loads(env_carriers_raw)
            if isinstance(env_carriers, list):
                carriers.extend(c for c in env_carriers if isinstance(c, dict))
        except json.JSONDecodeError:
            pass
    for entry in raw.get("carriers") or []:
        if isinstance(entry, dict):
            carriers.append(entry)

    normalized_carriers: list[dict] = []
    for entry in carriers:
        names = entry.get("operator_names")
        if not isinstance(names, list):
            names = [entry.get("operator_name")] if entry.get("operator_name") else []
        names = [str(n).strip() for n in names if str(n or "").strip()]
        operator_id = entry.get("operator_id")
        try:
            operator_id = int(operator_id) if operator_id not in (None, "") else None
        except (TypeError, ValueError):
            operator_id = None
        normalized_carriers.append(
            {
                "operator_id": operator_id,
                "operator_names": names,
                "mno": str(entry.get("mno") or "").upper() or None,
                "url": str(entry.get("url") or "").strip(),
                "label": str(entry.get("label") or "").strip() or "제휴 신청하기",
                "note": str(entry.get("note") or "").strip(),
                "enabled": bool(entry.get("enabled", True)),
            }
        )

    return {
        "blog_url": _env("BLOG_URL") or str(raw.get("blog_url") or DEFAULT_BLOG_URL).strip(),
        "disclosure": _env("AFFILIATE_DISCLOSURE")
        or str(raw.get("disclosure") or DEFAULT_DISCLOSURE).strip(),
        "coupang": coupang,
        "carriers": normalized_carriers,
        "source_path": str(path),
    }


def find_carrier_affiliate(plan: dict, carriers: list[dict]) -> dict | None:
    """요금제의 사업자(operator)에 맞는 제휴 링크를 찾는다. 정확 일치 → 부분 일치 순."""
    operator = plan.get("operator") or {}
    op_id = operator.get("operator_id")
    op_name = _normalize_name(operator.get("name"))
    plan_mno = str(plan.get("mno") or "").upper()

    usable = [c for c in carriers if c.get("enabled") and c.get("url")]
    if not usable:
        return None

    def mno_ok(entry: dict) -> bool:
        return not entry.get("mno") or not plan_mno or entry["mno"] == plan_mno

    # 1) operator_id 정확 일치
    for entry in usable:
        if not mno_ok(entry):
            continue
        if entry.get("operator_id") is not None and op_id == entry["operator_id"]:
            return entry

    # 2) 사업자 이름 정확 일치 (공백·대소문자 무시)
    for entry in usable:
        if not mno_ok(entry) or entry.get("operator_id") is not None:
            continue
        for name in entry.get("operator_names", []):
            if _normalize_name(name) == op_name and op_name:
                return entry

    # 3) 사업자 이름 부분 일치 (예: "유모바일" in "유모바일 다이렉트")
    for entry in usable:
        if not mno_ok(entry) or entry.get("operator_id") is not None:
            continue
        for name in entry.get("operator_names", []):
            nn = _normalize_name(name)
            if nn and op_name and nn in op_name:
                return entry
    return None


def resolve_usim_link(coupang: dict, mno: str) -> dict | None:
    """해당 망 호환 유심 구매 링크. 쿠팡 파트너스 링크가 없으면 쿠팡 검색으로 폴백."""
    if not coupang.get("enabled", True):
        return None
    mno = str(mno or "").upper()
    urls = coupang.get("usim_urls") or {}
    url = (urls.get(mno) or "").strip() or (urls.get("ALL") or "").strip()
    label_mno = MNO_LABELS.get(mno, "알뜰폰")
    if url:
        return {
            "url": url,
            "is_affiliate": True,
            "label": "이 망 호환 유심(원칩) 사러가기",
            "badge": "쿠팡 파트너스",
            "mno": mno,
        }
    if coupang.get("search_fallback", True):
        query = f"{label_mno} 알뜰폰 유심"
        return {
            "url": "https://www.coupang.com/np/search?q=" + quote(query),
            "is_affiliate": False,
            "label": "이 망 호환 유심 사러가기",
            "badge": "쿠팡 검색",
            "mno": mno,
        }
    return None


def resolve_unlocked_phone_link(coupang: dict) -> dict | None:
    """자급제폰 링크(설정 시 파트너스 링크, 없으면 검색 폴백·비활성 가능)."""
    if not coupang.get("enabled", True):
        return None
    url = (coupang.get("unlocked_phone_url") or "").strip()
    if url:
        return {"url": url, "is_affiliate": True, "label": "자급제폰 최저가 보기", "badge": "쿠팡 파트너스"}
    if coupang.get("search_fallback", True):
        return {
            "url": "https://www.coupang.com/np/search?q=" + quote("자급제폰"),
            "is_affiliate": False,
            "label": "자급제폰 보러가기",
            "badge": "쿠팡 검색",
        }
    return None
