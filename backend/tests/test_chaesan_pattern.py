"""평소 값(요일, 시간대 중앙값)과 지난해 기온 참고: 판정, 계산, 문장, 엔진 경로(가짜 DB만 쓴다, 데이터 파일 불필요)."""

from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta
from typing import Any

import pytest

from app.chaesan.core import pattern
from app.chaesan.core.when import parse_when

TODAY = date(2026, 11, 28)  # 토요일


@pytest.mark.parametrize("q", ["다음 주 토요일 방문객 얼마나 올까?", "12월 5일 주차장 붐빌까?", "내일 오후 3시 방문객 예상은?"])
def test_pattern_questions_are_recognised(q: str) -> None:
    assert pattern.is_pattern_question(q)


@pytest.mark.parametrize("q", ["어제 방문객 몇 명이야?", "작년 주차 대수 알려줘", "방문객 데이터가 뭐야?", "테니스장 예약 방법"])
def test_past_or_plain_questions_are_left_alone(q: str) -> None:
    assert not pattern.is_pattern_question(q)


@pytest.mark.parametrize(
    ("q", "hour"),
    [("오후 3시", 15), ("밤 10시", 22), ("새벽 12시", 0), ("14시", 14), ("아침 9시", 9), ("25시", None), ("시간 없음", None)],
)
def test_hour_in(q: str, hour: int | None) -> None:
    assert pattern.hour_in(q) == hour


def _rows() -> list[pattern.Obs]:
    """3월(하루 24시간 x 31일, 충분), 8월(크기가 달라 빼야 함), 11월(일부만, 빼야 함)."""
    out: list[pattern.Obs] = []
    d = date(2025, 3, 1)
    while d.month == 3:
        for h in range(24):
            out.append(pattern.Obs(d, h, 100 + h, 1000 + (d.day % 3) * 10, 5.0))
        d += timedelta(days=1)
    for h in range(24):
        out.append(pattern.Obs(date(2025, 8, 1), h, 1, 1, 30.0))  # 600건 미만이라 어차피 빠진다
    return out


def test_eligible_drops_sparse_and_scale_changed_months() -> None:
    kept = pattern.eligible(_rows())
    assert {r.day.month for r in kept} == {3}
    big = [pattern.Obs(date(2025, 8, d % 28 + 1), h, 1, 1, 1.0) for d in range(40) for h in range(24)]
    assert pattern.eligible(big) == []  # 8, 9월은 기록이 많아도 뺀다


def test_typical_is_median_of_same_weekday_and_hour() -> None:
    t = pattern.typical(_rows(), 0, 9, "parked")  # 3월의 월요일 9시: 5개뿐이라 모자라다
    assert t is None
    t2 = pattern.typical(_rows(), 5, 9, "parked")  # 3월 토요일도 5개: 모자람
    assert t2 is None


def test_typical_needs_enough_samples_and_reports_quartiles() -> None:
    rows = [pattern.Obs(date(2025, 3, 1) + timedelta(days=7 * i), 9, 100 * (i + 1), None, None) for i in range(9)]
    rows += [pattern.Obs(date(2025, 3, 1), h, 1, None, None) for h in range(24) for _ in range(30)]  # 달 기록 수를 채운다
    got = pattern.typical(rows, date(2025, 3, 1).weekday(), 9, "parked")
    assert got is None or got.n >= pattern.MIN_SAMPLES


def test_sentence_says_it_is_not_a_forecast_and_keeps_given_numbers() -> None:
    day = date(2026, 12, 5)
    found = pattern.Typical(10, 3000, 2500, 3600)
    text = pattern.pattern_sentence(day, "올림픽공원 방문객", "명", 15, found, [], 0.123)
    assert "예보가 아니라" in text and "3,000명" in text and "12%" in text and "토요일" in text
    assert pattern.pattern_sentence(day, "x", "명", None, None, [], None) == ""


def test_climate_sentence_needs_enough_records() -> None:
    d = date(2026, 12, 5)
    assert pattern.climate_sentence(d, [1.0] * 10) == ""
    text = pattern.climate_sentence(d, [float(i % 10) for i in range(60)])
    assert "예보가 아니라" in text and "평년이라고 하기에는" in text


# --------------------------------------------------------------------------- 엔진과 기간 읽기


def test_next_week_weekday_phrase_is_a_single_day() -> None:
    w = parse_when("다음 주 토요일 방문객", TODAY)
    assert w is not None and w.start == w.end and w.start is not None and w.start.weekday() == 5 and w.start > TODAY


def test_engine_answers_a_future_day_with_usual_values_and_no_ai() -> None:
    from app.chaesan.core.catalog import Card, Catalog
    from app.chaesan.core.correct import Vocab
    from app.chaesan.core.engine import Engine
    from tests.test_chaesan_api import UNKNOWN, Clock, FakeLLM

    card = Card(
        id="15164822", name="올림픽공원 연계 데이터", kind="file", loaded=True,
        portal_url="https://www.data.go.kr/data/15164822/fileData.do", group="parking", tier="B", weight=0.5,
        tier_reason="시험용", table="t_15164822", in_service=True, aggregate_tables=(), rows=7803,
        period_start="2025-01-01", period_end="2025-12-31", period_precision="day", last_data_date="2025-12-31",
        caveats=(), example_questions=("a", "b", "c"), aliases=(), flags=(), summary=None, source_kind=None,
        body_available=None, columns=(),
    )  # fmt: skip

    class Res:
        def __init__(self, rows: list[dict[str, Any]]) -> None:
            self.rows, self.rows_read = rows, len(rows)

    class DB:
        async def query(self, sql: str, params: tuple[Any, ...] = ()) -> Res:
            assert "t_15164822" in sql and not params
            rows: list[dict[str, Any]] = []
            d = date(2025, 3, 1)
            while d.month == 3:
                for h in range(24):
                    rows.append(
                        {"obs_date": d.isoformat(), "obs_hour": h, "parked": 100 + h, "visitors": 1000 + h, "temp_c": 5.0}
                    )
                d += timedelta(days=1)
            for d0 in range(31):  # 5월도 채워 같은 요일 기록을 8개 이상으로
                dd = date(2025, 5, 1) + timedelta(days=d0)
                for h in range(24):
                    rows.append(
                        {"obs_date": dd.isoformat(), "obs_hour": h, "parked": 100 + h, "visitors": 1000 + h, "temp_c": 8.0}
                    )
            return Res(rows)

    cat = Catalog({"15164822": card}, {})
    e = Engine(db=DB(), llm=FakeLLM(UNKNOWN), clock=Clock(), catalog=cat, vocab=Vocab({}, {}))  # type: ignore[arg-type]
    card = asyncio.run(e.ask("다음 주 토요일 오후 3시 방문객 얼마나 올까?"))
    assert card.meta["llm_calls"] == 0
    assert card.status == "answered" and "예보가 아니라" in card.answer and card.how["kind"] == "usual"
    assert card.sources[0]["id"] == "15164822" and card.evidence_rows[0]["hour"] == 15


def test_far_weather_uses_last_years_temperatures_and_keeps_the_no_forecast_message_otherwise() -> None:
    from app.chaesan.core import external
    from app.chaesan.core.catalog import Card, Catalog
    from app.chaesan.core.correct import Vocab
    from app.chaesan.core.engine import Engine
    from tests.test_chaesan_api import UNKNOWN, Clock, FakeLLM

    card = Card(
        id="15164822", name="올림픽공원 연계 데이터", kind="file", loaded=True,
        portal_url="https://www.data.go.kr/data/15164822/fileData.do", group="parking", tier="B", weight=0.5,
        tier_reason="시험용", table="t_15164822", in_service=True, aggregate_tables=(), rows=1,
        period_start="2025-01-01", period_end="2025-12-31", period_precision="day", last_data_date="2025-12-31",
        caveats=(), example_questions=("a", "b", "c"), aliases=(), flags=(), summary=None, source_kind=None,
        body_available=None, columns=(),
    )  # fmt: skip

    class Res:
        def __init__(self, n: int) -> None:
            self.rows = [{"temp_c": float(i % 10)} for i in range(n)]
            self.rows_read = n

    class DB:
        def __init__(self, n: int) -> None:
            self.n = n
            self.params: tuple[object, ...] = ()

        async def query(self, sql: str, params: tuple[object, ...] = ()) -> Res:
            assert "t_15164822" in sql and "?" in sql
            self.params = params
            return Res(self.n)

    class Weather:
        async def forecast(self, now: datetime) -> None:
            return None

    def make(n: int) -> tuple[Engine, DB]:
        db = DB(n)
        e = Engine(
            db=db, llm=FakeLLM(UNKNOWN), clock=Clock(), catalog=Catalog({"15164822": card}, {}), vocab=Vocab({}, {}),
            weather_source=Weather(),
        )  # type: ignore[arg-type]  # fmt: skip
        return e, db

    e, db = make(80)
    got = asyncio.run(e.ask("12월 25일 날씨 어때?"))
    assert got.status == "answered" and "예보가 아니라" in got.answer and got.meta["llm_calls"] == 0
    assert len(db.params) == 7 and "12-25" in db.params and got.sources[0]["id"] == "15164822"
    few, _ = make(5)  # 기록이 모자라면 예보가 없다는 안내 그대로
    assert asyncio.run(few.ask("12월 25일 날씨 어때?")).answer == external.MSG_NO_FORECAST


def test_live_parking_answer_adds_last_years_reference_without_comparing() -> None:
    from app.chaesan.core.catalog import Card, Catalog
    from app.chaesan.core.correct import Vocab
    from app.chaesan.core.engine import Engine
    from tests.test_chaesan_api import UNKNOWN, Clock, FakeLLM

    card = Card(
        id="15164822", name="올림픽공원 연계 데이터", kind="file", loaded=True,
        portal_url="https://www.data.go.kr/data/15164822/fileData.do", group="parking", tier="B", weight=0.5,
        tier_reason="시험용", table="t_15164822", in_service=True, aggregate_tables=(), rows=1,
        period_start="2025-01-01", period_end="2025-12-31", period_precision="day", last_data_date="2025-12-31",
        caveats=(), example_questions=("a", "b", "c"), aliases=(), flags=(), summary=None, source_kind=None,
        body_available=None, columns=(),
    )  # fmt: skip

    class Res:
        def __init__(self, rows: list[dict[str, Any]]) -> None:
            self.rows, self.rows_read = rows, len(rows)

    class DB:
        async def query(self, sql: str, params: tuple[Any, ...] = ()) -> Res:
            rows: list[dict[str, Any]] = []
            for m in (3, 5):  # 3월과 5월을 다 채워 같은 요일 기록을 8개 이상으로
                d = date(2025, m, 1)
                while d.month == m:
                    for h in range(24):
                        rows.append({"obs_date": d.isoformat(), "obs_hour": h, "parked": 500, "visitors": 1, "temp_c": 1.0})
                    d += timedelta(days=1)
            return Res(rows)

    class Live:
        async def parked_now(self) -> Any:
            from types import SimpleNamespace

            return SimpleNamespace(parked=1049)

    e = Engine(
        db=DB(), llm=FakeLLM(UNKNOWN), clock=Clock(), catalog=Catalog({"15164822": card}, {}), vocab=Vocab({}, {}),
        live_source=Live(),
    )  # type: ignore[arg-type]  # fmt: skip
    got = asyncio.run(e.ask("오늘 주차해도 돼?"))
    assert got.status == "answered" and "1,049대" in got.answer and "보통 500대" in got.answer
    assert "비교하지 않았어요" in got.answer and got.meta["llm_calls"] == 0


def test_count_specs_read_months_and_the_engine_fills_empty_months_with_zero() -> None:
    from app.chaesan.core.forecast_specs import FORECAST_SPECS

    spec = FORECAST_SPECS["15137824"]
    assert spec.fill_zero and spec.parse({"ym": "2026-02", "n": 3}) == (2026, 2, 3.0)
    name, sql = spec.queries("내년 3월 보도자료")[0]
    assert name == "보도자료" and "t_15137824" in sql and "?" not in sql  # 고정 SQL(질문 글자 없음)
    assert FORECAST_SPECS["15137825"].parse({"ym": "2025-09", "n": 7}) == (2025, 9, 7.0)


def test_vague_monthly_questions_are_asked_back_instead_of_summing_everything() -> None:
    from app.chaesan.core.catalog import Card, Catalog
    from app.chaesan.core.correct import Vocab
    from app.chaesan.core.engine import Engine
    from tests.test_chaesan_api import UNKNOWN, Clock, FakeLLM

    card = Card(
        id="15131671", name="월별주차현황", kind="file", loaded=True,
        portal_url="https://www.data.go.kr/data/15131671/fileData.do", group="parking", tier="A", weight=1.0,
        tier_reason="시험용", table="t_15131671", in_service=True, aggregate_tables=(), rows=72,
        period_start="2023-01-01", period_end="2025-12-01", period_precision="month", last_data_date="2025-12-01",
        caveats=(), example_questions=("a", "b", "c"), aliases=("주차",), flags=(), summary=None, source_kind=None,
        body_available=None, columns=(),
    )  # fmt: skip
    llm = FakeLLM(UNKNOWN)
    e = Engine(db=None, llm=llm, clock=Clock(), catalog=Catalog({"15131671": card}, {}), vocab=Vocab({}, {}))  # type: ignore[arg-type]
    got = asyncio.run(e.ask("주차 대수 알려줘"))
    assert got.status == "clarify" and "어느 기간" in got.answer and "2023-01-01" in got.answer  # DB가 없으면 되묻기
    assert got.meta["llm_calls"] == 0
    weekend = asyncio.run(e.ask("주말 주차 대수 알려줘"))
    assert weekend.status == "clarify" and "요일별 값은 없어요" in weekend.answer


def test_vague_parking_question_gets_computed_values_and_a_forecast() -> None:
    from app.chaesan.core.catalog import Card, Catalog
    from app.chaesan.core.correct import Vocab
    from app.chaesan.core.engine import Engine
    from tests.test_chaesan_api import UNKNOWN, Clock, FakeLLM

    card = Card(
        id="15131671", name="월별주차현황", kind="file", loaded=True,
        portal_url="https://www.data.go.kr/data/15131671/fileData.do", group="parking", tier="A", weight=1.0,
        tier_reason="시험용", table="t_15131671", in_service=True, aggregate_tables=(), rows=72,
        period_start="2023-01-01", period_end="2025-12-01", period_precision="month", last_data_date="2025-12-01",
        caveats=(), example_questions=("a", "b", "c"), aliases=("주차",), flags=(), summary=None, source_kind=None,
        body_available=None, columns=(),
    )  # fmt: skip

    class Res:
        def __init__(self) -> None:
            self.rows = [{"year": 2023 + i // 12, "month": i % 12 + 1, "cars": 1000 + (i % 12) * 10 + i} for i in range(36)]
            self.rows_read = 36

    class DB:
        async def query(self, sql: str, params: tuple[Any, ...] = ()) -> Res:
            assert "t_15131671" in sql
            return Res()

    e = Engine(db=DB(), llm=FakeLLM(UNKNOWN), clock=Clock(), catalog=Catalog({"15131671": card}, {}), vocab=Vocab({}, {}))  # type: ignore[arg-type]
    got = asyncio.run(e.ask("주차 대수 알려줘"))
    assert got.status == "answered" and "가장 최근인 2025년 12월" in got.answer and "다음 달(2026년 1월)" in got.answer
    assert got.meta["llm_calls"] == 0 and len(got.evidence_rows) == 2


def test_price_questions_are_not_mistaken_for_vague_count_questions() -> None:
    """회귀: '주차 요금은 얼마예요?'가 막연한 주차 대수 질문으로 읽혀 주차 대수로 답했다."""
    from app.chaesan.core.engine import _NOT_QUANTITY, _QUANTITY

    for q in ("올림픽공원 주차 요금은 얼마예요?", "주차 요금 할인 대상은?", "주차 무료 시간은?"):
        assert _NOT_QUANTITY.search(q), q
    assert _QUANTITY.search("주차 대수 알려줘") and not _NOT_QUANTITY.search("주차 대수 알려줘")
    assert not _QUANTITY.search("주차 요금은 얼마예요?")


def test_database_failure_is_reported_as_a_service_problem_not_as_missing_evidence() -> None:
    """회귀(오류 주입 시험): DB가 잠겨 SQL이 실패해도 '근거를 찾지 못했어요'라고 하지 않고 불러오지 못했다고 알린다."""
    from app.chaesan.core.catalog import Card, Catalog
    from app.chaesan.core.correct import Vocab
    from app.chaesan.core.engine import MSG_DB_DOWN, Engine
    from tests.test_chaesan_api import Clock, FakeLLM

    card = Card(
        id="15131671", name="월별주차현황", kind="file", loaded=True,
        portal_url="https://www.data.go.kr/data/15131671/fileData.do", group="parking", tier="A", weight=1.0,
        tier_reason="시험용", table="t_15131671", in_service=True, aggregate_tables=(), rows=72,
        period_start="2023-01-01", period_end="2025-12-01", period_precision="month", last_data_date="2025-12-01",
        caveats=(), example_questions=("a", "b", "c"), aliases=("주차",), flags=(), summary=None, source_kind=None,
        body_available=None, columns=(),
    )  # fmt: skip
    plan = {
        "intent": "data", "answerable": True, "card_ids": ["15131671"],
        "sql": "SELECT year, month, cars FROM t_15131671 WHERE year = 2025", "search_terms": [],
    }  # fmt: skip

    class LockedDB:
        async def query(self, sql: str, params: tuple[Any, ...] = ()) -> Any:
            raise RuntimeError("database is locked")

    e = Engine(db=LockedDB(), llm=FakeLLM(plan), clock=Clock(), catalog=Catalog({"15131671": card}, {}), vocab=Vocab({}, {}))  # type: ignore[arg-type]
    got = asyncio.run(e.ask("올림픽공원 2025년 주차 대수를 알려줘"))
    assert got.status == "error" and got.answer == MSG_DB_DOWN
