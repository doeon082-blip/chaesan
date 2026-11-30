"""기상청 중기예보(4~10일 뒤 날씨): 발표 시각 계산, 응답 읽기, 문장, 엔진 경로(가짜 서버와 가짜 어댑터만 쓴다)."""

from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta, timezone
from typing import Any

import httpx

from app.chaesan.core import external
from app.chaesan.core.catalog import Catalog
from app.chaesan.core.correct import Vocab
from app.chaesan.core.engine import Engine
from app.chaesan.core.ports import MidDay
from app.chaesan.local.public_api import DataGoKrMid, mid_bases
from tests.test_chaesan_api import UNKNOWN, Clock, FakeLLM, NoDB

KST = timezone(timedelta(hours=9))
NOW = datetime(2026, 11, 30, 17, 36, tzinfo=KST)


def _run(coro: Any) -> Any:
    return asyncio.run(coro)


def test_mid_bases_are_newest_first_and_wait_for_publication() -> None:
    assert mid_bases(NOW)[0] == "202611300600"  # 18시 발표는 아직 안 났다
    after = mid_bases(datetime(2026, 11, 30, 18, 40, tzinfo=KST))
    assert after[0] == "202611301800" and after == sorted(after, reverse=True) and len(set(after)) == 3
    assert mid_bases(datetime(2026, 11, 30, 1, 0, tzinfo=KST))[0] == "202611291800"


def _server(has_latest: bool) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        p = dict(request.url.params)
        if p["tmFc"] == "202611300600" and not has_latest:
            return httpx.Response(200, json={"response": {"header": {"resultCode": "03", "resultMsg": "NO_DATA"}}})
        if request.url.path.endswith("getMidTa"):
            item = {"regId": p["regId"], "taMin5": 6, "taMax5": 14, "taMin9": 5, "taMax9": 9}
        else:
            item = {
                "regId": p["regId"],
                "rnSt5Am": 10,
                "rnSt5Pm": 30,
                "wf5Am": "맑음",
                "wf5Pm": "흐림",
                "rnSt9": 30,
                "wf9": "흐림",
            }
        return httpx.Response(200, json={"response": {"header": {"resultCode": "00"}, "body": {"items": {"item": [item]}}}})

    return httpx.MockTransport(handler)


def test_adapter_falls_back_to_the_previous_issue_and_reads_both_forms() -> None:
    days = _run(DataGoKrMid("K", transport=_server(False)).days(NOW))
    # 발표일(11-29) 기준 5일 뒤는 12-04: 오전, 오후가 나뉜 날은 둘 중 큰 확률과 오후 날씨, 9일 뒤는 하루 값
    assert MidDay(date(2026, 12, 4), 6, 14, 30, "흐림") in days
    assert MidDay(date(2026, 12, 8), 5, 9, 30, "흐림") in days


def test_adapter_returns_none_when_every_issue_is_empty() -> None:
    def empty(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"response": {"header": {"resultCode": "03"}}})

    assert _run(DataGoKrMid("K", transport=httpx.MockTransport(empty)).days(NOW)) is None


def test_mid_range_is_day_four_to_ten() -> None:
    today = date(2026, 11, 30)
    assert not external.mid_days_ok(today + timedelta(days=3), today)
    assert external.mid_days_ok(today + timedelta(days=4), today)
    assert external.mid_days_ok(today + timedelta(days=10), today)
    assert not external.mid_days_ok(today + timedelta(days=11), today)


def test_mid_sentence_uses_only_given_values() -> None:
    d = date(2026, 12, 5)
    text, rows = external.mid_summary(d, [MidDay(d, 3, 9, 40, "흐리고 비")]) or ("", [])
    assert "3도에서 9도" in text and "40%" in text and "흐리고 비" in text and "중기예보" in text
    assert rows[0]["temp_max"] == 9
    assert external.mid_summary(d, [MidDay(date(2026, 12, 6), 1, 2, 3, "맑음")]) is None
    assert external.mid_summary(d, [MidDay(d, None, None, None, None)]) is None


class FakeMid:
    def __init__(self, days: list[MidDay] | None) -> None:
        self.found = days

    async def days(self, now: datetime) -> list[MidDay] | None:
        return self.found


class FakeWeather:
    async def forecast(self, now: datetime) -> None:
        return None


def _engine(mid: Any) -> Engine:
    return Engine(
        db=NoDB(), llm=FakeLLM(UNKNOWN), clock=Clock(), catalog=Catalog({}, {}), vocab=Vocab({}, {}),
        weather_source=FakeWeather(), mid_source=mid,
    )  # fmt: skip


def test_engine_answers_a_week_ahead_with_code_only_and_hands_over_otherwise() -> None:
    today = date(2026, 11, 28)
    d = today + timedelta(days=7)
    q = f"{d.month}월 {d.day}일 날씨 어때?"
    card = _run(_engine(FakeMid([MidDay(d, 2, 8, 20, "맑음")])).ask(q))
    assert card.status == "answered" and "2도에서 8도" in card.answer and card.sources[0]["id"] == "15059468"
    assert card.meta["llm_calls"] == 0 and card.how["kind"] == "live"
    down = _run(_engine(FakeMid(None)).ask(q))
    assert down.status == "info" and down.answer == external.MSG_EXTERNAL_DOWN


def test_weekend_weather_joins_each_day_and_late_night_today_has_a_clear_message() -> None:
    from app.chaesan.core.ports import WeatherHour

    today = date(2026, 11, 28)  # 토요일
    sat, sun = today + timedelta(days=7), today + timedelta(days=8)
    mid = FakeMid([MidDay(sat, 1, 5, 30, "맑음"), MidDay(sun, 0, 4, 60, "흐리고 비")])
    card = _run(_engine(mid).ask("다음 주 토요일 날씨는?"))
    assert card.status == "answered" and "1도에서 5도" in card.answer and card.meta["llm_calls"] == 0

    class Hours:
        async def forecast(self, now: datetime) -> list[WeatherHour]:
            t = today + timedelta(days=1)
            return [WeatherHour(t, 9, 1, 10, 0), WeatherHour(t, 15, 6, 30, 0)]

    e = Engine(
        db=NoDB(), llm=FakeLLM(UNKNOWN), clock=Clock(), catalog=Catalog({}, {}), vocab=Vocab({}, {}),
        weather_source=Hours(), mid_source=mid,
    )  # fmt: skip
    weekend = _run(e.ask("이번 주말 날씨 알려줘"))
    assert weekend.status == "answered" and len(weekend.evidence_rows) >= 1
    late = _run(e.ask("오늘 비 와?"))  # 가짜 예보에 오늘 시간대가 없다
    assert late.status == "info" and "남은 시간대" in late.answer
