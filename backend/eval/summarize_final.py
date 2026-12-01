"""시험 결과 요약: 묶음(A, C)과 채점 등급(사실, 선택, 상태)별 통과율과 95% 윌슨 신뢰구간. 결과 파일만 읽는다(모델을 부르지 않는다)."""
from __future__ import annotations

import json
import math
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """95% 윌슨 신뢰구간(비율, 0~1)."""
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, c - h), min(1.0, c + h))


def fmt(k: int, n: int) -> str:
    lo, hi = wilson(k, n)
    return f"{k}/{n} ({100 * k / n:.0f}%, 95% 신뢰구간 {100 * lo:.0f}~{100 * hi:.0f}%)" if n else "해당 없음"


def summarize(result_file: Path) -> dict[str, Any]:
    d = json.loads(result_file.read_text(encoding="utf-8"))
    out: dict[str, Any] = {"incomplete": d.get("incomplete", False), "n": len(d["questions"])}
    groups: dict[str, list[bool]] = defaultdict(list)
    for q, g in zip(d["questions"], d["graded"], strict=True):
        groups["전체"].append(g["passed"])
        groups[f"{q.get('set', '?')}묶음"].append(g["passed"])
        groups[f"등급 {q.get('grading', '?')}"].append(g["passed"])
    for name, vals in sorted(groups.items()):
        out[name] = fmt(sum(vals), len(vals))
    providers: dict[str, int] = defaultdict(int)
    for c in d["cards"]:
        providers[str(c["meta"].get("provider", "?"))] += 1
    out["답한 AI"] = dict(providers)
    secs = [c["meta"]["elapsed_ms"] / 1000 for c in d["cards"]]
    out["질문당 초(평균)"] = round(sum(secs) / len(secs), 1) if secs else 0
    return out


if __name__ == "__main__":
    for arg in sys.argv[1:]:
        print(arg)
        for k, v in summarize(Path(arg)).items():
            print(f"  {k}: {v}")
