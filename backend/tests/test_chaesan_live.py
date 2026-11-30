"""실시간 주차현황: 질문 판정, 어댑터, 엔진 경로, 저장하지 않는 답 시험."""

from __future__ import annotations

import asyncio
from datetime import datetime
from typing import Any

import httpx
import pytest

from app.chaesan.core import live
from app.chaesan.core.catalog import Catalog
from app.chaesan.core.correct import Vocab
from app.chaesan.core.engine import LIVE_BADGE, Engine
from app.chaesan.core.ports import LiveReading
from app.chaesan.local.answer_cache import is_cacheable
from app.chaesan.local.live_parking import MAX_PARKED, HttpLiveParking, make_live_source
from tests.test_chaesan_api import UNKNOWN, Clock, FakeLLM, NoDB


@pytest.mark.parametrize(
    "q",
    [
        "지금 올림픽공원 주차장에 차 몇 대 있어?",
        "현재 주차 대수 알려줘",
        "실시간 주차 현황이 어때요",
        "지금 주차장 붐벼?",
        "방금 기준으로 주차 얼마나 찼어?",
    ],
)
def test_live_questions_are_recognised(q: str) -> None:
    assert live.is_live_parking_question(q)


@pytest.mark.parametrize(
    "q",
    [
        "2024년 7월 주차 몇 대야?",
        "주차 요금은 얼마예요?",
        "지금까지 주차 기록은 몇 대야?",
        "내일 주차장 붐벼?",
        "주차 예상 소요 시간은 어느 정도인가요?",
        "올림픽공원 주차장 혼잡도 기록 중에 만차인 경우는 몇 번이야?",
        "작년 이맘때 주차 대수는?",
        "현재 한체산 직원은 몇 명이야?",
        "다음 달 주차 대수는 몇 대야?",
    ],
)
def test_past_future_and_other_questions_are_not_sent_to_the_live_path(q: str) -> None:
    assert not live.is_live_parking_question(q)  # 기존 질문의 답이 바뀌면 안 된다


class FakeLive:
    def __init__(self, value: int | None) -> None:
        self.value, self.calls = value, 0

    async def parked_now(self) -> LiveReading | None:
        self.calls += 1
        return None if self.value is None else LiveReading(self.value)


def make(source: Any) -> Engine:
    return Engine(
        db=NoDB(),
        llm=FakeLLM(UNKNOWN),
        clock=Clock(),
        catalog=Catalog({}, {}),
        vocab=Vocab({}, {}),
        live_source=source,
    )


def ask(engine: Engine, q: str, **kw: Any) -> Any:
    return asyncio.run(engine.ask(q, **kw))


def test_engine_answers_with_the_code_value_and_no_ai_call() -> None:
    llm = FakeLLM(UNKNOWN)
    engine = Engine(db=NoDB(), llm=llm, clock=Clock(), catalog=Catalog({}, {}), vocab=Vocab({}, {}), live_source=FakeLive(2030))
    card = ask(engine, "지금 올림픽공원 주차장에 차 몇 대 있어?")
    assert card.status == "answered" and "2,030대" in card.answer and "판단하지 않았어요" in card.answer
    assert card.evidence_rows == [{"checked_at": card.evidence_rows[0]["checked_at"], "parked": 2030}]
    assert card.sources[0]["id"] == "15168686" and LIVE_BADGE in card.badges
    assert card.meta["live"] is True and card.meta["llm_calls"] == 0 and llm.calls == 0
    assert card.how["kind"] == "live" and card.how["ai_wrote"] is False
    assert not is_cacheable(card)  # 실시간 값은 저장하지 않는다


def test_live_works_even_when_the_ai_is_off_and_fails_politely() -> None:
    assert ask(make(FakeLive(10)), "현재 주차 대수 알려줘", ai=False).status == "answered"
    down = ask(make(FakeLive(None)), "지금 주차장 붐벼?")
    assert down.status == "info" and down.answer == live.MSG_LIVE_DOWN


def test_without_a_source_the_old_flow_is_unchanged() -> None:
    card = ask(make(None), "지금 올림픽공원 주차장에 차 몇 대 있어?")
    assert card.meta["live"] is False and "2,030" not in card.answer


# --------------------------------------------------------------------------- 어댑터


def _adapter(handler: Any, **kw: Any) -> HttpLiveParking:
    return HttpLiveParking("TESTKEY", transport=httpx.MockTransport(handler), **kw)


def _run(a: HttpLiveParking) -> LiveReading | None:
    return asyncio.run(a.parked_now())


def test_adapter_reads_the_known_response_shape_and_sends_the_key_only_as_a_parameter() -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        return httpx.Response(200, json=[{"parking_sum": 2030}])

    a = _adapter(handler)
    assert _run(a) == LiveReading(2030)
    assert seen["url"].startswith("https://www.ksponco.or.kr/online/main/parkingorsApi.do?apiKey=")
    assert "TESTKEY" not in repr(a)


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(401, json={"error": "잘못된 API 키"}),
        httpx.Response(500, text="x"),
        httpx.Response(200, text="not json"),
        httpx.Response(200, json=[]),
        httpx.Response(200, json=[{"other": 1}]),
        httpx.Response(200, json=[{"parking_sum": "많음"}]),
        httpx.Response(200, json=[{"parking_sum": -1}]),
        httpx.Response(200, json=[{"parking_sum": MAX_PARKED + 1}]),
        httpx.Response(200, json=[{"parking_sum": True}]),
    ],
)
def test_adapter_returns_none_for_anything_unexpected(response: httpx.Response) -> None:
    assert _run(_adapter(lambda r: response)) is None  # 이상한 값은 믿지 않는다


def test_adapter_reuses_a_fresh_value_and_refetches_after_the_ttl() -> None:
    now = [0.0]
    calls = [0]

    def handler(request: httpx.Request) -> httpx.Response:
        calls[0] += 1
        return httpx.Response(200, json=[{"parking_sum": 100 + calls[0]}])

    a = _adapter(handler, clock=lambda: now[0], ttl=20)
    assert _run(a) == LiveReading(101) and _run(a) == LiveReading(101) and calls[0] == 1
    now[0] = 21.0
    assert _run(a) == LiveReading(102)


def test_make_live_source_needs_the_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("KSPO_PARKING_API_KEY", raising=False)
    assert make_live_source() is None
    monkeypatch.setenv("KSPO_PARKING_API_KEY", "abc")
    assert isinstance(make_live_source(), HttpLiveParking)
    with pytest.raises(ValueError, match="KSPO_PARKING_API_KEY"):
        HttpLiveParking("  ")


def test_clock_helper_is_a_datetime() -> None:
    assert isinstance(asyncio.run(Clock().now()), datetime)


@pytest.mark.parametrize("q", ["오늘 주차해도 돼?", "오늘 주차 가능해?", "지금 주차장 자리 있어?", "오늘 주차장 여유 있어요?"])
def test_availability_questions_today_go_to_the_live_path(q: str) -> None:
    assert live.is_live_parking_question(q)


@pytest.mark.parametrize(
    "q", ["오늘 주차 요금 얼마예요?", "오늘 주차장 운영 시간은?", "작년 오늘 주차해도 됐어?", "내일 주차 가능해?"]
)
def test_other_today_parking_questions_are_left_alone(q: str) -> None:
    assert not live.is_live_parking_question(q)


@pytest.mark.parametrize("q", ["주차 가능해?", "올림픽공원 주차장 자리 있어요?", "주차해도 돼?"])
def test_availability_without_a_time_word_means_now(q: str) -> None:
    assert live.is_live_parking_question(q)


@pytest.mark.parametrize("q", ["주차는 언제 가능해?", "주차 가능 시간은?", "주차 요금 면제 가능해?", "작년 주차 가능했어?"])
def test_availability_words_with_other_meanings_are_left_alone(q: str) -> None:
    assert not live.is_live_parking_question(q)
