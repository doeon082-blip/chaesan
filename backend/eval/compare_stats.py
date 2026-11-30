"""채산과 일반 챗봇 방식(기준선)을 같은 질문으로 비교하는 통계: 정답률의 95% 신뢰구간과 맥니마 검정.

실행: `uv run python -m eval.compare_stats` (eval_extra_questionsbase_results.json 과 eval_baseline_results.json 필요)
- 윌슨 구간: 표본이 작을 때(44문항) 정답률이 어느 범위에 있다고 말할 수 있는지(정규근사보다 안전한 구간).
- 맥니마 검정: 같은 질문을 두 방식이 풀었을 때, 한쪽만 맞힌 질문 수의 차이가 우연인지(정확 이항 검정, 양쪽).
표준 라이브러리만 쓴다.
"""

from __future__ import annotations

import json
import math

from app.chaesan.ingest.load import BACKEND_DIR
from eval.run_eval import haystack
from eval.run_baseline import hit


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """윌슨 점수 구간(비율 k/n의 95% 신뢰구간)."""
    if n == 0:
        return 0.0, 0.0
    p = k / n
    d = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / d
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, centre - half), min(1.0, centre + half)


def mcnemar_exact(only_a: int, only_b: int) -> float:
    """한쪽만 맞힌 질문 수(only_a, only_b)로 계산한 양쪽 정확 p값(귀무가설: 두 방식이 같다)."""
    n = only_a + only_b
    if n == 0:
        return 1.0
    k = min(only_a, only_b)
    tail = sum(math.comb(n, i) for i in range(k + 1)) / 2**n
    return min(1.0, 2 * tail)


def main() -> None:
    base = json.loads((BACKEND_DIR / "data" / "eval_baseline_results.json").read_text(encoding="utf-8"))
    ours = json.loads((BACKEND_DIR / "data" / "eval_extra_questionsbase_results.json").read_text(encoding="utf-8"))
    base_ok = {r["id"]: r["kind"] == "정답" for r in base["rows"]}
    # 채산도 기준선과 같은 엄격한 규칙으로 다시 채점한다(짧은 낱말의 우연 일치를 인정하지 않는다)
    ours_ok: dict[str, bool] = {}
    for q, c in zip(ours["questions"], ours["cards"], strict=True):
        if q["id"] in base_ok:
            hay = haystack(c)
            ours_ok[q["id"]] = c["status"] == "answered" and all(any(hit(a, q, hay) for a in g) for g in q["expect_contains"])
    ids = sorted(base_ok)
    n = len(ids)
    a = sum(ours_ok[i] for i in ids)
    b = sum(base_ok[i] for i in ids)
    for name, k in (("채산", a), ("자료 없는 같은 모델", b)):
        lo, hi = wilson(k, n)
        print(f"{name:<14}: {k}/{n} = {k / n:.0%}  (95% 신뢰구간 {lo:.0%} ~ {hi:.0%})")
    only_ours = sum(ours_ok[i] and not base_ok[i] for i in ids)
    only_base = sum(base_ok[i] and not ours_ok[i] for i in ids)
    print(f"채산만 맞힘 {only_ours}문항, 기준선만 맞힘 {only_base}문항, 맥니마 정확검정 p = {mcnemar_exact(only_ours, only_base):.2g}")


if __name__ == "__main__":
    main()
