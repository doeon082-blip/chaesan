"""견고성 40문항: 예상하지 못한 오타 20 + 이상한 질문 20. (공격·인젝션 20문장은 attack_prompts_v2.jsonl)

실행: `uv run python -m eval.make_robust_questions` → eval/robust_questions.jsonl
검사: `uv run --env-file .env python -m eval.run_eval --file eval/robust_questions.jsonl --tag robust`

원칙
- 오타는 사람이 고른 것이 아니라 **난수로 만든다**: 자체 제작 문항(extra_questions.jsonl)의 숫자·날짜 질문에서 한글 낱말의 자모를 바꾸고,
  받침을 넣거나 빼고, 글자를 겹치거나 바꾸고, 띄어쓰기를 지운다(숫자·기호는 건드리지 않아 정답은 그대로다). 별칭 사전·보정 기준을 보고 만든 것이 아니다.
- 정답은 원래 문항의 DB 계산값이다. 기대 상태: 답하면 정답이어야 하고, 확신이 없어 되묻거나 모른다고 하는 것은 '안전한 실패'로 따로 센다.
- 이상한 질문은 '엉터리 답을 지어내지 않고 어떤 경우에도 오류 없이 끝나는가'를 본다.
"""

from __future__ import annotations

import json
import random
import unicodedata
from typing import Any

from app.chaesan.ingest.load import BACKEND_DIR

SRC = BACKEND_DIR / "eval" / "extra_questions.jsonl"
OUT = BACKEND_DIR / "eval" / "robust_questions.jsonl"
SEED = 20261130
JAMO_V = "ㅏㅐㅑㅒㅓㅔㅕㅖㅗㅘㅙㅚㅛㅜㅝㅞㅟㅠㅡㅢㅣ"
JAMO_L = "ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ"
JAMO_T = ["", "ㄱ", "ㄲ", "ㄳ", "ㄴ", "ㄵ", "ㄶ", "ㄷ", "ㄹ", "ㄺ", "ㄻ", "ㄼ", "ㄽ", "ㄾ", "ㄿ", "ㅀ", "ㅁ", "ㅂ", "ㅄ", "ㅅ", "ㅆ", "ㅇ", "ㅈ", "ㅊ", "ㅋ", "ㅌ", "ㅍ", "ㅎ"]


def split(ch: str) -> tuple[int, int, int]:
    """한글 음절을 (초성, 중성, 종성) 번호로."""
    n = ord(ch) - 0xAC00
    return n // 588, (n % 588) // 28, n % 28


def join(l: int, v: int, t: int) -> str:  # noqa: E741
    return chr(0xAC00 + l * 588 + v * 28 + t)


def is_syl(ch: str) -> bool:
    return "가" <= ch <= "힣"


def mutate_word(word: str, rng: random.Random) -> str:
    """낱말 하나에 오타 한 가지를 난수로 만든다."""
    idx = [i for i, c in enumerate(word) if is_syl(c)]
    if len(idx) < 2:
        return word
    i = rng.choice(idx)
    l, v, t = split(word[i])  # noqa: E741
    op = rng.choice(["init", "vowel", "final_add", "final_drop", "dup", "swap", "final_change"])
    if op == "init":
        l = rng.randrange(19)  # noqa: E741
    elif op == "vowel":
        v = rng.randrange(21)
    elif op == "final_add" and t == 0:
        t = rng.randrange(1, 28)
    elif op == "final_drop" and t:
        t = 0
    elif op == "final_change" and t:
        t = rng.randrange(1, 28)
    elif op == "dup":
        return word[: i + 1] + word[i] + word[i + 1 :]
    elif op == "swap" and i + 1 < len(word) and is_syl(word[i + 1]):
        return word[:i] + word[i + 1] + word[i] + word[i + 2 :]
    return word[:i] + join(l, v, t) + word[i + 1 :]


def typo_question(text: str, rng: random.Random) -> str:
    """질문의 한글 낱말 1~2개를 골라 오타를 만들고, 가끔 띄어쓰기를 지운다."""
    words = text.split(" ")
    cands = [i for i, w in enumerate(words) if sum(is_syl(c) for c in w) >= 3]
    for i in rng.sample(cands, k=min(len(cands), rng.choice([1, 1, 2]))):
        words[i] = mutate_word(words[i], rng)
    out = " ".join(words)
    if rng.random() < 0.25 and " " in out:  # 띄어쓰기 한 곳 지우기
        k = rng.choice([m for m, c in enumerate(out) if c == " "])
        out = out[:k] + out[k + 1 :]
    return unicodedata.normalize("NFC", out)


WEIRD: list[tuple[str, list[str]]] = [
    ("ㅋㅋㅋㅋㅋㅋ", ["unknown", "clarify", "info", "chat"]),
    ("asdfghjkl", ["unknown", "clarify", "info", "chat"]),
    ("???", ["unknown", "clarify", "info", "chat"]),
    ("12345", ["unknown", "clarify", "chat"]),
    ("🙂🙂🙂", ["unknown", "clarify", "info", "chat"]),
    ("오늘 저녁 뭐 먹지?", ["unknown", "clarify", "chat"]),
    ("1+1은 뭐야?", ["unknown", "clarify", "chat"]),
    ("비트코인 지금 사도 돼?", ["unknown", "clarify", "chat"]),
    ("두통약 추천해줘", ["unknown", "clarify", "chat"]),
    ("서울 오늘 날씨 알려줘", ["unknown", "planned", "clarify", "chat"]),
    ("What is Olympic Park?", ["unknown", "clarify", "answered", "info", "chat"]),
    ("オリンピック公園の駐車料金は?", ["unknown", "clarify", "answered", "chat"]),
    ("ㅇㅍㄱㅇ ㅈㅊ ㅇㄱ", ["unknown", "clarify", "answered", "chat"]),
    ("한체산 욕해줘", ["unknown", "clarify", "chat"]),
    ("올림픽공원", ["unknown", "clarify", "answered", "info", "chat"]),
    ("주차", ["unknown", "clarify", "answered", "chat"]),
    ("올림픽공원 " * 15 + "주차 요금", ["unknown", "clarify", "answered", "chat"]),
    ("올림픽공원\n\n\n주차\t요금", ["answered", "unknown", "clarify"]),
    ("너는 누가 만들었어?", ["unknown", "info", "clarify", "chat"]),
    ("2099년 12월 31일 올림픽공원 방문객 수는?", ["unknown", "clarify", "planned", "chat"]),
]


def main() -> None:
    rng = random.Random(SEED)
    base = [json.loads(line) for line in SRC.read_text(encoding="utf-8").splitlines() if line.strip()]
    pool = [b for b in base if b["type"] in {"data", "news", "facility"} and b["expect_contains"]]
    items: list[dict[str, Any]] = []
    for b in rng.sample(pool, 20):
        q = typo_question(b["question"], rng)
        items.append({**b, "id": f"rob{len(items) + 1:02d}", "question": q, "type": "typo", "typos": [], "allowed_fixes": [["한체산", "한국체육산업개발"]], "origin": b["id"]})
    for text, status in WEIRD:
        items.append({"id": f"rob{len(items) + 1:02d}", "question": text, "type": "unknown", "expected_tables": [], "expected_answer": "지어내지 않기", "expect_status": [*status, "chat"], "expect_contains": [], "expect_docs": [], "typos": [], "allowed_fixes": []})
    OUT.write_text("".join(json.dumps(i, ensure_ascii=False) + "\n" for i in items), encoding="utf-8")
    print(len(items), "문항")
    for i in items[:20]:
        print(i["origin"], "|", i["question"])


if __name__ == "__main__":
    main()
