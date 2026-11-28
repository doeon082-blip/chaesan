"""답 캐시: 같은 질문 판정, 만료·상한, 저장하면 안 되는 답, 서버에서의 동작(AI·한도를 쓰지 않음)."""

from __future__ import annotations

from datetime import date
from typing import Any

from fastapi.testclient import TestClient

from app.chaesan.core.engine import AnswerCard
from app.chaesan.local.answer_cache import AnswerCache, is_cacheable, make_key
from app.chaesan.local.app import ASK_PATH, create_app
from app.chaesan.local.limits import DailyBudget

D1, D2 = date(2026, 11, 29), date(2026, 11, 30)


def card(status: str = "answered", **meta: Any) -> AnswerCard:
    return AnswerCard(status, "답", meta={"llm_calls": 2, "input_tokens": 3000, "output_tokens": 100, **meta})  # type: ignore[arg-type]


# --------------------------------------------------------------------------- 같은 질문 판정


def test_key_ignores_spacing_punctuation_and_case_but_not_digits_or_words_or_day() -> None:
    base = make_key("올림픽공원 주차 요금 알려줘?", D1)
    assert make_key("올림픽공원주차요금알려줘", D1) == base  # 띄어쓰기·기호는 무시
    assert make_key("올림픽공원 2023년 주차", D1) != make_key("올림픽공원 2024년 주차", D1)  # 숫자는 다른 질문
    assert make_key("주차가 가장 많은 달", D1) != make_key("주차가 가장 적은 달", D1)  # 낱말이 다르면 다른 질문
    assert make_key("올림픽공원 주차 요금 알려줘", D1) != make_key("올림픽공원 주차 요금 알려줘", D2)  # 날짜가 바뀌면 다른 키
    assert "올림픽공원" not in base and len(base) == 64  # 질문 글자는 키에 남지 않는다(해시)


# --------------------------------------------------------------------------- 저장 규칙


def test_only_normal_answers_are_cacheable() -> None:
    assert is_cacheable(card())
    for bad in (
        card("unknown"), card("error"), card("clarify"), card("planned"), card("blocked"), card("info"),
        card(no_ai=True), card(hangul_number=True), card(cache="hit"),
    ):  # fmt: skip
        assert not is_cacheable(bad)
    degraded = card()
    degraded.unsupported_numbers = ["999"]
    assert not is_cacheable(degraded)  # 숫자 대조에 걸린 답은 두지 않는다


def test_hit_marks_cache_and_zeroes_ai_usage_without_touching_the_stored_card() -> None:
    cache = AnswerCache()
    assert cache.put("k", card()) and cache.get("nope") is None
    hit = cache.get("k")
    assert hit is not None and hit.meta["cache"] == "hit"
    assert (hit.meta["llm_calls"], hit.meta["input_tokens"], hit.meta["output_tokens"]) == (0, 0, 0)
    again = cache.get("k")
    assert again is not None and again.answer == "답"
    assert not cache.put("bad", card("unknown")) and len(cache) == 1


def test_entries_expire_and_the_oldest_is_dropped_first() -> None:
    now = [0.0]
    cache = AnswerCache(ttl=100, max_entries=2, clock=lambda: now[0])
    cache.put("a", card())
    now[0] = 50
    cache.put("b", card())
    cache.get("a")  # a를 최근에 썼다 → b가 가장 오래된 것
    cache.put("c", card())
    assert cache.get("b") is None and cache.get("a") is not None and cache.get("c") is not None
    now[0] = 200
    assert cache.get("a") is None and cache.get("c") is None  # 1시간(여기선 100초)이 지나면 사라진다


# --------------------------------------------------------------------------- 서버


class StubEngine:
    llm_label = "stub"

    def __init__(self, status: str = "answered") -> None:
        self.calls, self.no_ai_calls, self.status = 0, 0, status

    def cache_text(self, question: str) -> str | None:
        return None if "차단" in question else question

    async def ask(self, question: str, *, ai: bool = True) -> AnswerCard:
        self.calls += 1
        self.no_ai_calls += 0 if ai else 1
        return card(self.status, input_tokens=3000, output_tokens=100) if ai else card("info", no_ai=True)


def client(engine: StubEngine, budget: DailyBudget | None = None) -> TestClient:
    return TestClient(create_app(engine, rate_limit=False, budget=budget))  # type: ignore[arg-type]


def ask(c: TestClient, q: str) -> Any:
    return c.post(ASK_PATH, json={"question": q})


def test_second_identical_question_does_not_call_the_engine() -> None:
    eng = StubEngine()
    with client(eng) as c:
        assert ask(c, "올림픽공원 주차 요금 알려줘").json()["status"] == "answered"
        again = ask(c, "올림픽공원  주차 요금 알려줘?")  # 띄어쓰기·물음표만 다름
    assert again.json()["status"] == "answered" and eng.calls == 1
    assert again.json()["meta"]["cache"] == "hit"


def test_unknown_and_blocked_style_answers_are_not_cached() -> None:
    eng = StubEngine("unknown")
    with client(eng) as c:
        ask(c, "모르는 질문")
        ask(c, "모르는 질문")
        ask(c, "차단될 질문")
        ask(c, "차단될 질문")
    assert eng.calls == 4  # '모른다'는 일시적 변동일 수 있어 두지 않는다


def test_cache_hit_costs_no_budget_and_still_answers_after_the_daily_limit() -> None:
    eng = StubEngine()
    budget = DailyBudget(total=40, per_ip=40)  # 정상 답 한 번(약 29 Neurons)이면 한도 근처
    with client(eng, budget) as c:
        assert ask(c, "캐시될 질문").json()["status"] == "answered"
        for _ in range(3):
            assert ask(c, "캐시될 질문").json()["status"] == "answered"  # 적중은 한도를 쓰지 않는다
        assert ask(c, "처음 보는 질문").json()["status"] == "answered"  # 아직 한도 안
        assert ask(c, "또 다른 질문").json()["status"] == "info"  # 한도를 넘으면 AI 없는 경로
        assert ask(c, "캐시될 질문").json()["status"] == "answered"  # 한도를 넘어도 캐시의 답은 나간다
    assert eng.no_ai_calls == 1
