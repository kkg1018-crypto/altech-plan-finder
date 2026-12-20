# 알테크 알뜰폰 1분 계산기 (`altech-plan-finder`)

![알테크 알뜰폰 1분 계산기 미리보기](preview.png)

김효진님의 네이버 블로그 **알테크 스토리**(`blog.naver.com/kkg1018`) 브랜드로 만든 알뜰폰 실시간 맞춤 비교·제휴 웹서비스입니다.
지금 내는 월 통신비와 데이터 사용량, 선호 통신망, 요금제 스타일을 고르면 **모요(Moyo) 공개 MCP API**에서 실시간으로 조회한
**추천 요금제 TOP 3**, **12개월 실제 총액(할인 종료 후 오르는 요금 반영)**, **1년 절약액**을 1분 만에 계산해 줍니다.

추가로 **24개월 총비용 비교** 섹션(3개 탭)이 있어 단말기·선택약정·가족/인터넷 결합할인까지 넣고 24개월 기준으로 비교할 수 있습니다.

- 탭 1 · 자급제 단말기 + 알뜰폰 vs 이통사 단말기(할부이자 5.9% 옵션·선택약정 25% 토글) — 모요 자급제 최저가 검색(`search_unlocked_phones`/`get_unlocked_phone`) 연동
- 탭 2 · 이통사 요금제(+부가서비스) vs 알뜰폰 요금제 TOP 3 — 24개월 총액 막대·차액 비교
- 탭 3 · 가족·인터넷 결합할인 포함 비교 — 결합 할인을 깨도 알뜰폰이 이득인지 24개월 총액·손익분기점 판정
- 모든 직접 입력 값은 프론트엔드에서 즉시 실시간 재계산됩니다.

- Flask + gunicorn, Render 무료 Web Service 배포 기준
- 모바일 퍼스트 UI (인스타 릴스·블로그 유입 → 스마트폰 기준)
- 알테크 달걀 캐릭터·로고·배너를 `static/`에 포함 (`downloads/altech_*`에서 생성)

## 구성

| 파일 | 설명 |
| --- | --- |
| `app.py` | Flask 서버 (화면, `/api/recommend`, `/api/config`, `/healthz`) |
| `moyo.py` | 모요 공개 MCP 클라이언트 (JSON-RPC 2.0, SSE 응답 대응, 30초 캐시) |
| `affiliates.py` | 제휴 링크 설정 로더·매칭 로직 (쿠팡 파트너스 유심/자급제 + 사업자별 제휴 링크) |
| `affiliates.json` | 제휴 링크 설정 파일 (쿠팡 파트너스 URL, 사업자별 매핑, 고지 문구) |
| `templates/index.html` | 모바일 퍼스트 계산기 화면 (CSS·JS 인라인) |
| `static/` | `altech-egg.png`, `altech-logo.jpg`, `favicon-192.png`, `altech-banner.jpg`, `manifest.json` |
| `tests/test_app.py` | 오프라인 단위 테스트 + (선택) 실시간 통합 테스트 |
| `scripts/screenshot.py` | 로컬 서버 모바일 뷰포트 스크린샷 (`preview.png`) |
| `scripts/browser_check.py` | 헤드리스 브라우저로 24개월 비교 탭 실시간 재계산 검증 |
| `requirements.txt` / `Procfile` / `render.yaml` | 설치·실행·Render 배포 설정 |

## 로컬 실행

```bash
cd work/altech-plan-finder
pip install -r requirements.txt
python app.py          # http://localhost:5000
# 또는
PORT=5000 gunicorn app:app --bind 0.0.0.0:$PORT --workers 1 --threads 8 --timeout 30
```

테스트:

```bash
python -m unittest discover -s tests -v
# 모요 실시간 API까지 확인하려면:
RUN_LIVE_TESTS=1 python -m unittest discover -s tests -v
```

## 계산 로직

### 입력 → 모요 API 매핑

| 입력 | 값 | 모요 `search_mobile_plans` 인자 |
| --- | --- | --- |
| 월 데이터 사용량 | `under5` (5GB 이하) | `min_data_gb: 5` |
| | `10to15` (10~15GB) | `min_data_gb: 10` |
| | `30to70` (30~70GB) | `min_data_gb: 30` |
| | `100plus` (100GB+ 무제한) | `min_data_gb: 100` (무제한 포함) |
| 선호 통신망 | `ALL` / `SKT` / `KT` / `LGU` | `ALL`이면 생략, 아니면 `mno: [값]` |
| 요금제 스타일 | `lifetime` (평생할인) | `discount_type: "LIFETIME"` |
| | `period` (기간할인 메뚜기) | `discount_type: "PERIOD"` |
| 정렬 | 공통 | `sort: "12m"` → `TOTAL_12_MONTHS`, `sort: "24m"` → `TOTAL_24_MONTHS_AFTER_PAYBACK` (24개월 비교 섹션), `limit: 20` → 상위 3개 |

- **12개월 실제 총액**: 모요 `fee.total_12_months`(1~12개월 구간별 월 요금 합계). 없으면 `fee.phases`로 직접 계산.
- **24개월 총액**: 모요 `fee.total_24_months`. 없으면 `fee.phases`로 직접 계산(24개월 합산).
- **1년 절약액**: `현재 월 통신비 × 12 − 12개월 총액`. 24개월 비교에서는 `savings_24`(24개월 절약액)도 함께 제공.
- **월평균**: `12개월 총액 ÷ 12` (`monthly_avg_12`), `24개월 총액 ÷ 24` (`monthly_avg_24`).
- **요금 흐름 표시**: `fee.phases`를 `1~12개월 월 10원 → 13개월~ 월 4,800원` 형태로 보여 주고, `discount_ends_after_month`·`fee_increase_after_discount`로 할인 종료 후 오르는 금액을 안내합니다.
- **공식 신청 링크**: 상위 3개 요금제마다 `get_mobile_plan_apply_link`를 호출해 모요 공식 신청 URL을 받습니다. 실패하면 요금제 `url`로 폴백.

### 모요 공개 MCP API

- 엔드포인트: `POST https://api.moyoplan.com/open-api/mcp/public`
- 헤더: `Content-Type: application/json`, `Accept: application/json, text/event-stream`
- 로그인·API 키 없이 무료 사용. `tools/call`로 `search_mobile_plans`, `get_mobile_plan_apply_link` 등을 호출합니다.
- 같은 조건의 조회 결과는 서버 메모리에서 30초만 캐시합니다(실시간성을 유지하면서 공개 API 부하를 줄임).

## 24개월 총비용 비교 (3탭) 계산식

모든 계산은 브라우저에서 즉시 이뤄지며, 알뜰폰 요금제는 24개월 비교 섹션의 조건(데이터·통신망·스타일)으로 `/api/recommend`를 `sort: "24m"`(24개월 실부담 순)으로 호출한 **24개월 최저가 TOP 3**입니다.

### 탭 1 · 자급제 + 알뜰폰 vs 이통사 단말기

- 자급제 + 알뜰폰 24개월 = `자급제 단말기 가격 + 알뜰폰 요금제 total_24_months`
- 이통사 24개월 = `(이통사 단말기 실구매가 + 할부이자) + (이통사 월 요금 × 24)`
  - 할부이자(옵션): `실구매가 × 5.9% × 24/12` (단리)
  - 선택약정 25%(옵션): `이통사 월 요금 × 0.75`
- 자급제 단말기 가격은 직접 입력하거나, **모요 자급제 최저가로 찾기**(`search_unlocked_phones` → 기종 선택 → `get_unlocked_phone` 최저가·판매처)로 채울 수 있습니다.

### 탭 2 · 이통사 요금제 vs 알뜰폰 요금제

- 이통사 24개월 = `(이통사 월 요금 + 부가서비스·유료 옵션) × 24`
- 알뜰폰 TOP 3 각각의 `total_24_months`와 막대·차액으로 나란히 비교

### 탭 3 · 가족·인터넷 결합할인 포함 비교

- 이통사 유지 실부담(월) = `이통사 월 요금 − 가족·인터넷 결합 할인(월)` → 24개월 총액
- 알뜰폰 전환 24개월 = `알뜰폰 total_24_months + 인터넷 할인 변동 × 24 + 전환 일회성 비용`
  - 인터넷 할인 변동: 유지(0) / 할인 감액(+월 감액액) / 알뜰폰 결합 추가 할인(−월 할인액)
- 월 절약액 = `이통사 유지 실부담(월) − 알뜰폰 월 실부담`
- 손익분기점 = `전환 일회성 비용 ÷ 월 절약액` (올림, 개월) — 월 절약액이 0 이하면 "없음"으로 표시

## 제휴 링크(수익화) 설정

이해충돌 안전선을 지키기 위해 **기본은 모요 공식 신청 링크(`get_mobile_plan_apply_link`)**를 쓰고,
아래 설정이 채워진 사업자·상품만 제휴 링크로 우선 연결합니다. 하단에는 항상 제휴·광고 고지 문구가 표시됩니다.

### 1) 쿠팡 파트너스 (유심·자급제폰)

`affiliates.json`의 `coupang` 또는 Render 환경변수로 설정합니다.

| 설정 | 환경변수 | 설명 |
| --- | --- | --- |
| `usim_urls.ALL` | `COUPANG_USIM_URL` | 모든 망 공통 호환 유심(원칩 등) 파트너스 링크 |
| `usim_urls.SKT` | `COUPANG_USIM_URL_SKT` | SKT 망 전용 유심 링크 (없으면 ALL 사용) |
| `usim_urls.KT` | `COUPANG_USIM_URL_KT` | KT 망 전용 |
| `usim_urls.LGU` | `COUPANG_USIM_URL_LGU` | LG U+ 망 전용 |
| `unlocked_phone_url` | `COUPANG_UNLOCKED_URL` | 자급제폰 파트너스 링크 |
| `partners_id` | `COUPANG_PARTNERS_ID` | 쿠팡 파트너스 ID (기록·관리용) |
| `search_fallback` | – | 파트너스 링크가 없을 때 쿠팡 검색 링크로 버튼을 유지할지 (기본 `true`) |

쿠팡 파트너스 링크는 파트너스 대시보드에서 상품 링크를 만들어 나오는 `https://link.coupang.com/a/...` 주소를 그대로 넣으면 됩니다.
파트너스 링크가 비어 있으면 버튼에는 "쿠팡 검색" 배지가 붙은 일반 검색 링크가 연결됩니다(제휴 아님).

### 2) 사업자별 제휴·친구추천 링크 (U+유모바일, KT엠모바일 등)

`affiliates.json`의 `carriers` 배열에 항목을 추가하고 `url`을 채운 뒤 `enabled: true`로 바꾸면,
해당 사업자 요금제 카드의 신청 버튼이 모요 공식 신청 대신 **제휴 링크(AD 배지)**로 우선 연결됩니다.

```json
{
  "operator_id": 14,
  "operator_name": "U+유모바일",
  "mno": "LGU",
  "url": "https://...제휴링크...",
  "label": "U+유모바일 친구추천으로 신청하기",
  "note": "",
  "enabled": true
}
```

- 매칭 순서: ① `operator_id` 정확 일치(모요 `operator_id` = `carrier_id`) → ② `operator_name` 정확 일치(공백·대소문자 무시) → ③ 부분 일치. `mno`를 적으면 해당 망 요금제에만 적용됩니다.
- 주요 모요 사업자 ID: `14` U+유모바일, `3` KT엠모바일, `38` 티플러스, `13` 쉐이크모바일, `34` 이야기모바일, `30` 모빙, `33` 이지모바일, `31` 인스모바일, `23` 에이모바일, `9` 더원모바일, `19` KT스카이라이프.
- Render에서는 파일 대신 환경변수 `AFFILIATE_CARRIERS_JSON`에 위 배열(JSON 문자열)을 넣어도 됩니다. 파일보다 먼저 매칭됩니다.
- 제휴 링크가 연결된 카드는 신청 버튼 옆에 `AD` 배지와 `rel="sponsored"`가 붙고, 카드 하단에 "모요에서 자세히 보기" 링크가 함께 남습니다.

### 3) 고지 문구

`affiliates.json`의 `disclosure` 또는 환경변수 `AFFILIATE_DISCLOSURE`로 바꿀 수 있습니다. 기본 문구:

> 이 페이지는 알테크 스토리의 제휴(쿠팡 파트너스·통신사 추천 링크) 활동으로 수수료를 받을 수 있습니다. 요금제 정보는 모요(Moyo) 공개 API에서 실시간으로 제공되며, 표시된 절약 금액은 입력하신 현재 요금 기준 추정치입니다. 가입 전 사업자 신청 화면에서 최종 요금·혜택·조건을 꼭 확인하세요.

## Render 배포

1. GitHub(`kkg1018-crypto/altech-plan-finder`) 저장소를 Render에 연결 → **New → Web Service**.
2. 설정:
   - Runtime: `Python`
   - Build Command: `pip install -r requirements.txt`
   - Start Command: `gunicorn app:app --bind 0.0.0.0:$PORT --workers 1 --threads 8 --timeout 30`
   - Instance Type: `Free`
3. 환경변수(선택): `COUPANG_USIM_URL`, `COUPANG_UNLOCKED_URL`, `AFFILIATE_CARRIERS_JSON` 등.
4. `render.yaml`을 포함해 두었으므로 Render **Blueprints → New Blueprint Instance**로 저장소를 고르면 한 번에 서비스가 만들어집니다(비어 있는 유료/선택 항목은 배포 시 입력 또는 비워 두면 됨).

> 주의: Render 무료 플랜은 일정 시간 요청이 없으면 슬립 상태가 됩니다. 첫 접속 시 깨어나는 데 30~50초 정도 걸릴 수 있습니다.

## API

| 메서드 | 경로 | 설명 |
| --- | --- | --- |
| GET | `/` | 계산기 화면 (1분 계산기 + 24개월 비교 3탭) |
| POST | `/api/recommend` | `{"current_fee": 60000, "data_band": "10to15", "mno": "ALL", "style": "lifetime", "sort": "12m"}` (`sort`는 `12m` 또는 `24m`, 생략 시 `12m`) → TOP 3·절약액·24개월 총액·제휴 링크 |
| GET | `/api/unlocked-phones?q=갤럭시 S26` | 모요 자급제 기종 검색 (q 없으면 인기 기종) |
| GET | `/api/unlocked-phones/<sku_code>` | 모요 자급제 기종 상세·최저가 판매처 |
| GET | `/api/config` | 고지 문구, 제휴 설정 상태, 선택 옵션 목록 |
| GET | `/healthz` | `{"ok": true}` |

## 출처·주의

- 요금제 정보: 모요(Moyo) 공개 API (`api.moyoplan.com/open-api/mcp/public`). 표시된 가격·혜택은 조회 시점 기준이며 사업자 사정에 따라 달라질 수 있습니다.
- 본 계산기는 정보 제공 목적이며, 특정 통신사 가입을 강제하지 않습니다. 가입 전 사업자 신청 화면에서 최종 조건을 확인하세요.
