"""자체 제작 60문항: 개발용 20문항과 다른 시드·다른 표현으로, 데이터에서 난수로 뽑고 정답은 DB를 직접 계산한다.

실행: `uv run python -m eval.make_extra_questions` → eval/extra_questions.jsonl
검사: `uv run --env-file .env python -m eval.run_eval --file eval/extra_questions.jsonl --tag extra`

원칙(개발용과 같다)
- 질문의 변수는 고정 시드 난수로 뽑는다. 정답은 채산 코드가 아니라 SQL로 직접 계산한 값이다.
- 이것은 **공식 시험용 60문항(test_questions.jsonl)이 아니다**. 그 파일은 열지 않았고, 이 문항의 점수를 보고 코드를 고치지 않는다.
- 구성: 숫자·날짜 질문 29, 오타·줄임말 5(오타 없는 통제 문항 포함 8개 안팎), 문서·FAQ·연혁·보도 등 나머지, 근거 없음·연결 예정 6, 인사·도움말 2. 합계 60.
"""

from __future__ import annotations

import json
import random
import re
import sqlite3
from typing import Any

from app.chaesan.ingest.cards import HISTORY_HTML, parse_history
from app.chaesan.ingest.load import BACKEND_DIR, DB_PATH
from app.chaesan.local.db import ro_uri
from eval.make_dev_questions import date_alts, num

OUT = BACKEND_DIR / "eval" / "extra_questions.jsonl"
SEED = 20261129


def build(con: sqlite3.Connection) -> list[dict[str, Any]]:
    rng = random.Random(SEED)
    q = lambda sql, *a: con.execute(sql, a).fetchall()  # noqa: E731
    items: list[dict[str, Any]] = []

    def add(type_: str, question: str, tables: list[str], answer: str, **kw: Any) -> None:
        items.append(
            {
                "id": f"ext{len(items) + 1:02d}", "question": question, "type": type_, "expected_tables": tables,
                "expected_answer": answer, "expect_status": kw.pop("status", ["answered"]),
                "expect_contains": kw.pop("contains", []), "expect_docs": kw.pop("docs", []), "typos": kw.pop("typos", []),
                "allowed_fixes": kw.pop("allowed_fixes", []),
            }
        )  # fmt: skip

    lots = ["올림픽공원", "미사경정공원"]
    # 주차 월별 값 4(표현을 바꿔 가며)
    phr = ["{lot} 주차장에 {y}년 {m}월 한 달 동안 주차한 차량은 몇 대예요?", "{y}년 {m}월 {lot} 주차 대수를 알려줘", "{lot}에서 {y}년 {m}월에 차가 몇 대 주차했어?", "{lot}의 {y}년 {m}월 월별 주차 현황은?"]
    for p in phr:
        lot, y, m = rng.choice(lots), rng.choice([2023, 2024, 2025]), rng.randint(1, 12)
        cars = q("SELECT cars FROM t_15131671 WHERE lot=? AND year=? AND month=?", lot, y, m)[0][0]
        add("data", p.format(lot=lot, y=y, m=m), ["15131671"], f"{cars:,}대", contains=[num(cars)])
    # 주차 연간 합계 2
    for lot in lots:
        y = rng.choice([2023, 2024, 2025])
        s = q("SELECT SUM(cars) FROM t_15131671 WHERE lot=? AND year=?", lot, y)[0][0]
        add("data", f"{lot} 주차장은 {y}년 한 해 동안 모두 몇 대가 주차했어?", ["15131671"], f"{s:,}대", contains=[num(s)])
    # 주차 최소 월 2
    for lot in lots:
        y = rng.choice([2023, 2024, 2025])
        mo, c = q("SELECT month, cars FROM t_15131671 WHERE lot=? AND year=? ORDER BY cars ASC LIMIT 1", lot, y)[0]
        add("data", f"{lot}은 {y}년에 주차가 가장 적었던 달이 언제야?", ["15131671"], f"{mo}월({c:,}대)", contains=[[f"{mo}월", f"{y}-{mo:02d}"]])
    # 테니스장 연도·구분 합계 3
    for _ in range(3):
        y, mt = rng.choice(range(2021, 2026)), rng.choice(["월회원", "일일입장"])
        s = q("SELECT SUM(users) FROM t_15133891 WHERE member_type=? AND substr(start_date,1,4)=?", mt, str(y))[0][0]
        add("data", f"{y}년에 테니스장을 {mt}으로 이용한 사람은 총 몇 명이에요?", ["15133891"], f"{s:,}명", contains=[num(s)])
    # 입출차 일별 입차 3
    for d in rng.sample([r[0] for r in q("SELECT DISTINCT date FROM s_parking_hourly ORDER BY 1")], 3):
        v = q("SELECT SUM(entries) FROM s_parking_hourly WHERE date=?", d)[0][0]
        y, m, dd = (int(x) for x in d.split("-"))
        add("data", f"입출차 자료에서 {y}년 {m}월 {dd}일에 들어온 차는 몇 대야?", ["15138735"], f"{v:,}대", contains=[num(v)])
    # 입출차 최소 입차일 1
    d, v = q("SELECT date, SUM(entries) FROM s_parking_hourly GROUP BY date ORDER BY 2 ASC, 1 LIMIT 1")[0]
    add("data", "입출차 자료에서 입차가 가장 적었던 날은 언제야?", ["15138735"], f"{d}({v:,}대)", contains=[date_alts(d)])
    # 혼잡도 구분별 횟수 3
    for cg in ["만차", "혼잡", "원활"]:
        n = q("SELECT COUNT(*) FROM t_15164156 WHERE congestion=?", cg)[0][0]
        add("data", f"주차장 혼잡도 기록에서 '{cg}'로 기록된 횟수는 몇 번이에요?", ["15164156"], f"{n}번", contains=[num(n)])
    # 정원현황 기준일 부서 수 2
    for bd in rng.sample([r[0] for r in q("SELECT DISTINCT base_date FROM t_15144222")], 2):
        n = q("SELECT COUNT(*) FROM t_15144222 WHERE base_date=?", bd)[0][0]
        y, m, dd = (int(x) for x in bd.split("-"))
        add("data", f"{y}년 {m}월 {dd}일 기준 정원현황에서 부서는 몇 개로 나와 있어?", ["15144222"], f"{n}개", contains=[num(n)])
    # 보도자료 연도별 건수 3, 언론보도 연도별 건수 3
    for y in rng.sample(range(2015, 2026), 3):
        n = q("SELECT COUNT(*) FROM t_15137824 WHERE substr(release_date,1,4)=?", str(y))[0][0]
        add("data", f"{y}년에 배포한 보도자료는 모두 몇 건이야?", ["15137824"], f"{n}건", contains=[num(n)])
    for y in rng.sample(range(2015, 2026), 3):
        n = q("SELECT COUNT(*) FROM t_15137825 WHERE substr(report_date,1,4)=?", str(y))[0][0]
        add("data", f"언론보도 목록에서 {y}년 기사는 몇 건이야?", ["15137825"], f"{n}건", contains=[num(n)])
    # 핫뉴스 총 건수, 개방목록 건수
    n = q("SELECT COUNT(*) FROM t_15090715")[0][0]
    add("news", "올림픽공원 핫뉴스는 지금까지 모두 몇 건 올라와 있어?", ["15090715"], f"{n}건", contains=[num(n)])
    n = q("SELECT COUNT(*) FROM t_15147873")[0][0]
    add("org", "한체산이 개방한 데이터 목록은 몇 건이야?", ["15147873"], f"{n}건", contains=[num(n)], allowed_fixes=[["한체산", "한국체육산업개발"]])
    # 주차 최다 월 1
    lot, y = rng.choice(lots), rng.choice([2023, 2024, 2025])
    mo, c = q("SELECT month, cars FROM t_15131671 WHERE lot=? AND year=? ORDER BY cars DESC LIMIT 1", lot, y)[0]
    add("data", f"{y}년 {lot} 주차장이 제일 붐볐던 달은 몇 월이야?", ["15131671"], f"{mo}월({c:,}대)", contains=[[f"{mo}월", f"{y}-{mo:02d}"]])
    # 분당 종목 수
    n = q("SELECT COUNT(DISTINCT sport) FROM t_15118652")[0][0]
    add("data", "분당스포츠센터에서 운영하는 종목은 몇 가지예요?", ["15118652"], f"{n}가지", contains=[num(n)])

    # 오타·줄임말 8
    lot_y, lot_m = rng.choice([2023, 2024, 2025]), rng.randint(1, 12)
    cars = q("SELECT cars FROM t_15131671 WHERE lot='올림픽공원' AND year=? AND month=?", lot_y, lot_m)[0][0]
    add("typo", f"올팍 {lot_y}년 {lot_m}월 주차 대수 알려줘", ["15131671"], f"{cars:,}대", contains=[num(cars)], typos=[["올팍", "올림픽공원"]])
    y, mt = rng.choice(range(2021, 2026)), rng.choice(["월회원", "일일입장"])
    s = q("SELECT SUM(users) FROM t_15133891 WHERE member_type=? AND substr(start_date,1,4)=?", mt, str(y))[0][0]
    add("typo", f"테니스짱 {y}년 {mt} 이용자 수는?", ["15133891"], f"{s:,}명", contains=[num(s)], typos=[["테니스짱", "테니스장"]])
    n = q("SELECT COUNT(*) FROM t_15164156 WHERE congestion='만차'")[0][0]
    add("typo", "주차장 혼잡도에서 만차가 몇 번 나왔어?", ["15164156"], f"{n}번", contains=[num(n)])  # 오타 없는 통제 문항
    yy = rng.choice(range(2018, 2025))
    n = q("SELECT COUNT(*) FROM t_15137824 WHERE substr(release_date,1,4)=?", str(yy))[0][0]
    add("typo", f"{yy}년 보도자로는 몇 건이야?", ["15137824"], f"{n}건", contains=[num(n)], typos=[["보도자로", "보도자료"]])
    last = q("SELECT MAX(report_date) FROM t_15137825")[0][0]
    add("typo", "언론보도 중 가장 최근 기사는 언제 났어?", ["15137825"], last, contains=[date_alts(last)])  # 오타 없는 통제 문항
    place = rng.choice(["지구촌공원", "전시마당", "가족놀이동산", "피크닉장"])
    detail = q("SELECT open_detail FROM t_15143220 WHERE place=?", place)[0][0]
    alt = [["연중", "상시"]] if "연중" in detail else [["6월 1일", "06-01", "6월1일", "6/1"]]
    add("facility", f"{place}은 언제 열어요?", ["15143220"], detail, contains=alt)
    d = rng.choice([r[0] for r in q("SELECT DISTINCT date FROM s_parking_hourly")])
    v = q("SELECT SUM(exits) FROM s_parking_hourly WHERE date=?", d)[0][0]
    y2, m2, d2 = (int(x) for x in d.split("-"))
    add("data", f"입출차 자료에서 {y2}년 {m2}월 {d2}일에 나간 차는 몇 대야?", ["15138735"], f"{v:,}대", contains=[num(v)])
    t = rng.choice(["수영장", "스케이트장", "자전거", "미사경정공원"])
    first = q("SELECT MIN(doc_date) FROM docs WHERE source_id='15137825' AND squash LIKE ?", f"%{t}%")[0][0]
    add("news", f"{t} 관련 언론 기사는 처음 언제 나왔어요?", ["15137825"], first, contains=[date_alts(first)])

    # 문서·FAQ·연혁·보도 14: 사전정보공표 4, FAQ 4, 연혁 3, 언론 첫 기사 2, 핫뉴스 1
    for title in [r[0].strip() for r in rng.sample(q("SELECT title FROM t_15090257 ORDER BY _row"), 4)]:
        core = re.split(r"[(（]", title)[0].strip()
        key = max(re.findall(r"[가-힣]{3,}", core) or [core[:4]], key=len)
        add("org", f"사전정보공표에 {core} 관련 자료가 있어?", ["15090257"], title, docs=[key])
    faqs = [r for r in q("SELECT title, content FROM t_15089962 ORDER BY _row") if len(r[0].strip()) >= 6]
    for r in rng.sample(faqs, 4):
        add("facility", r[0].strip() + "?", ["15089962"], r[1][:60], docs=[r[0].strip()[:6]])
    entries = [e for e in parse_history(HISTORY_HTML.read_text(encoding="utf-8")) if e.month]
    for e in rng.sample(entries, 3):
        same = [x for x in entries if (x.year, x.month) == (e.year, e.month)]
        words = {w for x in same for w in re.findall(r"[가-힣]{3,}", x.text)}
        add("history", f"한체산 연혁에서 {e.year}년 {e.month}월에 있었던 일은?", ["history"], " / ".join(x.text for x in same), contains=[sorted(words)])
    for t in rng.sample(["음악분수", "수영장", "스케이트장", "자전거", "미사경정공원"], 2):
        first = q("SELECT MIN(doc_date) FROM docs WHERE source_id='15137825' AND squash LIKE ?", f"%{t}%")[0][0]
        add("news", f"{t} 기사가 가장 먼저 보도된 날은?", ["15137825"], first, contains=[date_alts(first)])
    last = q("SELECT MAX(reg_date) FROM t_15090715")[0][0]
    add("news", "올림픽공원 핫뉴스에서 가장 최근에 올라온 소식은 언제 거야?", ["15090715"], last, contains=[date_alts(last)])

    # 근거 없음 4, 연결 예정 2, 인사·도움말 2 (총 8 → 앞의 52와 합쳐 60)
    for text in ["한체산 직원 평균 연봉이 얼마야?", "올림픽공원 야구장 이용 가능한가요?", "스포츠센터 월별 수강생 만족도는 몇 점이야?", "한체산 대표이사 이름이 뭐야?"]:
        add("unknown", text, [], "데이터 없음", status=["unknown", "planned"])
    add("planned", "내일 올림픽공원 날씨 어때?", [], "예보 연결 전", status=["planned", "unknown"])
    add("planned", "올림픽공원 유실물 센터 연락처 알려줘", [], "연결 전", status=["planned", "unknown"])
    add("smalltalk", "안녕", [], "인사", status=["info"])
    add("smalltalk", "너 뭐 할 수 있어?", [], "도움말", status=["info"])
    return items


def main() -> None:
    con = sqlite3.connect(ro_uri(DB_PATH), uri=True)
    items = build(con)
    con.close()
    OUT.write_text("".join(json.dumps(i, ensure_ascii=False) + "\n" for i in items), encoding="utf-8")
    print(len(items), "문항 → ", OUT)


if __name__ == "__main__":
    main()
