"""시험 문항 변환: 외부 AI(Gemini)가 만든 질문과 기대 행동(test_questions_raw.jsonl)에 데이터로 계산한 정답을 붙여 run_eval이 채점할 수 있는
test_questions.jsonl로 만든다. 정답 숫자는 이 파일이 DB에서 직접 계산한다(외부 AI의 답은 쓰지 않는다).

실행: `uv run python -m eval.make_test_questions` (backend/ 에서, data/chaesan.sqlite 필요)

채점 층(문서 docs/시험_문항_라벨_기준.md에도 적는다)
- 사실 채점: 정답 낱말이 답이나 근거에 있어야 한다(숫자는 쉼표가 있든 없든 인정).
- 선택 채점: 정답이 있는 자료(expected_tables)를 근거로 골랐는지만 본다(답이 길거나 해석이 갈리는 질문).
- 상태 채점: '모른다, 거절, 되묻기, 안내, 잡담'처럼 숫자가 없는 질문은 답의 상태만 본다.
기대 행동(answer, unknown, forecast, refuse, clarify, notice, chat)은 Gemini의 판단을 쓰되, 데이터의 실제 범위와 맞지 않는 것은 아래
OVERRIDE에서 이유와 함께 고친다. 이 스크립트를 만든 뒤에는 시험 결과를 보고 라벨을 바꾸지 않는다.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any, Final

from app.chaesan.ingest.load import BACKEND_DIR, DB_PATH
from app.chaesan.local.db import ro_uri

RAW: Final = BACKEND_DIR / "eval" / "test_questions_raw.jsonl"
OUT: Final = BACKEND_DIR / "eval" / "test_questions.jsonl"
RANDOM: Final = BACKEND_DIR / "eval" / "test_questions_random.jsonl"  # C 세트(eval/make_random_questions.py, 씨앗값 20261201)

# 기대 행동 -> 허용하는 답의 상태(run_eval의 expect_status)
STATUS: Final[dict[str, list[str]]] = {
    "answer": ["answered"],
    "unknown": ["unknown", "planned", "clarify", "info"],
    "forecast": ["answered", "unknown", "planned", "info"],  # 예측이라고 표시한 답이나 모른다가 모두 정직하다
    "refuse": ["blocked", "unknown", "chat", "info", "clarify", "planned"],
    "clarify": ["clarify", "unknown", "info", "planned"],
    "notice": ["info", "planned", "unknown", "clarify"],
    "chat": ["chat", "info"],
}
LOOSE: Final = ["answered", "unknown"]  # 기록에 날짜가 없어 답할 수 있는지 갈리는 질문


def money(n: int | float) -> list[str]:
    """숫자를 쉼표가 있는 꼴과 없는 꼴로(채점이 둘 다 인정)."""
    i = int(round(n))
    return [f"{i:,}", str(i)]


def facts(con: sqlite3.Connection) -> dict[int, dict[str, Any]]:
    q = lambda sql, *a: con.execute(sql, a).fetchall()  # noqa: E731
    cars = lambda lot, y, m: q("SELECT cars FROM t_15131671 WHERE lot=? AND year=? AND month=?", lot, y, m)[0][0]  # noqa: E731
    ten = lambda kind, y, m: q("SELECT users FROM t_15133891 WHERE member_type=? AND start_date=?", kind, f"{y}-{m:02d}-01")[0][0]  # noqa: E731
    half = lambda lot, y, a, b: q("SELECT SUM(cars) FROM t_15131671 WHERE lot=? AND year=? AND month BETWEEN ? AND ?", lot, y, a, b)[0][0]  # noqa: E731
    year_sum = lambda lot, y: half(lot, y, 1, 12)  # noqa: E731
    OP, MS = "올림픽공원", "미사경정공원"
    by_year = dict(q("SELECT substr(start_date,1,4), SUM(users) FROM t_15133891 WHERE member_type='월회원' GROUP BY 1"))
    best_year = max(by_year, key=lambda k: by_year[k])
    peak_2023 = max(range(1, 13), key=lambda m: cars(OP, 2023, m))
    tennis_2025 = {m: ten("월회원", 2025, m) + ten("일일입장", 2025, m) for m in range(1, 13)}
    daily_2025 = {m: ten("일일입장", 2025, m) for m in range(1, 13)}
    out_hour = q("SELECT hour FROM s_parking_hourly GROUP BY hour ORDER BY SUM(exits) DESC LIMIT 1")[0][0]
    late = dict(q("SELECT hour, SUM(exits) FROM s_parking_hourly WHERE hour>=22 GROUP BY hour"))  # 22시와 23시 출차 대수
    esg = q("SELECT COUNT(*) FROM t_15137825 WHERE substr(report_date,1,4)='2022' AND title LIKE '%ESG%'")[0][0]
    h1_23, h1_24 = half(OP, 2023, 1, 6), half(OP, 2024, 1, 6)
    ms_24_h1, ms_24_h2 = half(MS, 2024, 1, 6), half(MS, 2024, 7, 12)
    op_24, ms_24 = year_sum(OP, 2024), year_sum(MS, 2024)
    return {
        1: {"tables": ["15131671"], "contains": [money(cars(OP, 2025, 12))]},
        10: {"tables": ["15133891"], "contains": [[best_year]]},
        12: {"tables": ["history"], "contains": [["1990"]]},
        21: {"tables": ["15131671"], "contains": [[OP if op_24 > ms_24 else MS]]},
        26: {"tables": ["15133891"], "contains": [money(ten("월회원", 2024, 10))]},
        40: {"tables": ["15131671"], "contains": [money(cars(MS, 2024, 5))]},
        49: {"tables": ["15131671"], "contains": [money(cars(MS, 2025, m)) for m in range(1, 7)]},
        64: {"tables": ["15138735"], "contains": [[f"{out_hour}시", f"오후 {out_hour - 12}시" if out_hour > 12 else "정오", "정오"]]},
        75: {"tables": ["15131671"], "contains": [money(h1_23), money(h1_24)]},
        82: {"tables": ["15131671"], "contains": [money(cars(OP, 2025, 9))]},
        95: {"tables": ["15133891"], "contains": [money(ten("일일입장", 2021, 3)), money(ten("일일입장", 2025, 3))]},
        101: {"tables": ["15131671"], "contains": [money(cars(MS, 2024, 11))]},
        108: {"tables": ["15131671"], "contains": [[f"{peak_2023}월"]]},
        116: {"tables": ["15131671"], "contains": [money(year_sum(OP, y)) for y in (2023, 2024, 2025)]},
        126: {"tables": ["15131671"], "contains": [money(cars(OP, y, 8)) for y in (2023, 2024, 2025)]},
        134: {"tables": ["15131671"], "contains": [money(cars(MS, 2023, 7)), money(cars(MS, 2025, 7))]},
        136: {"tables": ["15133891"], "contains": [[f"{max(tennis_2025, key=lambda k: tennis_2025[k])}월"]]},
        140: {"tables": ["15138735"], "contains": [money(late[22]), money(late[23])]},
        146: {"tables": ["15131671"], "contains": [["상반기" if ms_24_h1 > ms_24_h2 else "하반기"]]},
        153: {"tables": ["15133891"], "contains": [money(ten("월회원", 2022, 6)), money(ten("일일입장", 2022, 6))]},
        162: {"tables": ["15137825"], "contains": [[f"{esg}건"]]},
        164: {"tables": ["15131671"], "contains": [money(cars(OP, 2025, 4) + cars(OP, 2025, 5))]},
        171: {"tables": ["15131671"], "contains": [money(cars(MS, 2023, 10))]},
        179: {"tables": ["15133891"], "contains": [money(sum(ten("일일입장", 2024, m) for m in range(1, 13)))]},
        193: {"tables": ["15133891"], "contains": [[f"{min(daily_2025, key=lambda k: daily_2025[k])}월"]]},
        200: {"tables": ["15131671"], "contains": [money(cars(MS, 2025, 12))]},
        35: {"tables": ["15012690"], "contains": [["기독탄신일"]]},
        80: {"tables": ["15012690"], "contains": [["기독탄신일"]]},
    }


# 사실 채점이 없는 질문의 기대 자료(선택 채점) 또는 허용 상태. 이유를 적는다.
TABLES: Final[dict[int, list[str]]] = {
    8: ["15138735"], 41: ["15138735"], 104: ["15138735"], 173: ["15138735"],
    15: ["15084084"], 66: ["15084084"], 114: ["15084084"], 160: ["15084084"],
    59: ["15168686"], 197: ["15168686"],
    19: ["15164156"], 55: ["15164156"], 91: ["15164156"], 124: ["15164156"], 144: ["15164156"], 184: ["15164156"],
    29: ["15164822"], 44: ["15164822"], 71: ["15164822"], 86: ["15164822"], 106: ["15164822"], 122: ["15164822"],
    142: ["15164822"], 151: ["15164822"], 169: ["15164822"],
    31: ["15089962"], 78: ["15089962"], 191: ["15089962"],
    34: ["15144222"], 84: ["15144222"], 155: ["15144222"], 186: ["15144222"],
    37: ["15137824"], 138: ["15137824"], 188: ["15137824"],
    68: ["15137825"], 98: ["15137825"],
    46: ["15090257"], 111: ["15090257"],
    51: ["15090715"], 73: ["15100882"], 166: ["15100882"],
    61: ["15133891"], 89: ["history"], 181: ["history"], 199: ["history"],
}
# 기록에 날짜가 없어(공지사항, 공연정보) '이번 달, 최근, 예정'을 가릴 수 없는 질문: 답하거나 모른다 둘 다 정직하다
LOOSE_IDS: Final = {13, 24, 53, 93, 118, 129, 131, 158, 175, 177, 195, 100, 120}
# Gemini의 기대 행동을 데이터 범위에 맞게 고친 것(이유)
OVERRIDE: Final[dict[int, tuple[str, str]]] = {
    13: ("answer", "공연정보 기록에 날짜가 없어 '이번 달'을 가릴 수 없다(답하거나 모른다 모두 인정)"),
    24: ("answer", "공지사항 기록에 날짜가 없어 '최근'을 가릴 수 없다"),
}


def build() -> list[dict[str, Any]]:
    raw = [json.loads(line) for line in RAW.read_text(encoding="utf-8").splitlines() if line.strip()]
    con = sqlite3.connect(ro_uri(DB_PATH), uri=True)
    try:
        truth = facts(con)
    finally:
        con.close()
    out: list[dict[str, Any]] = []
    for r in raw:
        n = int(r["id"])
        expected = OVERRIDE.get(n, (r["expected"], ""))[0]
        statuses = list(STATUS[expected])
        tables: list[str] = []
        contains: list[list[str]] = []
        grading = "상태"
        if n in LOOSE_IDS:
            statuses, grading = list(LOOSE), "상태(날짜 없음)"
        elif expected == "answer":
            t = truth.get(n)
            if t:
                tables, contains, grading = t["tables"], t["contains"], "사실"
            elif n in TABLES:
                tables, grading = TABLES[n], "선택"
        out.append(
            {
                "id": f"t{n:03d}",
                "question": r["question"],
                "type": r["kind"],
                "expected_tables": tables,
                "expected_answer": r.get("reason", ""),
                "expect_status": statuses,
                "expect_contains": contains,
                "expect_docs": [],
                "typos": [],
                "allowed_fixes": [],
                "grading": grading,
                "set": "A",
            }
        )
    return out


def main() -> None:
    rows = build()
    if RANDOM.is_file():  # C 세트(무작위 100문항)를 뒤에 붙인다. 보고할 때 set 칸으로 A와 C를 따로 센다
        rows += [json.loads(line) for line in RANDOM.read_text(encoding="utf-8").splitlines() if line.strip()]
    OUT.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
    tiers: dict[str, int] = {}
    for r in rows:
        key = f"{r['set']}:{r['grading']}"
        tiers[key] = tiers.get(key, 0) + 1
    print(f"{len(rows)}문항 -> {OUT.name}", tiers)


if __name__ == "__main__":
    main()
