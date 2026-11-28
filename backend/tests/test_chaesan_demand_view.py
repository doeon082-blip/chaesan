"""기관 담당자용 개방 수요 요약: 키 없으면 없는 길, 틀린 키 거절, 맞는 키만 요약(원문 없음), 읽기 도구의 견고함."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from fastapi.testclient import TestClient

from app.chaesan.local.app import DEMAND_API_PATH, create_app
from app.chaesan.local.demand import read_records

KEY = "k" * 20


def write(path: Path, rows: list[Any]) -> None:
    path.write_text(
        "\n".join(r if isinstance(r, str) else json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8"
    )


def rec(month: str, reason: str, group: str | None, cards: list[str], terms: list[str]) -> dict[str, Any]:
    return {"month": month, "reason": reason, "intent": "data", "group": group, "cards": cards, "terms": terms}


class Eng:
    llm_label = "x"

    def card_name(self, cid: str) -> str | None:
        return "테니스장" if cid == "15133891" else None


def client(path: Path, key: str | None = KEY) -> TestClient:
    return TestClient(create_app(Eng(), rate_limit=False, admin_key=key, demand_path=path))  # type: ignore[arg-type]


def test_path_is_closed_without_a_long_enough_key(tmp_path: Path) -> None:
    write(tmp_path / "d.jsonl", [rec("2026-11", "no_data", "facility_usage", [], ["수영"])])
    for key in (None, "", "short"):
        with client(tmp_path / "d.jsonl", key) as c:
            assert c.get(DEMAND_API_PATH, headers={"x-admin-key": key or "x"}).status_code == 404


def test_wrong_or_missing_key_is_rejected_and_right_key_returns_only_codes(tmp_path: Path) -> None:
    p = tmp_path / "d.jsonl"
    write(
        p, [rec("2026-11", "no_data", "facility_usage", ["15133891"], ["테니스장"]), rec("2026-11", "planned_api", None, [], [])]
    )
    with client(p) as c:
        assert c.get(DEMAND_API_PATH).status_code == 401
        assert c.get(DEMAND_API_PATH, headers={"x-admin-key": "x" * 20}).status_code == 401
        ok = c.get(DEMAND_API_PATH, headers={"x-admin-key": KEY})
    body = ok.json()
    assert ok.status_code == 200 and body["total"] == 2
    assert body["by_reason"] == {"no_data": 1, "planned_api": 1} and body["by_month"] == {"2026-11": 2}
    assert body["by_card"] == {"15133891 테니스장": 1} and body["top_terms"] == [["테니스장", 1]]
    assert KEY not in ok.text and "question" not in ok.text  # 키와 질문 글자는 응답에 없다


def test_reader_skips_broken_lines_and_missing_files(tmp_path: Path) -> None:
    assert read_records(tmp_path / "none.jsonl") == []
    p = tmp_path / "d.jsonl"
    write(p, ["not json", "[]", json.dumps({"x": 1}), rec("2026-11", "no_data", None, [], [])])
    assert [r["month"] for r in read_records(p)] == ["2026-11"]


def test_engine_card_name_comes_from_the_catalog() -> None:
    from app.chaesan.core.catalog import Catalog
    from app.chaesan.core.correct import Vocab
    from app.chaesan.core.engine import Engine

    eng = Engine(
        db=SimpleNamespace(), llm=SimpleNamespace(), clock=SimpleNamespace(), catalog=Catalog({}, {}), vocab=Vocab({}, {})
    )  # type: ignore[arg-type]
    assert eng.card_name("nope") is None
