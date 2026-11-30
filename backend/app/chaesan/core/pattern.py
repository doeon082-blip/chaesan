"""요일과 시간대의 '평소 값'과 지난해 기온 참고: 지난 기록으로 계산한 평소 모습을 코드가 말한다(예보나 예측이 아니다).

왜 '예측'이라고 부르지 않나: 2025년 한 해(그중 일부 달은 값의 크기가 달라 뺀다)뿐이라
하루 단위 미래를 정확히 맞힌다고 말할 수 없다. 그래서 같은 요일, 같은 시간대의 중앙값과 사분위 범위를 '평소 값'으로 보여 주고,
비슷한 기록으로 맞혀 본 오차(하나 빼고 맞히기)를 함께 알린다. 표준 라이브러리만 쓴다(core 규칙).
"""

from __future__ import annotations

import re
import statistics
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Final, Literal, NamedTuple

type Metric = Literal["parked", "visitors"]


class Obs(NamedTuple):
    """연계 데이터의 한 시각: 날짜, 시, 주차대수, 방문객, 기온."""

    day: date
    hour: int
    parked: int | None
    visitors: int | None
    temp: float | None


MIN_SAMPLES: Final = 8  # 같은 요일, 시간대 기록이 이보다 적으면 말하지 않는다
MIN_MONTH_ROWS: Final = 600  # 하루가 거의 다 있는 달만 쓴다(11, 12월은 일부 날뿐)
SCALE_CHANGED_MONTHS: Final = frozenset(
    {8, 9}
)  # 값의 크기가 다른 달의 3분의 1~4분의 1이라 집계 방식이 바뀐 것으로 보이는 달(원인 미확인)
_DAYS: Final = "월화수목금토일"
_METRIC: Final = re.compile(r"방문객|방문|주차|차량|차\s*가?\s*몇")
_ASK: Final = re.compile(
    r"예상|예측|붐빌|붐벼|많을|많이\s*올|혼잡할|몰릴|올까|될까|얼마나\s*올|몇\s*(?:명|대)\s*(?:쯤|정도)?\s*올"
)
_PAST: Final = re.compile(r"어제|그제|작년|지난|예전|옛날|과거")
_HOUR: Final = re.compile(r"(오전|오후|아침|점심|저녁|밤|새벽)?\s*(\d{1,2})\s*시")


@dataclass(frozen=True, slots=True)
class Typical:
    n: int
    median: int
    low: int  # 아래 사분위
    high: int  # 위 사분위


def is_pattern_question(text: str) -> bool:
    """미래 하루의 방문객이나 주차를 '예상'하라는 질문인가(시설 이름이 든 다른 질문은 건드리지 않는다)."""
    return bool(_METRIC.search(text) and _ASK.search(text) and not _PAST.search(text))


def hour_in(text: str) -> int | None:
    """질문 속 시각(0~23). '오후 3시'는 15, '밤 10시'는 22. 없거나 범위 밖이면 None."""
    m = _HOUR.search(text)
    if not m:
        return None
    h = int(m.group(2))
    part = m.group(1) or ""
    if part in ("오후", "저녁", "밤") and h < 12:
        h += 12
    if part == "새벽" and h == 12:
        h = 0
    return h if 0 <= h <= 23 else None


def eligible(rows: Sequence[Obs]) -> list[Obs]:
    """평소 값에 쓸 기록: 하루가 거의 다 있는 달이고 값의 크기가 달라진 달(8, 9월)이 아닌 것."""
    per_month: dict[int, int] = {}
    for r in rows:
        per_month[r.day.month] = per_month.get(r.day.month, 0) + 1
    good = {m for m, n in per_month.items() if n >= MIN_MONTH_ROWS and m not in SCALE_CHANGED_MONTHS}
    return [r for r in rows if r.day.month in good]


def _quantile(sorted_values: Sequence[float], q: float) -> float:
    pos = q * (len(sorted_values) - 1)
    lo = int(pos)
    hi = min(lo + 1, len(sorted_values) - 1)
    return sorted_values[lo] + (sorted_values[hi] - sorted_values[lo]) * (pos - lo)


def _value(r: Obs, metric: Metric) -> int | None:
    """Obs에서 묻는 값(주차대수 또는 방문객)을 꺼낸다."""
    return r.parked if metric == "parked" else r.visitors


def typical(rows: Sequence[Obs], weekday: int, hour: int, metric: Metric) -> Typical | None:
    """같은 요일, 같은 시간대의 평소 값. 기록이 모자라면 None."""
    values = sorted(
        float(v) for r in eligible(rows) if r.day.weekday() == weekday and r.hour == hour and (v := _value(r, metric)) is not None
    )
    if len(values) < MIN_SAMPLES:
        return None
    return Typical(len(values), round(statistics.median(values)), round(_quantile(values, 0.25)), round(_quantile(values, 0.75)))


def leave_one_out_error(rows: Sequence[Obs], metric: Metric) -> float | None:
    """'하나 빼고 맞히기' 평균 오차율: 각 기록을 가리고 같은 요일, 시간대의 나머지 중앙값으로 맞혀 본다. 계산할 수 없으면 None."""
    cells: dict[tuple[int, int], list[float]] = {}
    for r in eligible(rows):
        v = _value(r, metric)
        if v is not None:
            cells.setdefault((r.day.weekday(), r.hour), []).append(float(v))
    errors: list[float] = []
    for values in cells.values():
        if len(values) < MIN_SAMPLES:
            continue
        for i, actual in enumerate(values):
            rest = values[:i] + values[i + 1 :]
            if actual > 0:
                errors.append(abs(statistics.median(rest) - actual) / actual)
    return statistics.mean(errors) if errors else None


def peak_hours(rows: Sequence[Obs], weekday: int, metric: Metric, top: int = 3) -> list[tuple[int, Typical]]:
    """그 요일에 평소 값이 가장 큰 시각 몇 개(큰 순서)."""
    found = [(h, t) for h in range(24) if (t := typical(rows, weekday, h, metric)) is not None]
    return sorted(found, key=lambda x: -x[1].median)[:top]


def pattern_sentence(
    day: date, label: str, unit: str, hour: int | None, found: Typical | None, peaks: list[tuple[int, Typical]], err: float | None
) -> str:
    """AI 없이 쓰는 평소 값 문장(코드가 센 값만). 예보가 아니라고 먼저 밝힌다."""
    when = f"{day.month}월 {day.day}일({_DAYS[day.weekday()]}요일)"
    error = f" 비슷한 기록으로 맞혀 보면 평균 오차는 약 {round(err * 100)}%였어요." if err is not None else ""
    if hour is not None and found is not None:
        body = (
            f"{when} {hour}시에는 {label}이 보통 {found.median:,}{unit}(대략 {found.low:,}~{found.high:,}{unit})일 거예요. "
            "예보가 아니라 2025년 같은 요일, 같은 시간대 기록으로 계산한 평소 값이에요."
        )
    elif peaks:
        top = ", ".join(f"{h}시 {t.median:,}{unit}" for h, t in peaks)
        body = (
            f"{when}에는 {label}이 {top} 순으로 많은 편일 거예요. 예보가 아니라 2025년 같은 요일 기록으로 계산한 평소 값이에요."
        )
    else:
        return ""
    return f"{body}{error} 행사나 날씨는 반영하지 못해요."


def reference_sentence(weekday: int, hour: int, found: Typical) -> str:
    """지금 값 아래에 붙이는 참고 문장(2025년 같은 요일, 시간대의 평소 값). 집계 기준을 확인하지 못해 비교하지 않는다."""
    return (
        f"참고로 2025년 {_DAYS[weekday]}요일 {hour}시 기록은 보통 {found.median:,}대(대략 {found.low:,}~{found.high:,}대)였어요. "
        "다만 두 자료의 집계 기준이 같은지 확인하지 못해서 많고 적음은 비교하지 않았어요."
    )


def climate_sentence(day: date, temps: Sequence[float]) -> str:
    """예보가 없는 먼 날의 기온 참고: 2025년 같은 시기(앞뒤 3일) 기록의 평균, 최저, 최고(1년뿐이라 평년이라 하지 않는다)."""
    if len(temps) < 30:
        return ""
    return (
        f"{day.month}월 {day.day}일은 아직 예보가 나오지 않는 먼 날이에요. "
        f"참고로 2025년 같은 시기(앞뒤 3일) 올림픽공원의 기온은 평균 {round(statistics.mean(temps))}도"
        f"(최저 {round(min(temps))}도, 최고 {round(max(temps))}도)였어요. "
        "예보가 아니라 지난해 기록이고, 기록이 1년뿐이라 평년이라고 하기에는 부족해요."
    )
