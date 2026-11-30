"""공공데이터포털 표준 오픈API 어댑터: 한국천문연구원 특일 정보와 기상청 단기예보.

인증키는 환경변수 DATA_GO_KR_KEY(공공데이터포털 계정의 일반 인증키, Decoding 형태)에서만 읽고 코드와 git에 두지 않는다.
키는 요청 변수로만 보내고 로그와 오류 문장에 남기지 않는다(`repr`도 숨긴다).
응답 모양을 확인한 대로만 읽고, 다르면 믿지 않고 None을 돌려준다.
상대 서버를 아끼려고 공휴일은 하루, 예보는 20분 동안 들고 있는다.
"""

from __future__ import annotations

import logging
import os
import time
from collections.abc import Callable
from datetime import date, datetime, timedelta
from typing import Any, Final

import httpx

from app.chaesan.core.ports import Holiday, HolidaySource, WeatherHour, WeatherSource

logger = logging.getLogger(__name__)
HOLIDAY_URL: Final = "https://apis.data.go.kr/B090041/openapi/service/SpcdeInfoService/getRestDeInfo"
WEATHER_URL: Final = "https://apis.data.go.kr/1360000/VilageFcstInfoService_2.0/getVilageFcst"
TIMEOUT_S: Final = 8.0
HOLIDAY_TTL_S: Final = 86400.0
WEATHER_TTL_S: Final = 1200.0
GRID: Final = (62, 126)  # 송파구(올림픽공원) 격자. 기상청 격자표로 한 번 더 확인할 것
BASE_HOURS: Final = (2, 5, 8, 11, 14, 17, 20, 23)  # 단기예보 발표 시각
READY_MINUTES: Final = 15  # 발표 직후에는 자료가 아직 없을 수 있어 이만큼 기다린 뒤의 것을 쓴다


def _items(body: dict[str, Any]) -> list[dict[str, Any]]:
    """응답의 item 목록. 한 개면 사전, 여러 개면 목록, 없으면 빈 글자로 오는 모양을 모두 목록으로 맞춘다."""
    items = body["response"]["body"]["items"]
    if not items:
        return []
    item = items["item"]
    return [item] if isinstance(item, dict) else list(item)


class _Client:
    def __init__(self, key: str, transport: httpx.AsyncBaseTransport | None, clock: Callable[[], float]) -> None:
        if not key.strip():
            raise ValueError("DATA_GO_KR_KEY가 비어 있습니다.")
        self._key, self._transport, self._clock = key.strip(), transport, clock

    def __repr__(self) -> str:  # 키가 로그에 딸려 나오지 않게
        return f"{type(self).__name__}()"

    async def _get(self, url: str, params: dict[str, Any]) -> dict[str, Any] | None:
        try:
            async with httpx.AsyncClient(timeout=TIMEOUT_S, transport=self._transport) as client:
                resp = await client.get(url, params={**params, "ServiceKey": self._key})
                resp.raise_for_status()
                body: dict[str, Any] = resp.json()
            if str(body["response"]["header"]["resultCode"]) != "00":
                raise ValueError("결과 코드")
            return body
        except (httpx.HTTPError, KeyError, ValueError, TypeError) as exc:
            logger.warning("public api failed: %s", type(exc).__name__)  # 주소와 키는 남기지 않는다
            return None


class DataGoKrHolidays(_Client):
    def __init__(
        self, key: str, *, transport: httpx.AsyncBaseTransport | None = None, clock: Callable[[], float] = time.monotonic
    ) -> None:
        super().__init__(key, transport, clock)
        self._cache: dict[tuple[int, int], tuple[float, list[Holiday]]] = {}

    async def holidays(self, year: int, month: int) -> list[Holiday] | None:
        hit = self._cache.get((year, month))
        if hit is not None and self._clock() - hit[0] < HOLIDAY_TTL_S:
            return hit[1]
        body = await self._get(HOLIDAY_URL, {"solYear": year, "solMonth": f"{month:02d}", "_type": "json", "numOfRows": 50})
        if body is None:
            return None
        try:
            found = [
                Holiday(datetime.strptime(str(i["locdate"]), "%Y%m%d").date(), str(i["dateName"]))
                for i in _items(body)
                if str(i.get("isHoliday")) == "Y"
            ]
        except (KeyError, ValueError, TypeError) as exc:
            logger.warning("holiday parse failed: %s", type(exc).__name__)
            return None
        self._cache[(year, month)] = (self._clock(), found)
        return found


def base_time(now: datetime) -> tuple[date, int]:
    """지금 쓸 수 있는 가장 최근의 단기예보 발표 시각(날짜, 시)."""
    ready = now - timedelta(minutes=READY_MINUTES)
    for hour in reversed(BASE_HOURS):
        if ready.hour >= hour:
            return ready.date(), hour
    return ready.date() - timedelta(days=1), BASE_HOURS[-1]


class DataGoKrWeather(_Client):
    def __init__(
        self, key: str, *, transport: httpx.AsyncBaseTransport | None = None, clock: Callable[[], float] = time.monotonic
    ) -> None:
        super().__init__(key, transport, clock)
        self._last: tuple[float, tuple[date, int], list[WeatherHour]] | None = None

    async def forecast(self, now: datetime) -> list[WeatherHour] | None:
        base = base_time(now)
        if self._last is not None and self._last[1] == base and self._clock() - self._last[0] < WEATHER_TTL_S:
            return self._last[2]
        params = {
            "base_date": base[0].strftime("%Y%m%d"),
            "base_time": f"{base[1]:02d}00",
            "nx": GRID[0],
            "ny": GRID[1],
            "pageNo": 1,
            "numOfRows": 1000,
            "dataType": "JSON",
        }
        body = await self._get(WEATHER_URL, params)
        if body is None:
            return None
        try:
            cells: dict[tuple[date, int], dict[str, int]] = {}
            for i in _items(body):
                if i["category"] not in ("TMP", "POP", "PTY"):
                    continue
                day = datetime.strptime(str(i["fcstDate"]), "%Y%m%d").date()
                cells.setdefault((day, int(str(i["fcstTime"])[:2])), {})[str(i["category"])] = int(float(i["fcstValue"]))
            hours = [WeatherHour(d, h, c.get("TMP"), c.get("POP"), c.get("PTY")) for (d, h), c in sorted(cells.items())]
        except (KeyError, ValueError, TypeError) as exc:
            logger.warning("weather parse failed: %s", type(exc).__name__)
            return None
        if not hours:
            return None
        self._last = (self._clock(), base, hours)
        return hours


def make_holiday_source() -> HolidaySource | None:
    key = os.getenv("DATA_GO_KR_KEY", "").strip()
    return DataGoKrHolidays(key) if key else None


def make_weather_source() -> WeatherSource | None:
    key = os.getenv("DATA_GO_KR_KEY", "").strip()
    return DataGoKrWeather(key) if key else None
