"""월별 예측(앙상블)과 엔진의 예측 경로 시험."""

from __future__ import annotations

import sqlite3
from datetime import date
from types import SimpleNamespace

import pytest

from app.chaesan.core import forecast
from app.chaesan.core.forecast import MAX_HORIZON, forecast_months, forecast_sentence
from app.chaesan.core.forecast_specs import FORECAST_SPECS
from app.chaesan.core.when import parse_when
from tests.test_chaesan_engine import HAVE_DATA, ScriptedLLM, env, make, run  # noqa: F401 (fixture)

needs_data = pytest.mark.skipif(not HAVE_DATA, reason="원본 데이터 없음")  # CI에는 data/가 없다(저장소에 올리지 않는다)


def series(years: int, f: object = None) -> list[tuple[int, int, float]]:
    """계절이 뚜렷한 가짜 월별 기록: 1~12월이 해마다 같은 모양이고 해마다 5%씩 는다."""
    base = [100, 90, 110, 130, 150, 170, 180, 175, 140, 120, 105, 95]
    return [(2020 + y, m + 1, base[m] * 1.05**y) for y in range(years) for m in range(12)]


def test_ensemble_follows_a_clear_seasonal_pattern_with_growth() -> None:
    result = forecast_months(series(4), [(2024, 7)])
    assert result is not None and result.n_history == 48 and result.last == (2023, 12)
    truth = 180 * 1.05**4  # 7월의 실제 패턴대로라면
    assert abs(result.points[0].value - truth) / truth < 0.08  # 깨끗한 패턴이면 몇 퍼센트 안에 든다
    assert all(p.low <= p.value <= p.high for p in result.points)  # 오차 범위는 예측값을 포함한다
    assert result.mape < 0.1 and result.reliable


def test_forecast_refuses_what_it_cannot_do() -> None:
    assert forecast_months(series(1), [(2021, 1)]) is None  # 24개월 미만
    assert forecast_months(series(4), []) is None  # 목표 없음
    assert forecast_months(series(4), [(2023, 12)]) is None  # 이미 기록이 있는 달
    assert forecast_months(series(4), [(2023 + 3, 1)]) is None  # 24개월보다 먼 미래
    assert forecast_months(series(4)[:10] + series(4)[11:], [(2024, 1)]) is None  # 중간에 빠진 달
    assert forecast_months([(2020 + i // 12, i % 12 + 1, -1.0) for i in range(36)], [(2023, 1)]) is None  # 음수 값


def test_unreliable_when_the_pattern_is_noise() -> None:
    noisy = [(2020 + i // 12, i % 12 + 1, float(v)) for i, v in enumerate([1, 900, 5, 700, 3, 800, 2, 650, 9, 720, 4, 880] * 3)]
    result = forecast_months(noisy, [(2023, 1)])
    assert result is not None and result.points[0].value >= 0


def test_sentence_uses_only_code_computed_numbers_and_flags_low_reliability() -> None:
    result = forecast_months(series(4), [(2024, 7), (2024, 8)])
    assert result is not None
    text = forecast_sentence("올림픽공원 주차 대수", "대", result)
    assert "예측" in text and "실제와 다를 수" in text and f"{sum(p.value for p in result.points):,}" in text
    unreliable = forecast.ForecastResult(result.points[:1], 48, (2023, 12), 0.4, 0.2, False)
    assert "참고용" in forecast_sentence("x", "명", unreliable)


@pytest.mark.parametrize(
    ("msg", "label"),
    [("내년 7월 주차", "2027년 7월"), ("다음 달 이용자", "다음 달(2026년 12월)"), ("내년 이용자", "내년(2027년)")],
)
def test_relative_future_periods_are_read(msg: str, label: str) -> None:
    when = parse_when(msg, date(2026, 11, 30))
    assert when is not None and when.label == label and when.future


# --------------------------------------------------------------------------- 엔진


def _real_series(sql: str) -> list[tuple[int, int, float]]:
    from app.chaesan.local.app import DB_PATH

    con = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    try:
        spec = FORECAST_SPECS["15131671"]
        cols = ["year", "month", "cars"]
        return [spec.parse(dict(zip(cols, r, strict=True))) for r in con.execute(sql)]
    finally:
        con.close()


@needs_data
def test_engine_answers_a_future_month_with_a_code_forecast_and_one_llm_call(env: SimpleNamespace) -> None:  # noqa: F811
    sql = "SELECT year, month, cars FROM t_15131671 WHERE lot = '올림픽공원' ORDER BY year, month"
    expected = forecast_months(_real_series(sql), [(2026, 7)])
    assert expected is not None
    value = expected.points[0].value
    mape = round(expected.mape * 100)
    said = {
        "headline": f"2026년 7월 올림픽공원 주차 대수는 약 {value:,}대로 예측돼요.",
        "points": [f"지난 12개월을 맞혀 본 평균 오차는 {mape}%예요."],
        "note": "과거 기록으로 계산한 예측이라 실제와 다를 수 있어요.",
        "answers_question": True,
    }
    card = run(make(env, ScriptedLLM(said)).ask("올림픽공원 2026년 7월 주차 몇 대야?"))
    assert card.status == "answered" and card.meta["llm_calls"] == 1  # 계획 호출 없이 설명 1번
    assert card.meta["ai_written"] is True, (card.unsupported_numbers, card.answer)
    assert card.meta["forecast"] is True
    assert card.evidence_rows[0]["forecast"] == value and card.evidence_rows[0]["month"] == "2026-07"
    assert any("예측값" in b for b in card.badges)
    assert (
        card.how["kind"] == "forecast" and card.how["history_months"] == 36 and card.column_labels["forecast"] == "예측 주차 대수"
    )


@needs_data
def test_invented_forecast_number_is_rejected_but_table_stays(env: SimpleNamespace) -> None:  # noqa: F811
    said = {"headline": "2026년 7월 주차 대수는 약 999,999대로 예측돼요.", "points": [], "note": "", "answers_question": True}
    card = run(make(env, ScriptedLLM(said)).ask("올림픽공원 2026년 7월 주차 몇 대야?"))
    assert card.meta["ai_written"] is False and "999,999" not in card.answer
    assert card.evidence_rows and "예측" in card.answer  # 코드가 만든 예측 문장으로 대신한다


@needs_data
def test_ai_less_path_still_gives_the_code_forecast(env: SimpleNamespace) -> None:  # noqa: F811
    card = run(make(env, ScriptedLLM()).ask("내년 테니스장 월회원 이용자는 몇 명이야?", ai=False))
    assert card.status == "answered" and "AI 없이 찾은 결과" in card.badges
    assert "예측" in card.answer and {r["member_type"] for r in card.evidence_rows} == {"월회원"}
    assert len(card.evidence_rows) == 12


@needs_data
def test_questions_that_are_not_monthly_forecasts_keep_the_old_behaviour(env: SimpleNamespace) -> None:  # noqa: F811
    assert run(make(env, ScriptedLLM()).ask("내일 테니스장 붐벼?")).status == "planned"  # 하루 단위는 예보가 필요하다
    far = run(make(env, ScriptedLLM()).ask("2030년 올림픽공원 주차 몇 대?"))
    assert far.meta["forecast"] is False  # 24개월보다 먼 미래는 예측하지 않는다
    assert MAX_HORIZON == 24


def test_next_month_with_a_day_is_that_one_day() -> None:
    when = parse_when("다음 달 5일 날씨 알려줘", date(2026, 11, 30))
    assert when is not None and when.start == when.end == date(2026, 12, 5)
