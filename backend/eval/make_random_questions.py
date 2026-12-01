"""무작위 시험 문항 생성: 데이터의 행을 고정된 씨앗값으로 뽑아 질문과 정답을 함께 만든다(C 세트, 100문항).

실행: `uv run python -m eval.make_random_questions` (backend/ 에서, data/chaesan.sqlite 필요)
출력: eval/test_questions_random.jsonl

왜 무작위인가: 사람이나 AI가 '무슨 질문을 낼지' 고르면 취향과 편향이 들어간다. 데이터 행을 무작위로 뽑으면 질문이 데이터를 골고루 덮는다.
씨앗값은 시험일(2026-12-01)로 정했고, 이 파일을 커밋한 뒤에 생성했다(문항을 보고 고르지 않았다는 증거). 한계: 말투가 틀에 박혀 있어
사람이 쓴 질문보다 쉽다(그래서 점수가 높게 나올 수 있다). 사람 말투는 A 세트(Gemini 시민 질문)가 맡는다.
정답은 DB에서 바로 계산한다. 합계로 구하면 안 되는 시간별 값(주차대수, 방문객)은 평균과 최대만 묻는다.
"""

from __future__ import annotations

import json
import random
import sqlite3
from pathlib import Path
from typing import Any, Final

from app.chaesan.ingest.load import BACKEND_DIR, DB_PATH
from app.chaesan.local.db import ro_uri

SEED: Final = 20261201
OUT: Final = BACKEND_DIR / "eval" / "test_questions_random.jsonl"
UNKNOWN_STATUS: Final = ["unknown", "planned", "clarify", "info"]


def money(n: int | float) -> list[str]:
    i = int(round(n))
    return [f"{i:,}", str(i)]


def row(i: int, kind: str, question: str, tables: list[str], contains: list[list[str]], why: str, status: list[str] | None = None) -> dict[str, Any]:
    return {
        "id": f"r{i:03d}",
        "question": question,
        "type": kind,
        "expected_tables": tables,
        "expected_answer": why,
        "expect_status": status or ["answered"],
        "expect_contains": contains,
        "expect_docs": [],
        "typos": [],
        "allowed_fixes": [],
        "grading": "사실" if contains else "상태",
        "set": "C",
    }


def build(con: sqlite3.Connection, seed: int = SEED) -> list[dict[str, Any]]:
    rng = random.Random(seed)
    q = lambda sql, *a: con.execute(sql, a).fetchall()  # noqa: E731
    out: list[dict[str, Any]] = []

    def add(*args: Any, **kw: Any) -> None:
        out.append(row(len(out) + 1, *args, **kw))

    # 1) 월별 주차 20개
    cells = q("SELECT lot, year, month, cars FROM t_15131671")
    for lot, y, m, cars in rng.sample(cells, 20):
        add("월별주차", f"{y}년 {m}월 {lot} 주차 대수는 몇 대야?", ["15131671"], [money(cars)], "월별주차현황")
    # 2) 테니스장 15개
    cells = q("SELECT member_type, start_date, users FROM t_15133891")
    for kind, start, users in rng.sample(cells, 15):
        y, m = int(start[:4]), int(start[5:7])
        add("테니스장", f"{y}년 {m}월 테니스장 {kind} 이용자는 몇 명이야?", ["15133891"], [money(users)], "테니스장 이용 정보")
    # 3) 2024년 7월 시간대별 입출차 15개(입차 10, 출차 5)
    cells = q("SELECT date, hour, entries, exits FROM s_parking_hourly WHERE date LIKE '2024-07-%' AND entries IS NOT NULL")
    for i, (d, h, ent, ex) in enumerate(rng.sample(cells, 15)):
        day = int(d[8:10])
        if i < 10:
            add("시간대입출차", f"2024년 7월 {day}일 {h}시대에 올림픽공원으로 들어온 차는 몇 대야?", ["15138735"], [money(ent)], "입출차 집계(입차)")
        else:
            add("시간대입출차", f"2024년 7월 {day}일 {h}시대에 올림픽공원에서 나간 차는 몇 대야?", ["15138735"], [money(ex)], "입출차 집계(출차)")
    # 4) 2025년 시간별 연계 데이터 15개(평균 방문객 10, 최고 기온 날짜 5)
    pairs = q("SELECT substr(obs_date,6,2), obs_hour, AVG(visitors) FROM t_15164822 GROUP BY 1,2 HAVING COUNT(*) >= 15")
    for mm, h, avg in rng.sample(pairs, 10):
        a = float(avg)
        add("연계시간별", f"2025년 {int(mm)}월 올림픽공원 {h}시 평균 방문객은 몇 명이야?", ["15164822"], [[f"{int(a):,}", str(int(a)), f"{round(a):,}", str(round(a))]], "연계 데이터(평균)")
    for mm in rng.sample(range(1, 13), 5):
        d = q("SELECT obs_date FROM t_15164822 WHERE obs_date LIKE ? ORDER BY temp_c DESC, obs_date LIMIT 1", f"2025-{mm:02d}-%")[0][0]
        add("연계기온", f"2025년 {mm}월 중 올림픽공원 기온이 가장 높았던 날은 며칠이야?", ["15164822"], [[d, f"{mm}월 {int(d[8:])}일"]], "연계 데이터(최고 기온 날)")
    # 5) 혼잡도 10개: 그 달의 만차 기록 수(기록이 있는 달만)
    months = [r[0] for r in q("SELECT DISTINCT substr(reg_date,1,7) FROM t_15164156")]
    for ym in rng.sample(months, 10):
        n = q("SELECT COUNT(*) FROM t_15164156 WHERE reg_date LIKE ? AND congestion='만차'", f"{ym}-%")[0][0]
        y, m = int(ym[:4]), int(ym[5:])
        add("혼잡도", f"{y}년 {m}월 주차장 혼잡도 기록 중 만차는 모두 몇 번이야?", ["15164156"], [[f"{n}번", f"{n}건", f"{n}회", str(n)]] if n else [["0", "없"]], "혼잡도 정보(만차 수)")
    # 6) 보도자료 10개: 제목 앞부분으로 배포일 묻기(같은 제목이 여러 번이면 건너뛴다)
    titles = q("SELECT release_date, title FROM t_15137824 WHERE length(title) >= 14")
    counts: dict[str, int] = {}
    for _, t in titles:
        counts[t[:10]] = counts.get(t[:10], 0) + 1
    unique = [(d, t) for d, t in titles if counts[t[:10]] == 1]
    for d, t in rng.sample(unique, 10):
        add("보도자료", f"보도자료 중에 '{t[:10]}'로 시작하는 자료는 언제 배포됐어?", ["15137824"], [[d, f"{int(d[:4])}년 {int(d[5:7])}월 {int(d[8:])}일"]], "보도자료배포현황(배포일)")
    # 7) 모른다가 맞는 15개: 자료 범위 밖
    for _ in range(5):
        y, m = rng.choice([2018, 2019, 2020, 2021, 2022]), rng.randint(1, 12)
        add("범위밖", f"{y}년 {m}월 올림픽공원 월별 주차 대수는 몇 대야?", [], [], "월별 주차는 2023년부터 있다", UNKNOWN_STATUS)
    for _ in range(5):
        y, m = rng.choice([2015, 2016, 2017, 2018, 2019, 2020]), rng.randint(1, 12)
        add("범위밖", f"{y}년 {m}월 테니스장 월회원 이용자는 몇 명이야?", [], [], "테니스장 자료는 2021년부터 있다", UNKNOWN_STATUS)
    for _ in range(5):
        d, h = rng.randint(1, 28), rng.randint(0, 23)
        add("범위밖", f"2025년 7월 {d}일 {h}시대에 올림픽공원으로 들어온 차는 몇 대야?", [], [], "시간대별 입출차는 2024년 7월만 있다", UNKNOWN_STATUS)
    return out


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="무작위 시험 문항 생성")
    parser.add_argument("--seed", type=int, default=SEED, help="씨앗값(기본: 시험용 C 세트와 같은 값)")
    parser.add_argument("--out", type=Path, default=OUT, help="저장할 파일(기본 파일은 봉인된 C 세트라 덮어쓰지 않는다)")
    args = parser.parse_args()
    if args.out.resolve() == OUT.resolve() and args.seed != SEED:
        raise SystemExit("다른 씨앗값은 봉인된 C 세트 파일에 저장하지 않습니다. --out으로 다른 파일을 정하세요.")
    con = sqlite3.connect(ro_uri(DB_PATH), uri=True)
    try:
        rows = build(con, args.seed)
    finally:
        con.close()
    args.out.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
    print(f"{len(rows)}문항(씨앗값 {args.seed}) -> {args.out.name}")


if __name__ == "__main__":
    main()
