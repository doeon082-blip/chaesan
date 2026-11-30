"""한체산 실시간 주차현황 공개 API 어댑터(로컬, 서비스 공통으로 쓸 수 있는 httpx 호출).

주소는 공공데이터포털 개방목록(올림픽공원 실시간 주차현황, 15168686)에 한체산이 적어 둔 것이다. 요청 변수 apiKey는 한체산이 그
공개 서비스에 붙인 값이라 환경변수(KSPO_PARKING_API_KEY)에서만 읽는다(코드와 git에 두지 않는다).
응답은 JSON 목록 하나(`[{"parking_sum": 숫자}]`)로 확인했다. 모양이 다르거나 범위를 벗어나면 믿지 않고 None을 돌려준다.
상대 서버를 아끼려고 마지막 값을 짧게(20초) 들고 있다.
"""

from __future__ import annotations

import logging
import os
import time
from collections.abc import Callable
from typing import Final

import httpx

from app.chaesan.core.ports import LiveReading, LiveSource

logger = logging.getLogger(__name__)
URL: Final = "https://www.ksponco.or.kr/online/main/parkingorsApi.do"
TIMEOUT_S: Final = 5.0
TTL_S: Final = 20.0
MAX_PARKED: Final = 1_000_000  # 이보다 크면 API 오류로 본다(올림픽공원 주차 규모를 훨씬 넘는 값)


class HttpLiveParking:
    def __init__(
        self,
        api_key: str,
        *,
        timeout: float = TIMEOUT_S,
        ttl: float = TTL_S,
        transport: httpx.AsyncBaseTransport | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if not api_key.strip():
            raise ValueError("KSPO_PARKING_API_KEY가 비어 있습니다.")
        self._key, self._timeout, self._ttl, self._transport, self._clock = api_key.strip(), timeout, ttl, transport, clock
        self._last: tuple[float, LiveReading] | None = None

    def __repr__(self) -> str:  # 키가 로그에 딸려 나오지 않게
        return "HttpLiveParking()"

    async def parked_now(self) -> LiveReading | None:
        now = self._clock()
        if self._last is not None and now - self._last[0] < self._ttl:
            return self._last[1]
        try:
            async with httpx.AsyncClient(timeout=self._timeout, transport=self._transport) as client:
                resp = await client.get(URL, params={"apiKey": self._key})
                resp.raise_for_status()
                body = resp.json()
            value = body[0]["parking_sum"]
            parked = int(value)
            if isinstance(value, bool) or not 0 <= parked <= MAX_PARKED:
                raise ValueError("범위 밖")
        except (httpx.HTTPError, KeyError, IndexError, ValueError, TypeError) as exc:
            logger.warning("live parking failed: %s", type(exc).__name__)  # 주소와 키는 남기지 않는다
            return None
        reading = LiveReading(parked)
        self._last = (now, reading)
        return reading


def make_live_source() -> LiveSource | None:
    """환경변수 KSPO_PARKING_API_KEY가 있으면 실시간 주차 어댑터, 없으면 None(기능을 끈다)."""
    key = os.getenv("KSPO_PARKING_API_KEY", "").strip()
    return HttpLiveParking(key) if key else None
