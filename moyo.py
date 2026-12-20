"""모요(Moyo) 공개 MCP API 클라이언트.

- 엔드포인트: https://api.moyoplan.com/open-api/mcp/public (POST JSON-RPC 2.0)
- 로그인/API 키 없이 무료 공개 도구를 호출한다.
- 도구 결과는 result.structuredContent(없으면 content[0].text 의 JSON)를 돌려준다.
"""

from __future__ import annotations

import json
import threading
import time
from typing import Any

import requests

MOYO_MCP_URL = "https://api.moyoplan.com/open-api/mcp/public"
DEFAULT_TIMEOUT = 12.0
DEFAULT_CACHE_TTL = 30.0  # 실시간 조회이되, 같은 조건의 연속 요청은 30초만 재사용


class MoyoError(RuntimeError):
    """모요 API 호출·해석 실패."""


class MoyoClient:
    def __init__(
        self,
        endpoint: str = MOYO_MCP_URL,
        timeout: float = DEFAULT_TIMEOUT,
        cache_ttl: float = DEFAULT_CACHE_TTL,
    ) -> None:
        self.endpoint = endpoint
        self.timeout = timeout
        self.cache_ttl = cache_ttl
        self._cache: dict[tuple[str, str], tuple[float, Any]] = {}
        self._lock = threading.Lock()
        self._session = requests.Session()
        self._session.headers.update(
            {
                "Content-Type": "application/json",
                "Accept": "application/json, text/event-stream",
            }
        )

    # ------------------------------------------------------------------ transport
    def _parse_body(self, resp: requests.Response) -> dict:
        content_type = resp.headers.get("Content-Type", "")
        if "text/event-stream" in content_type:
            events: list[dict] = []
            for line in resp.text.splitlines():
                line = line.strip()
                if not line.startswith("data:"):
                    continue
                payload = line[5:].strip()
                if not payload or payload == "[DONE]":
                    continue
                try:
                    events.append(json.loads(payload))
                except json.JSONDecodeError:
                    continue
            for ev in events:
                if isinstance(ev, dict) and ("result" in ev or "error" in ev):
                    return ev
            if events:
                return events[-1]
            raise MoyoError("모요 API 응답을 해석하지 못했습니다.")
        try:
            return resp.json()
        except ValueError as exc:
            raise MoyoError(f"모요 API 응답이 JSON이 아닙니다. (HTTP {resp.status_code})") from exc

    def _post_rpc(self, method: str, params: dict) -> dict:
        payload = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
        last_error: Exception | None = None
        for attempt in range(2):
            try:
                resp = self._session.post(self.endpoint, json=payload, timeout=self.timeout)
            except requests.RequestException as exc:
                last_error = exc
                if attempt == 0:
                    time.sleep(0.4)
                    continue
                raise MoyoError(f"모요 API 연결 실패: {exc}") from exc

            if resp.status_code in (429,) or resp.status_code >= 500:
                last_error = MoyoError(f"모요 API 일시 오류 (HTTP {resp.status_code})")
                if attempt == 0:
                    time.sleep(0.4)
                    continue
                raise last_error
            if resp.status_code >= 400:
                raise MoyoError(f"모요 API 요청 실패 (HTTP {resp.status_code})")
            return self._parse_body(resp)
        raise MoyoError(f"모요 API 연결 실패: {last_error}")

    # -------------------------------------------------------------------- tools
    def call_tool(self, name: str, arguments: dict | None = None, use_cache: bool = True) -> Any:
        arguments = {k: v for k, v in (arguments or {}).items() if v is not None}
        cache_key = (name, json.dumps(arguments, sort_keys=True, ensure_ascii=False))
        now = time.time()
        if use_cache and self.cache_ttl > 0:
            with self._lock:
                hit = self._cache.get(cache_key)
                if hit and now - hit[0] < self.cache_ttl:
                    return hit[1]

        rpc = self._post_rpc("tools/call", {"name": name, "arguments": arguments})
        if "error" in rpc and rpc["error"]:
            err = rpc["error"]
            message = err.get("message") if isinstance(err, dict) else str(err)
            raise MoyoError(message or "모요 API 오류")

        result = rpc.get("result") or {}
        if result.get("isError"):
            text = ""
            for content in result.get("content", []):
                if isinstance(content, dict) and content.get("type") == "text":
                    text = content.get("text", "")
                    break
            raise MoyoError(text or "모요 도구 호출 오류")

        data = result.get("structuredContent")
        if data is None:
            for content in result.get("content", []):
                if isinstance(content, dict) and content.get("type") == "text":
                    try:
                        data = json.loads(content["text"])
                        break
                    except (KeyError, json.JSONDecodeError):
                        continue
        if data is None:
            raise MoyoError("모요 API 결과가 비어 있습니다.")

        if use_cache and self.cache_ttl > 0:
            with self._lock:
                self._cache[cache_key] = (time.time(), data)
        return data

    def search_mobile_plans(self, **arguments: Any) -> dict:
        return self.call_tool("search_mobile_plans", arguments)

    def get_mobile_plan_apply_link(self, plan_id: int) -> dict:
        # "부를 때마다 새 주소를 줍니다" → 캐시하지 않는다.
        return self.call_tool("get_mobile_plan_apply_link", {"plan_id": plan_id}, use_cache=False)
