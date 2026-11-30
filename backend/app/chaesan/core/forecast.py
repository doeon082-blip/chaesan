"""월별 값의 간단한 예측: 통계 모델 세 개의 평균(앙상블)과 오차 범위, 지난 12개월 검증.

왜 이렇게 만들었나
- 자료가 짧다(주차 36개월, 테니스장 60개월). 복잡한 머신러닝은 이 크기에서 과적합하기 쉬워서,
  계절과 추세만 쓰는 단순한 모델 세 개를 평균 낸다. 한 모델이 튀어도 평균이 덜 흔들린다(앙상블의 이유).
  표준 라이브러리만 쓴다(core 규칙).
- 예측 숫자는 LLM이 아니라 이 코드가 계산한다. LLM은 결과를 설명만 한다(숫자는 코드가, 말은 LLM이).
- 마지막 12개월을 가려 놓고 맞혀 보는 검증으로 오차(MAPE)와 오차 범위를 정한다.
  '작년과 같다'는 가장 단순한 기준보다 나은지도 잰다.
  나아지지 않으면 호출한 쪽이 '참고용'으로만 말하게 reliable을 거짓으로 돌려준다.
"""

from __future__ import annotations

import itertools
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

MIN_HISTORY: Final = 24  # 검증(12개월 가려 맞히기)을 하려면 최소 이만큼의 달이 필요하다
BACKTEST_MONTHS: Final = 12
MAX_HORIZON: Final = 24  # 마지막 달에서 이만큼 넘게 먼 달은 예측하지 않는다
DAMPING: Final = 0.9  # 추세를 앞으로 갈수록 약하게 이어 가는 비율(과대 예측 방지)
RELIABLE_MAPE: Final = 0.25  # 검증 평균 오차율이 이보다 크면 '참고용'

type Month = tuple[int, int]  # (연, 월)


@dataclass(frozen=True, slots=True)
class ForecastPoint:
    year: int
    month: int
    value: int  # 앙상블 예측(반올림)
    low: int  # 검증 오차에서 정한 오차 범위(대략 80%)
    high: int


@dataclass(frozen=True, slots=True)
class ForecastResult:
    points: list[ForecastPoint]
    n_history: int
    last: Month  # 마지막으로 실제 값이 있는 달
    mape: float  # 앙상블의 검증 평균 오차율(0.1 = 10%)
    naive_mape: float  # '작년 같은 달과 같다'의 검증 평균 오차율
    reliable: bool  # 검증 오차가 작고 단순 기준보다 낫다


def _month_index(m: Month) -> int:
    return m[0] * 12 + (m[1] - 1)


def _mean(xs: Sequence[float]) -> float:
    return sum(xs) / len(xs)


def _models(history: Sequence[tuple[Month, float]], targets: Sequence[Month]) -> list[list[float]]:
    """세 모델의 예측: 목표 달마다 [계절 나이브, 계절 평균에 최근 수준 반영, 감쇠 추세]를 돌려준다.
    history는 달이 이어지는 (달, 값) 목록(빠진 달 없음)이다."""
    values = [v for _, v in history]
    n = len(values)
    last_idx = _month_index(history[-1][0])
    by_month: dict[int, list[float]] = {}
    for (_, mo), v in history:
        by_month.setdefault(mo, []).append(v)
    overall = _mean(values)
    recent = _mean(values[-12:])
    # 계절 지수: 그 달의 평균이 전체 평균의 몇 배인가(1.0이 평균)
    index = {mo: (_mean(vs) / overall if overall else 1.0) for mo, vs in by_month.items()}
    # 계절을 걷어낸 값에 직선 추세(최소제곱)를 맞춘다
    deseason = [v / (index[mo] or 1.0) for (_, mo), v in history]
    t_mean = (n - 1) / 2
    d_mean = _mean(deseason)
    denom = sum((t - t_mean) ** 2 for t in range(n)) or 1.0
    slope = sum((t - t_mean) * (d - d_mean) for t, d in enumerate(deseason)) / denom
    level = d_mean + slope * ((n - 1) - t_mean)  # 마지막 달의 추세선 값
    out: list[list[float]] = []
    for year, month in targets:
        h = _month_index((year, month)) - last_idx
        same = by_month.get(month)
        naive = same[-1] if same else recent  # 가장 최근의 같은 달
        seasonal = (_mean(same) if same else recent) * (recent / overall if overall else 1.0)
        reach = sum(DAMPING**k for k in range(1, h + 1))
        trend = (level + slope * reach) * index.get(month, 1.0)
        out.append([max(naive, 0.0), max(seasonal, 0.0), max(trend, 0.0)])
    return out


def _complete(series: Sequence[tuple[int, int, float]]) -> list[tuple[Month, float]] | None:
    """(연, 월, 값) 목록을 달 순서로 정리한다. 중간에 빠진 달이 있으면 None(예측하지 않는다)."""
    ordered = sorted(((y, m), float(v)) for y, m, v in series)
    for (a, _), (b, _) in itertools.pairwise(ordered):
        if _month_index(b) - _month_index(a) != 1:
            return None
    return ordered


def _quantile(xs: Sequence[float], q: float) -> float:
    s = sorted(xs)
    pos = q * (len(s) - 1)
    lo = int(pos)
    hi = min(lo + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (pos - lo)


def forecast_months(series: Sequence[tuple[int, int, float]], targets: Sequence[Month]) -> ForecastResult | None:
    """월별 (연, 월, 값) 기록으로 목표 달들의 값을 예측한다. 예측할 수 없으면 None.
    None인 경우: 기록이 24개월 미만, 중간에 빠진 달, 목표가 없거나 마지막 달 이전이거나 24개월보다 먼 달, 값이 음수."""
    history = _complete(series)
    if history is None or len(history) < MIN_HISTORY or not targets or any(v < 0 for _, v in history):
        return None
    last = history[-1][0]
    horizons = [_month_index(t) - _month_index(last) for t in targets]
    if any(h < 1 or h > MAX_HORIZON for h in horizons):
        return None
    # 검증: 마지막 12개월을 가리고 그 앞까지로 맞혀 본다
    train, held = history[:-BACKTEST_MONTHS], history[-BACKTEST_MONTHS:]
    guesses = _models(train, [m for m, _ in held])
    ens = [_mean(g) for g in guesses]
    actual = [v for _, v in held]
    safe = [a if a else 1.0 for a in actual]
    mape = _mean([abs(e - a) / s for e, a, s in zip(ens, actual, safe, strict=True)])
    naive_mape = _mean([abs(g[0] - a) / s for g, a, s in zip(guesses, actual, safe, strict=True)])
    # 오차 범위: 검증에서 실제와 예측이 벌어진 비율(절대값)의 80번째 백분위를 위아래로 같게 적용한다.
    # 한쪽으로 치우친 모델이어도 범위가 예측값을 포함한다.
    errors = [abs(a - e) / e for a, e in zip(actual, ens, strict=True) if e > 0]
    band = _quantile(errors, 0.8) if errors else 0.0
    final = _models(history, list(targets))
    points = []
    for (year, month), g in zip(targets, final, strict=True):
        value = _mean(g)
        points.append(ForecastPoint(year, month, round(value), round(value * max(1 - band, 0.0)), round(value * (1 + band))))
    return ForecastResult(points, len(history), last, mape, naive_mape, mape <= RELIABLE_MAPE and mape < naive_mape)


def forecast_sentence(label: str, unit: str, result: ForecastResult) -> str:
    """AI 없이 쓰는 예측 문장(코드가 계산한 값만 쓴다). label은 '올림픽공원 주차 대수' 같은 이름, unit은 '대', '명' 같은 단위."""
    pts = result.points
    if len(pts) == 1:
        p = pts[0]
        body = f"{p.year}년 {p.month}월 {label}는 약 {p.value:,}{unit}으로 예측돼요(대략 {p.low:,}~{p.high:,}{unit})."
    else:
        first, last = pts[0], pts[-1]
        total = sum(p.value for p in pts)
        body = (
            f"{first.year}년 {first.month}월부터 {last.year}년 {last.month}월까지 {label}는 달마다 예측해 아래 표에 정리했고, "
            f"합치면 약 {total:,}{unit}이에요."
        )
    caution = "과거 기록으로 계산한 예측이라 실제와 다를 수 있어요."
    if not result.reliable:
        caution = "지난 12개월을 맞혀 본 오차가 커서 참고용으로만 봐 주세요."
    return f"{body} {caution}"
