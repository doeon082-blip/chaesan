"""공휴일과 날씨: 질문 판정, 문장, 어댑터 응답 읽기, 엔진 경로 시험(가짜 서버와 가짜 어댑터만 쓴다)."""

from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta, timezone
from typing import Any

import httpx
import pytest

from app.chaesan.core import external
from app.chaesan.core.catalog import Catalog
from app.chaesan.core.correct import Vocab
from app.chaesan.core.engine import LIVE_BADGE, Engine
from app.chaesan.core.ports import Holiday, WeatherHour
from app.chaesan.local.answer_cache import is_cacheable
from app.chaesan.local.public_api import DataGoKrHolidays, DataGoKrWeather, base_time, make_holiday_source, make_weather_source
from tests.test_chaesan_api import UNKNOWN, Clock, FakeLLM, NoDB

KST = timezone(timedelta(hours=9))


@pytest.mark.parametrize("q", ["12월 공휴일 알려줘", "내년 공휴일은 언제야?", "내일 쉬는 날이야?", "다음 달에 연휴 있어?"])
def test_holiday_questions_are_recognised(q: str) -> None:
    assert external.is_holiday_question(q)


@pytest.mark.parametrize(
    "q", ["공휴일에 주차 요금은 얼마예요?", "연휴에 올림픽공원 운영해요?", "지난 연휴 이용자는?", "휴일 입장 요금이 궁금해요"]
)
def test_facility_or_past_questions_with_holiday_words_are_left_alone(q: str) -> None:
    assert not external.is_holiday_question(q)


@pytest.mark.parametrize("q", ["내일 날씨 어때?", "오늘 비 와?", "모레 몇 도야?", "내일 우산 필요해?"])
def test_weather_questions_are_recognised(q: str) -> None:
    assert external.is_weather_question(q)


@pytest.mark.parametrize(
    "q", ["내일 주차장 붐벼?", "비 오는 날 이용자는 몇 명이야?", "어제 날씨 어땠어?", "테니스장 날씨 영향이 있어요?"]
)
def test_weather_words_in_other_questions_are_left_alone(q: str) -> None:
    assert not external.is_weather_question(q)


def test_holiday_sentences_come_only_from_the_given_list() -> None:
    xmas = [Holiday(date(2026, 12, 25), "기독탄신일")]
    assert "기독탄신일" in external.holiday_answer(date(2026, 12, 25), date(2026, 12, 25), xmas)
    assert "공휴일로 올라 있지 않아요" in external.holiday_answer(date(2026, 12, 24), date(2026, 12, 24), xmas)
    assert "주말이라 쉬는 날" in external.holiday_answer(date(2026, 12, 26), date(2026, 12, 26), xmas)  # 토요일
    month = external.holiday_answer(date(2026, 12, 1), date(2026, 12, 31), xmas)
    assert "1일" in month and "12월 25일(금) 기독탄신일" in month
    assert "공휴일이 없어요" in external.holiday_answer(date(2026, 11, 1), date(2026, 11, 30), xmas)


def test_weather_summary_is_counted_by_code() -> None:
    d = date(2026, 12, 1)
    hours = [
        WeatherHour(d, 0, -2, 10, 0),
        WeatherHour(d, 12, 5, 60, 1),
        WeatherHour(d, 18, 3, 20, 0),
        WeatherHour(d + timedelta(days=1), 0, 9, 0, 0),
    ]
    text, rows = external.weather_summary(d, hours) or ("", [])
    assert "-2도에서 5도" in text and "강수확률은 가장 높을 때 60%" in text and "비나 눈이 올 것으로" in text
    assert [r["hour"] for r in rows] == [0, 12, 18] and "송파구 기준" in text
    assert external.weather_summary(date(2026, 12, 9), hours) is None


# --------------------------------------------------------------------------- 어댑터


HOLIDAY_ONE = {
    "response": {
        "header": {"resultCode": "00"},
        "body": {"items": {"item": {"dateName": "기독탄신일", "isHoliday": "Y", "locdate": 20261225}}},
    }
}
HOLIDAY_NONE = {"response": {"header": {"resultCode": "00"}, "body": {"items": ""}}}


def _run(coro: Any) -> Any:
    return asyncio.run(coro)


def test_holiday_adapter_reads_one_none_and_many_item_shapes_and_caches() -> None:
    calls = [0]
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        calls[0] += 1
        seen["url"] = str(request.url)
        return httpx.Response(200, json=HOLIDAY_ONE)

    a = DataGoKrHolidays("KEY1", transport=httpx.MockTransport(handler))
    assert _run(a.holidays(2026, 12)) == [Holiday(date(2026, 12, 25), "기독탄신일")]
    assert _run(a.holidays(2026, 12)) and calls[0] == 1 and "solMonth=12" in seen["url"]  # 같은 달은 다시 부르지 않는다
    assert "KEY1" not in repr(a)
    none = DataGoKrHolidays("KEY1", transport=httpx.MockTransport(lambda r: httpx.Response(200, json=HOLIDAY_NONE)))
    assert _run(none.holidays(2026, 11)) == []
    many = {
        "response": {
            "header": {"resultCode": "00"},
            "body": {
                "items": {
                    "item": [
                        {"dateName": "설날", "isHoliday": "Y", "locdate": 20270208},
                        {"dateName": "기념일", "isHoliday": "N", "locdate": 20270209},
                    ]
                }
            },
        }
    }
    ok = DataGoKrHolidays("KEY1", transport=httpx.MockTransport(lambda r: httpx.Response(200, json=many)))
    assert [h.name for h in _run(ok.holidays(2027, 2))] == ["설날"]  # 공휴일이 아닌 날은 뺀다


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(500),
        httpx.Response(200, text="<xml/>"),
        httpx.Response(200, json={"response": {"header": {"resultCode": "30"}}}),
        httpx.Response(200, json={}),
    ],
)
def test_public_api_failures_become_none(response: httpx.Response) -> None:
    assert _run(DataGoKrHolidays("K", transport=httpx.MockTransport(lambda r: response)).holidays(2026, 12)) is None
    assert (
        _run(
            DataGoKrWeather("K", transport=httpx.MockTransport(lambda r: response)).forecast(
                datetime(2026, 11, 30, 14, 0, tzinfo=KST)
            )
        )
        is None
    )


def test_weather_adapter_builds_hourly_rows_and_sends_the_right_base_time() -> None:
    seen: dict[str, Any] = {}
    items = [
        {"category": "TMP", "fcstDate": "20261201", "fcstTime": "0900", "fcstValue": "3"},
        {"category": "POP", "fcstDate": "20261201", "fcstTime": "0900", "fcstValue": "40"},
        {"category": "PTY", "fcstDate": "20261201", "fcstTime": "0900", "fcstValue": "1"},
        {"category": "WSD", "fcstDate": "20261201", "fcstTime": "0900", "fcstValue": "2.1"},
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(dict(request.url.params))
        return httpx.Response(200, json={"response": {"header": {"resultCode": "00"}, "body": {"items": {"item": items}}}})

    hours = _run(DataGoKrWeather("K", transport=httpx.MockTransport(handler)).forecast(datetime(2026, 11, 30, 14, 5, tzinfo=KST)))
    assert hours == [WeatherHour(date(2026, 12, 1), 9, 3, 40, 1)]
    assert seen["base_date"] == "20261130" and seen["base_time"] == "1100" and seen["dataType"] == "JSON"


def test_base_time_waits_for_the_publication_and_rolls_back_over_midnight() -> None:
    assert base_time(datetime(2026, 11, 30, 14, 5, tzinfo=KST)) == (date(2026, 11, 30), 11)  # 14시 발표는 14:15 이후
    assert base_time(datetime(2026, 11, 30, 14, 20, tzinfo=KST)) == (date(2026, 11, 30), 14)
    assert base_time(datetime(2026, 11, 30, 1, 0, tzinfo=KST)) == (date(2026, 11, 29), 23)


def test_factories_need_the_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATA_GO_KR_KEY", raising=False)
    assert make_holiday_source() is None and make_weather_source() is None
    monkeypatch.setenv("DATA_GO_KR_KEY", "abc")
    assert isinstance(make_holiday_source(), DataGoKrHolidays) and isinstance(make_weather_source(), DataGoKrWeather)


# --------------------------------------------------------------------------- 엔진


class FakeHolidays:
    def __init__(self, found: list[Holiday] | None) -> None:
        self.found = found

    async def holidays(self, year: int, month: int) -> list[Holiday] | None:
        return None if self.found is None else [h for h in self.found if (h.day.year, h.day.month) == (year, month)]


class FakeWeather:
    def __init__(self, hours: list[WeatherHour] | None) -> None:
        self.hours = hours

    async def forecast(self, now: datetime) -> list[WeatherHour] | None:
        return self.hours


def engine(holidays: Any = None, weather: Any = None) -> Engine:
    return Engine(
        db=NoDB(), llm=FakeLLM(UNKNOWN), clock=Clock(), catalog=Catalog({}, {}), vocab=Vocab({}, {}),
        holiday_source=holidays, weather_source=weather,
    )  # fmt: skip


def ask(e: Engine, q: str, **kw: Any) -> Any:
    return _run(e.ask(q, **kw))


def test_engine_answers_holiday_questions_with_code_only_and_no_ai() -> None:
    xmas = [Holiday(date(2026, 12, 25), "기독탄신일")]
    card = ask(engine(holidays=FakeHolidays(xmas)), "12월 공휴일 알려줘")
    assert card.status == "answered" and "기독탄신일" in card.answer and card.meta["llm_calls"] == 0
    assert card.sources[0]["id"] == "15012690" and LIVE_BADGE in card.badges and not is_cacheable(card)
    assert card.evidence_rows == [{"date": "2026-12-25", "name": "기독탄신일"}]
    down = ask(engine(holidays=FakeHolidays(None)), "12월 공휴일 알려줘")
    assert down.status == "info" and down.answer == external.MSG_EXTERNAL_DOWN


def test_engine_answers_tomorrows_weather_from_the_forecast_and_refuses_far_days() -> None:
    today = Clock.NOW.date() if hasattr(Clock, "NOW") else date(2026, 11, 28)
    tomorrow = today + timedelta(days=1)
    hours = [WeatherHour(tomorrow, 9, 1, 10, 0), WeatherHour(tomorrow, 15, 6, 30, 0)]
    card = ask(engine(weather=FakeWeather(hours)), "내일 날씨 어때?")
    assert card.status == "answered" and "1도에서 6도" in card.answer and card.sources[0]["id"] == "15084084"
    assert card.how["kind"] == "live" and card.meta["llm_calls"] == 0
    far = ask(engine(weather=FakeWeather(hours)), "다음 달 5일 날씨 알려줘")
    assert far.status == "info" and far.answer == external.MSG_NO_FORECAST
    assert ask(engine(weather=FakeWeather(None)), "내일 날씨 어때?").answer == external.MSG_EXTERNAL_DOWN


def test_without_sources_the_old_flow_is_unchanged() -> None:
    card = ask(engine(), "내일 날씨 어때?")
    assert card.meta["live"] is False and card.sources == []
