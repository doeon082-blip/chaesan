"""공휴일과 날씨 질문 판정과 답 문장(코드만 쓴다, AI 없음).

공공데이터포털의 한국천문연구원 특일 정보(15012690)와 기상청 단기예보(15084084) 값을 그대로 전한다.
값을 바꾸거나 해석을 덧붙이지 않는다. 판정은 좁게 잡는다: 공휴일은 '공휴일, 연휴, 빨간 날'이 있고 시설 낱말이 없을 때만,
날씨는 날씨 낱말이 있고 주차나 이용자 같은 낱말이 없을 때만 이 경로로 온다. 그래서 기존 질문의 답이 바뀌지 않는다.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import date, timedelta
from typing import Final

from app.chaesan.core.ports import Holiday, MidDay, WeatherHour

_HOLIDAY: Final = re.compile(r"공휴일|연휴|빨간\s*날|쉬는\s*날|대체\s*휴일")
_WEATHER: Final = re.compile(r"날씨|기온|몇\s*도|비\s*(?:와|오|올)|눈\s*(?:와|오|올)|우산|강수|춥|추워|더워|덥")
_FACILITY: Final = re.compile(r"주차|이용|입장|운영|요금|예약|대관|강좌|수강|테니스|수영|시설|붐비|붐벼|혼잡|행사|공연")
_PAST: Final = re.compile(r"어제|그제|작년|지난|예전|옛날|과거")
_DAYS: Final = ("월", "화", "수", "목", "금", "토", "일")

SOURCE_HOLIDAY: Final = {
    "id": "15012690",
    "name": "한국천문연구원 특일 정보",
    "period": None,
    "url": "https://www.data.go.kr/data/15012690/openapi.do",
}
SOURCE_WEATHER: Final = {
    "id": "15084084",
    "name": "기상청 단기예보 조회서비스",
    "period": None,
    "url": "https://www.data.go.kr/data/15084084/openapi.do",
}
SOURCE_MID: Final = {
    "id": "15059468",
    "name": "기상청 중기예보 조회서비스",
    "period": None,
    "url": "https://www.data.go.kr/data/15059468/openapi.do",
}
MID_NOTE: Final = "서울 기준 중기예보라서 올림픽공원의 실제 날씨와 다를 수 있고, 시간이 지나면 바뀔 수 있어요."
MSG_NO_FORECAST: Final = "기상청 단기예보는 오늘부터 3일 뒤까지만 있어요. 그 밖의 날씨는 알려 드릴 수 없어요."
MSG_EXTERNAL_DOWN: Final = "지금은 공공데이터포털에서 값을 불러오지 못했어요. 잠시 뒤에 다시 물어봐 주세요."
GRID_NOTE: Final = "송파구 기준 예보라서 올림픽공원의 실제 날씨와 조금 다를 수 있어요."
FORECAST_DAYS: Final = 3  # 단기예보는 오늘부터 며칠 뒤까지만 있다(그 밖의 날은 예보가 없다)


def is_holiday_question(text: str) -> bool:
    return bool(_HOLIDAY.search(text) and not _FACILITY.search(text) and not _PAST.search(text))


def is_weather_question(text: str) -> bool:
    return bool(_WEATHER.search(text) and not _FACILITY.search(text) and not _PAST.search(text))


def weekday(day: date) -> str:
    return _DAYS[day.weekday()]


def holiday_answer(start: date, end: date, found: Sequence[Holiday]) -> str:
    """하루를 물으면 그날이 공휴일인지, 기간을 물으면 그 기간의 공휴일 목록을 말한다. 주말 여부는 코드가 요일로 알려 준다."""
    inside = sorted((h for h in found if start <= h.day <= end), key=lambda h: h.day)
    if start == end:
        label = f"{start.month}월 {start.day}일({weekday(start)}요일)"
        if inside:
            return f"{label}은 공휴일이에요: {inside[0].name}(한국천문연구원 특일 정보 기준)."
        weekend = " 주말이라 쉬는 날이긴 해요." if start.weekday() >= 5 else ""
        return f"{label}은 한국천문연구원 특일 정보에 공휴일로 올라 있지 않아요.{weekend}"
    scope = (
        f"{start.year}년 {start.month}월"
        if (start.month, start.year) == (end.month, end.year)
        else f"{start.year}년 {start.month}월부터 {end.month}월까지"
    )
    if not inside:
        return f"{scope}에는 한국천문연구원 특일 정보에 공휴일이 없어요."
    items = ", ".join(f"{h.day.month}월 {h.day.day}일({weekday(h.day)}) {h.name}" for h in inside)
    return f"{scope} 공휴일은 {len(inside)}일이에요: {items}. 임시공휴일이나 대체공휴일은 지정되면 목록에 더해져요."


def weather_summary(day: date, hours: Sequence[WeatherHour]) -> tuple[str, list[dict[str, int | None]]] | None:
    """그날의 시간별 예보에서 최저와 최고 기온, 강수확률 최댓값, 강수 여부를 코드가 센다. 값이 없으면 None."""
    rows = [h for h in hours if h.day == day]
    temps = [h.temp for h in rows if h.temp is not None]
    if not rows or not temps:
        return None
    chance = max((h.rain_chance for h in rows if h.rain_chance is not None), default=None)
    wet = any((h.precipitation or 0) > 0 for h in rows)
    rain = "비나 눈이 올 것으로 예보돼 있어요" if wet else "비나 눈 예보는 없어요"
    chance_text = f", 강수확률은 가장 높을 때 {chance}%" if chance is not None else ""
    text = (
        f"{day.month}월 {day.day}일({weekday(day)}) 기상청 단기예보로는 "
        f"기온이 {min(temps)}도에서 {max(temps)}도{chance_text}예요. "
        f"{rain}. {GRID_NOTE} 예보는 시간이 지나면 바뀔 수 있어요."
    )
    table = [{"hour": h.hour, "rain_chance": h.rain_chance, "temp": h.temp} for h in sorted(rows, key=lambda h: h.hour)]
    return text, table


def mid_summary(day: date, days: Sequence[MidDay]) -> tuple[str, list[dict[str, int | str | None]]] | None:
    """그날의 중기예보(최저, 최고 기온, 강수확률, 날씨 글)를 코드가 그대로 문장으로 만든다. 그날 값이 없으면 None."""
    found = next((d for d in days if d.day == day), None)
    if found is None:
        return None
    parts = []
    if found.temp_min is not None and found.temp_max is not None:
        parts.append(f"기온은 {found.temp_min}도에서 {found.temp_max}도")
    if found.rain_chance is not None:
        parts.append(f"강수확률은 {found.rain_chance}%")
    if found.sky:
        parts.append(f"날씨는 '{found.sky}'")
    if not parts:
        return None
    text = f"{day.month}월 {day.day}일({weekday(day)}) 기상청 중기예보로는 {', '.join(parts)}예요. {MID_NOTE}"
    row: dict[str, int | str | None] = {
        "date": day.isoformat(),
        "temp_min": found.temp_min,
        "temp_max": found.temp_max,
        "rain_chance": found.rain_chance,
        "sky": found.sky,
    }
    return text, [row]


def mid_days_ok(day: date, today: date) -> bool:
    """단기예보(오늘부터 3일) 다음 날부터 10일 뒤까지가 중기예보 범위다."""
    return today + timedelta(days=FORECAST_DAYS + 1) <= day <= today + timedelta(days=10)


def weather_days_ok(day: date, today: date) -> bool:
    return today <= day <= today + timedelta(days=FORECAST_DAYS)
