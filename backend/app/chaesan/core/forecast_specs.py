"""예측할 수 있는 월별 자료의 명세: 어떤 표에서 어떤 시계열을 읽어 무엇을 예측하는가.

SQL은 질문 글자가 아니라 이 파일의 고정 값(허용된 장소·구분 이름)으로만 만든다(질문이 SQL로 새지 않게).
카드 번호와 표 모양은 파일을 열어 확인한 것이다(월별주차현황 15131671: year, month, lot, cars /
테니스장 이용 정보 15133891: member_type, start_date, users). 자료가 바뀌면 tests/test_chaesan_forecast.py가 먼저 깨진다.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Final

type Series = tuple[int, int, float]  # (연, 월, 값)


@dataclass(frozen=True, slots=True)
class ForecastSpec:
    noun: str  # 답에서 부르는 이름('주차 대수')
    unit: str  # 단위('대', '명')
    history_text: str  # 어떤 기록으로 계산했는지('2023년부터 2025년까지의 월별 주차 기록')
    group_column: str | None  # 결과 표에서 구분을 나타내는 열 이름(없으면 None)
    queries: Callable[[str], list[tuple[str, str]]]  # 질문 -> [(구분 이름, 고정 SQL)]
    parse: Callable[[Mapping[str, Any]], Series]
    fill_zero: bool = False  # 건수 자료: 기록이 없는 달은 0건으로 채운다(빠진 달이 있으면 예측하지 않기 때문)


# 질문 글자가 SQL에 들어가지 않도록 완성된 문장을 고정 값으로 둔다(질문에서는 어느 것을 쓸지만 고른다).
_PARKING_SQL: Final = {
    "미사경정공원": "SELECT year, month, cars FROM t_15131671 WHERE lot = '미사경정공원' ORDER BY year, month",
    "올림픽공원": "SELECT year, month, cars FROM t_15131671 WHERE lot = '올림픽공원' ORDER BY year, month",
}
_TENNIS_SQL: Final = {
    "월회원": "SELECT start_date, users FROM t_15133891 WHERE member_type = '월회원' ORDER BY start_date",
    "일일입장": "SELECT start_date, users FROM t_15133891 WHERE member_type = '일일입장' ORDER BY start_date",
}


def _parking_queries(q: str) -> list[tuple[str, str]]:
    lot = "미사경정공원" if "미사" in q else "올림픽공원"  # 이름이 없으면 올림픽공원(자료의 대표 장소)
    return [(lot, _PARKING_SQL[lot])]


def _tennis_queries(q: str) -> list[tuple[str, str]]:
    kinds = ["일일입장"] if "일일" in q else ["월회원"] if "월회원" in q.replace(" ", "") else ["월회원", "일일입장"]
    return [(k, _TENNIS_SQL[k]) for k in kinds]


def _parse_parking(row: Mapping[str, Any]) -> Series:
    return int(row["year"]), int(row["month"]), float(row["cars"])


def _parse_tennis(row: Mapping[str, Any]) -> Series:
    date_text = str(row["start_date"])  # ISO 날짜(2025-12-01)
    return int(date_text[:4]), int(date_text[5:7]), float(row["users"])


# 건수 자료: 마지막 달은 일부 날짜만 있을 수 있어 빼고(마지막 기록이 있는 달 이전까지) 달마다 건수를 센다
_PRESS_SQL: Final = (
    "SELECT substr(release_date, 1, 7) AS ym, COUNT(*) AS n FROM t_15137824 "
    "WHERE substr(release_date, 1, 7) < (SELECT substr(MAX(release_date), 1, 7) FROM t_15137824) GROUP BY ym ORDER BY ym"
)
_MEDIA_SQL: Final = (
    "SELECT substr(report_date, 1, 7) AS ym, COUNT(*) AS n FROM t_15137825 "
    "WHERE substr(report_date, 1, 7) < (SELECT substr(MAX(report_date), 1, 7) FROM t_15137825) GROUP BY ym ORDER BY ym"
)


def _parse_count(row: Mapping[str, Any]) -> Series:
    ym = str(row["ym"])  # 2026-02
    return int(ym[:4]), int(ym[5:7]), float(row["n"])


FORECAST_SPECS: Final[dict[str, ForecastSpec]] = {
    "15131671": ForecastSpec(
        "주차 대수", "대", "2023년부터 2025년까지의 월별 주차 기록", "lot", _parking_queries, _parse_parking
    ),
    "15133891": ForecastSpec(
        "이용자 수", "명", "2021년부터 2025년까지의 월별 이용 기록", "member_type", _tennis_queries, _parse_tennis
    ),
    "15137824": ForecastSpec(
        "배포 건수",
        "건",
        "2014년부터 2026년 2월까지의 월별 보도자료 배포 기록",
        None,
        lambda q: [("보도자료", _PRESS_SQL)],
        _parse_count,
        True,
    ),
    "15137825": ForecastSpec(
        "보도 건수",
        "건",
        "2014년부터 2025년 9월까지의 월별 언론 보도 기록",
        None,
        lambda q: [("언론", _MEDIA_SQL)],
        _parse_count,
        True,
    ),
}
