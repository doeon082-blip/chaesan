"""무작위 시험 문항 생성기: 같은 씨앗값이면 같은 문항이 나오고, 정답은 DB에서 나온다(작은 가짜 DB 사용)."""

from __future__ import annotations

import sqlite3

from eval.make_random_questions import build, money


def fake_db() -> sqlite3.Connection:
    con = sqlite3.connect(":memory:")
    con.executescript(
        """
        CREATE TABLE t_15131671 (lot TEXT, year INT, month INT, cars INT);
        CREATE TABLE t_15133891 (member_type TEXT, start_date TEXT, users INT);
        CREATE TABLE s_parking_hourly (date TEXT, hour INT, entries INT, exits INT);
        CREATE TABLE t_15164822 (obs_date TEXT, obs_hour INT, visitors INT, temp_c REAL);
        CREATE TABLE t_15164156 (reg_date TEXT, congestion TEXT);
        CREATE TABLE t_15137824 (release_date TEXT, title TEXT);
        """
    )
    for lot in ("올림픽공원", "미사경정공원"):
        for y in (2023, 2024, 2025):
            for m in range(1, 13):
                con.execute("INSERT INTO t_15131671 VALUES (?,?,?,?)", (lot, y, m, 1000 * y + m))
    for kind in ("월회원", "일일입장"):
        for y in range(2021, 2026):
            for m in range(1, 13):
                con.execute("INSERT INTO t_15133891 VALUES (?,?,?)", (kind, f"{y}-{m:02d}-01", y + m))
    for d in range(1, 29):
        for h in range(24):
            con.execute("INSERT INTO s_parking_hourly VALUES (?,?,?,?)", (f"2024-07-{d:02d}", h, d + h, d * h))
    for mth in range(1, 13):
        for d in range(1, 28):
            for h in range(24):
                con.execute("INSERT INTO t_15164822 VALUES (?,?,?,?)", (f"2025-{mth:02d}-{d:02d}", h, 100 * h + d, d + h / 10))
    for ym in ("2025-03", "2025-04", "2025-05", "2025-06", "2025-07", "2025-08", "2025-09", "2025-10", "2025-11", "2025-12"):
        for i in range(5):
            con.execute("INSERT INTO t_15164156 VALUES (?,?)", (f"{ym}-0{i + 1}", "만차" if i < 2 else "원활"))
    for i in range(30):
        head = "".join(chr(0xAC00 + i * k) for k in (7, 11, 13))  # 앞 글자가 서로 달라 앞 10자가 겹치지 않는다
        con.execute("INSERT INTO t_15137824 VALUES (?,?)", (f"2019-01-{i % 28 + 1:02d}", f"{head}다라마바사아자차 보도자료 제목"))
    return con


def test_same_seed_gives_the_same_questions_and_a_new_seed_gives_new_ones() -> None:
    con = fake_db()
    a, b, c = build(con, 1), build(con, 1), build(con, 2)
    assert a == b and [r["question"] for r in a] != [r["question"] for r in c]
    assert len(a) == 100 and len({r["id"] for r in a}) == 100


def test_answers_come_from_the_database_and_the_mix_is_as_designed() -> None:
    rows = build(fake_db(), 7)
    kinds = [r["type"] for r in rows]
    counts = {k: kinds.count(k) for k in set(kinds)}
    assert counts == {
        "월별주차": 20,
        "테니스장": 15,
        "시간대입출차": 15,
        "연계시간별": 10,
        "연계기온": 5,
        "혼잡도": 10,
        "보도자료": 10,
        "범위밖": 15,
    }
    first = rows[0]
    assert first["question"].endswith("주차 대수는 몇 대야?") and first["expect_contains"][0] == money(
        int(first["expect_contains"][0][1])
    )
    unknown = [r for r in rows if r["type"] == "범위밖"]
    assert all(
        r["expect_contains"] == [] and "answered" not in r["expect_status"] for r in unknown
    )  # 모른다가 정답이고 숫자 정답이 없다
    assert all(r["expect_contains"] for r in rows if r["type"] != "범위밖")  # 나머지는 모두 사실 채점
