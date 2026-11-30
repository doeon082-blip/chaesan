"""SQL의 '뜻' 규칙: sql_guard는 읽기 전용과 허용 표만 검사하고, 여기서는 틀린 답으로 이어지는 집계를 막는다.

왜: 연계 데이터(15164822)의 주차대수와 방문객은 '그 시각의 값'이라, 시간 칸을 SUM으로 더하면 중복해서 세는 큰 수가 나온다
(실제로 모델이 2025년 방문객 총수를 시간별 방문객 합 28,897,703명이라고 답했다). 숫자 대조는 SQL이 계산한 값은 통과시키므로
이런 의미 오류는 SQL 단계에서 막고, 거부 이유를 재계획에 알려 평균이나 최대로 다시 쓰게 한다. 표준 라이브러리만 쓴다.
"""

from __future__ import annotations

import re
from typing import Final

# 표 -> 합계를 구하면 안 되는 열(그 시각의 상태 값)
STATE_COLUMNS: Final[dict[str, tuple[str, ...]]] = {"t_15164822": ("parked", "visitors", "show_visitors")}
_SUM: Final = re.compile(r"\b(?:sum|total)\s*\(", re.IGNORECASE)


def _argument(sql: str, open_paren: int) -> str:
    """여는 괄호 위치에서 짝이 맞는 닫는 괄호까지의 글(괄호 안에 괄호가 있어도 처리한다)."""
    depth = 0
    for i in range(open_paren, len(sql)):
        if sql[i] == "(":
            depth += 1
        elif sql[i] == ")":
            depth -= 1
            if depth == 0:
                return sql[open_paren + 1 : i]
    return sql[open_paren + 1 :]


def forbidden_aggregate(sql: str) -> str | None:
    """합계를 구하면 안 되는 열에 SUM/TOTAL을 쓰면 거부 이유(한국어 한 문장), 아니면 None."""
    lowered = sql.lower()
    for table, columns in STATE_COLUMNS.items():
        if table not in lowered:
            continue
        for m in _SUM.finditer(sql):
            inner = _argument(sql, m.end() - 1).lower()
            hit = next((c for c in columns if re.search(rf"\b{c}\b", inner)), None)
            if hit:
                return f"{table}.{hit}는 그 시각의 값이라 합계(SUM)를 구하지 않는다. 평균(AVG)이나 최대(MAX)를 쓴다"
    return None
