"""월별 예측의 검증 보고: 마지막 12개월을 가려 놓고 맞혀 본 평균 오차(MAPE)를 모델별로 잰다.

실행: `uv run python -m eval.backtest_forecast` (backend/ 에서, data/chaesan.sqlite 필요)
비교 대상: 작년 같은 달 그대로(계절 나이브), 계절 평균에 최근 수준 반영, 감쇠 추세, 세 모델의 평균(채산이 쓰는 앙상블).
검증 구간이 12개월 한 번뿐이라 오차는 거친 추정이다(표본이 작다). 숫자는 docs/기획서_수치정리.md에 옮긴다.
"""

from __future__ import annotations

import sqlite3

from app.chaesan.core.forecast import BACKTEST_MONTHS, _complete, _mean, _models
from app.chaesan.core.forecast_specs import FORECAST_SPECS
from app.chaesan.ingest.load import DB_PATH

NAMES = ["작년 같은 달", "계절 평균", "감쇠 추세", "앙상블(평균)"]


def main() -> None:
    con = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    print(f"{'시계열':<22}" + "".join(f"{n:>14}" for n in NAMES) + "   (평균 오차율, 마지막 12개월 검증)")
    for spec in FORECAST_SPECS.values():
        asks = ["올림픽공원", "미사경정공원"] if spec.group_column == "lot" else [""]  # 질문 글자로 고르는 구분을 모두 돈다
        for name, sql in [pair for ask in asks for pair in spec.queries(ask)]:
            rows = [dict(zip([c[0] for c in con.execute(sql).description], r, strict=True)) for r in con.execute(sql)]
            history = _complete([spec.parse(r) for r in rows])
            assert history is not None
            held = history[-BACKTEST_MONTHS:]
            guesses = _models(history[:-BACKTEST_MONTHS], [m for m, _ in held])
            actual = [v for _, v in held]
            errs = [
                _mean([abs(g[i] - a) / a for g, a in zip(guesses, actual, strict=True)]) for i in range(3)
            ] + [_mean([abs(_mean(g) - a) / a for g, a in zip(guesses, actual, strict=True)])]
            print(f"{spec.noun + ' ' + name:<22}" + "".join(f"{e:>13.1%} " for e in errs))
    con.close()


if __name__ == "__main__":
    main()
