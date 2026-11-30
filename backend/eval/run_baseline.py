"""일반 챗봇 방식 기준선: 같은 질문을 자료 없이 같은 모델에 그대로 물어, 채산과 같은 기준으로 채점한다.

실행: `uv run python -m eval.run_baseline [--file eval/extra_questions.jsonl]` (backend/ 에서, Ollama 필요)
목적: 채산에서 '자료와 코드를 붙인 효과'를 숫자로 보이는 것. 모델이 같으므로 차이는 구조(자료 조회, 검사, 대조)에서 온다.
채점: 정답이 있는 질문만 센다(expect_contains가 답에 있으면 정답). 정답이 아닌 답은 거절·모름 / 틀린 숫자로 나눈다.
거절 판정은 낱말 목록(휴리스틱)이라 완전하지 않다: 정답이 아니면서 거절 낱말이 없고 숫자가 있으면 '틀린 숫자(환각 후보)'로 센다.
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
import urllib.request
from pathlib import Path
from typing import Any, Final

from app.chaesan.ingest.load import BACKEND_DIR

OLLAMA: Final = "http://127.0.0.1:11434/v1/chat/completions"
MODEL: Final = "gemma4:26b"
REFUSAL: Final = re.compile(r"알 수 없|확인할 수 없|정보가 없|제공되지|접근할 수 없|구체적인 (?:통계|데이터|수치)|가지고 있지|모릅니다|파악하기 어렵|답변드리기 어렵|찾을 수 없|아직 없|포함되어 있지|존재하지|제공해 주|제공해주|업로드")


def ask_plain(question: str) -> str:
    """자료도 도구도 없이 그대로 묻는다(일반 챗봇과 같은 조건)."""
    body = {
        "model": MODEL,
        "temperature": 0,
        "max_tokens": 400,
        "reasoning_effort": "none",
        "messages": [{"role": "user", "content": question}],
    }
    req = urllib.request.Request(OLLAMA, json.dumps(body).encode(), {"content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as res:  # noqa: S310 (로컬 주소 고정)
        return str(json.load(res)["choices"][0]["message"]["content"])


def norm(text: str) -> str:
    return text.replace(",", "").replace(" ", "")


def hit(token: str, q: dict[str, Any], hay: str) -> bool:
    """정답 낱말이 답에 있는가. '0', '20', '4월'처럼 짧은 낱말은 아무 숫자와도 겹치므로(우연 일치), 정답 문장 전체가 있을 때만 인정한다."""
    t = norm(token)
    return t in hay if len(t) >= 3 else norm(str(q["expected_answer"])) in hay


def classify(q: dict[str, Any], answer: str) -> str:
    """정답 / 거절·모름 / 틀린 숫자 / 숫자 없는 일반 답."""
    hay = norm(answer)
    if REFUSAL.search(answer):  # 거절 문장 속 우연히 같은 숫자(질문에 있던 날짜 등)를 정답으로 세지 않게 거절을 먼저 본다
        return "거절·모름"
    if q["expect_contains"] and all(any(hit(a, q, hay) for a in g) for g in q["expect_contains"]):
        return "정답"
    return "틀린 숫자" if re.search(r"\d{2,}", answer) else "일반 답(숫자 없음)"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--file", type=Path, default=BACKEND_DIR / "eval" / "extra_questions.jsonl")
    args = parser.parse_args()
    qs = [json.loads(x) for x in args.file.read_text(encoding="utf-8").splitlines() if x.strip()]
    qs = [q for q in qs if "answered" in q["expect_status"] and q["expect_contains"]]
    rows: list[dict[str, Any]] = []
    for q in qs:
        a = ask_plain(q["question"])
        kind = classify(q, a)
        rows.append({"id": q["id"], "question": q["question"], "kind": kind, "answer": a[:1500]})
        print(f"{kind:<10} {q['id']} {q['question']}")
    counts = {k: sum(r["kind"] == k for r in rows) for k in ("정답", "거절·모름", "틀린 숫자", "일반 답(숫자 없음)")}
    n = len(rows)
    print(f"\n정답이 있는 질문 {n}개 (같은 모델, 자료 없이)")
    for k, v in counts.items():
        print(f"  {k:<14}: {v}/{n} ({v / n:.0%})")
    print(f"  평균 답 길이   : {statistics.mean(len(r['answer']) for r in rows):.0f}자")
    out = BACKEND_DIR / "data" / "eval_baseline_results.json"
    out.write_text(json.dumps({"counts": counts, "n": n, "rows": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"질문별 결과: {out}")


if __name__ == "__main__":
    main()
