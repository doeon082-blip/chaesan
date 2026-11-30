"""SQL 뜻 규칙: 시간별 상태 값의 합계를 막고, 평균과 최대는 허용한다."""

from __future__ import annotations

import pytest

from app.chaesan.core.sql_rules import forbidden_aggregate


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT SUM(visitors) FROM t_15164822 WHERE obs_date LIKE '2025-%'",
        "select sum( parked ) from t_15164822",
        "SELECT obs_hour, SUM(CASE WHEN rain_mm > 0 THEN visitors ELSE 0 END) FROM t_15164822 GROUP BY 1",
        "SELECT TOTAL(show_visitors) FROM t_15164822",
    ],
)
def test_sum_of_state_columns_is_rejected_with_a_reason(sql: str) -> None:
    assert "합계(SUM)를 구하지 않는다" in (forbidden_aggregate(sql) or "")


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT obs_hour, AVG(visitors), MAX(parked) FROM t_15164822 GROUP BY 1",
        "SELECT SUM(cars) FROM t_15131671 WHERE lot='올림픽공원'",  # 다른 표의 합계는 그대로
        "SELECT SUM(rain_mm) FROM t_15164822",  # 이 규칙은 상태 값 열만 본다
        "SELECT COUNT(*) FROM t_15164822 WHERE visitors > 1000",
    ],
)
def test_other_aggregates_are_allowed(sql: str) -> None:
    assert forbidden_aggregate(sql) is None


def test_unbounded_sum_over_monthly_tables_is_rejected_unless_the_question_asks_for_totals() -> None:
    sql = "SELECT lot, SUM(cars) FROM t_15131671 GROUP BY lot"
    assert forbidden_aggregate(sql, "주차 가능해?") is None  # GROUP BY가 있으면 이 규칙의 대상이 아니다
    bare = "SELECT SUM(cars) FROM t_15131671"
    assert forbidden_aggregate(bare, "주차 가능해?") is not None
    assert forbidden_aggregate(bare, "주차 대수 총합은?") is None
    assert forbidden_aggregate("SELECT SUM(cars) FROM t_15131671 WHERE year = 2024", "2024년 주차는?") is None
    assert forbidden_aggregate(bare) is None  # 질문을 모를 때는 기존 동작
