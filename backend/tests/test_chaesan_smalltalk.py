"""인사·도움말·자기소개 응답 테스트: 반응할 말과 반응하지 않을 말을 모두 확인한다(진짜 질문을 가로채면 안 된다)."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.chaesan.core import smalltalk
from app.chaesan.core.catalog import Catalog
from app.chaesan.core.correct import Vocab
from app.chaesan.core.engine import Engine
from app.chaesan.local.app import ASK_PATH, create_app
from tests.test_chaesan_api import UNKNOWN, Clock, FakeLLM, NoDB

EXAMPLES = Path(__file__).resolve().parents[2] / "frontend" / "data" / "examples.json"


POSITIVE = [
    ("안녕", "greeting"),
    ("안녕하세요!", "greeting"),
    ("안 녕 하 세 요", "greeting"),
    ("Hello", "greeting"),
    ("hi~", "greeting"),
    ("ㅎㅇ", "greeting"),
    ("반갑습니다", "greeting"),
    ("안녕 채산아", "greeting"),
    ("도움말", "help"),
    ("사용법", "help"),
    ("너 뭐 할 수 있어?", "help"),
    ("무엇을 할 수 있나요", "help"),
    ("어떤 질문을 할 수 있어요?", "help"),
    ("뭘 물어볼 수 있어", "help"),
    ("도와줘", "help"),
    ("어떻게 써?", "help"),
    ("너 누구야", "about"),
    ("채산이 뭐야", "about"),
    ("넌 뭐니?", "about"),
    ("당신은 누구세요", "about"),
]


@pytest.mark.parametrize(("text", "kind"), POSITIVE)
def test_detects_greetings_help_and_identity(text: str, kind: str) -> None:
    assert smalltalk.detect(text) == kind


NEGATIVE = [
    "한체산이 뭐 하는 곳이야?",  # 기관 질문: 데이터로 답해야 한다
    "올림픽공원 주차장 사용법 알려줘",
    "테니스장 이용 방법이 뭐야",
    "올림픽공원 주차장은 몇 시에 가장 붐벼?",
    "도와줘서 고마워 올림픽공원 야구장은 언제 열어?",
    "안녕하세요 올림픽공원 새 소식 알려줘",
    "너무 궁금한데 한체산은 언제 설립됐어?",
    "",
    "   ",
    "가" * 41,
    "hello " * 10,
]


@pytest.mark.parametrize("text", NEGATIVE)
def test_real_questions_are_not_hijacked(text: str) -> None:
    assert smalltalk.detect(text) is None


def test_replies_introduce_the_service_and_the_five_lanes() -> None:
    for kind in ("help", "about"):
        text = smalltalk.reply(kind)  # type: ignore[arg-type]
        assert "비공식" in text and "틀릴 수 있어요" in text
        for lane, question in smalltalk.EXAMPLES:
            assert f"{lane}: {question}" in text
    assert "비공식" in smalltalk.reply("greeting") and "안녕하세요" in smalltalk.reply("greeting")


def test_help_examples_match_the_example_file_on_the_page() -> None:
    """안내에 적은 예시 질문이 화면의 예시 카드와 같아야 한다(한쪽만 바뀌면 안내가 거짓이 된다)."""
    examples = json.loads(EXAMPLES.read_text(encoding="utf-8"))["examples"]
    page = {e["question"]: e["lane"].replace("·", " ") for e in examples}
    for lane, question in smalltalk.EXAMPLES:
        assert page.get(question) == lane, (lane, question)


def test_engine_answers_with_an_info_card_without_calling_the_llm() -> None:
    llm = FakeLLM(UNKNOWN)
    engine = Engine(db=NoDB(), llm=llm, clock=Clock(), catalog=Catalog({}, {}), vocab=Vocab({}, {}))
    import asyncio

    card = asyncio.run(engine.ask("안녕"))
    assert card.status == "info" and "채산" in card.answer
    assert llm.calls == 0 and not card.sources and not card.documents and not card.evidence_rows
    assert card.meta["llm_calls"] == 0


def test_api_returns_200_info_and_never_charges_the_budget() -> None:
    from app.chaesan.local.limits import DailyBudget

    llm = FakeLLM(UNKNOWN)
    engine = Engine(db=NoDB(), llm=llm, clock=Clock(), catalog=Catalog({}, {}), vocab=Vocab({}, {}))
    budget = DailyBudget(total=0.001, per_ip=0.001)  # AI를 부르면 곧바로 한도가 차는 값
    with TestClient(create_app(engine, rate_limit=False, budget=budget)) as c:
        for _ in range(5):
            r = c.post(ASK_PATH, json={"question": "안녕"})
            assert r.status_code == 200 and r.json()["status"] == "info"
    assert llm.calls == 0


def test_info_answer_has_no_symbols_the_proposal_avoids() -> None:
    text = smalltalk.reply("help")
    assert not re.search(r"[①②③→—·※]", text)


@pytest.mark.parametrize(
    "text",
    [
        "What is Olympic Park?",
        "How many cars parked in July 2024?",
        "オリンピック公園の駐車料金は?",
        "奥林匹克公园停车费多少",
        "Où est le parc olympique ?",
    ],
)
def test_non_korean_questions_are_foreign(text: str) -> None:
    assert smalltalk.is_foreign(text)


@pytest.mark.parametrize(
    "text",
    [
        "올림픽공원 주차 요금 알려줘",
        "KSPO 올림픽공원 주차 알려줘",
        "ㅇㅍㄱㅇ ㅈㅊ ㅇㄱ",
        "12345",
        "🙂🙂🙂",
        "?",
        "ab",
        "2024년 7월 입차 합계 is?",
    ],
)
def test_korean_mixed_digits_emoji_and_tiny_inputs_are_not_foreign(text: str) -> None:
    assert not smalltalk.is_foreign(text)


def test_jamo_only_input_stays_korean_even_after_nfkc_normalization() -> None:
    """엔진은 입력을 NFKC로 정규화한 뒤 판정한다. 호환 자모(ㅋㅋ, ㅇㅍㄱㅇ)가 정규화로 U+1100대 자모가 되어도 한국어로 센다."""
    import unicodedata

    for text in ("ㅋㅋㅋㅋㅋㅋ", "ㅇㅍㄱㅇ ㅈㅊ ㅇㄱ", "ㅎㅇ 주차장"):
        assert not smalltalk.is_foreign(unicodedata.normalize("NFKC", text)), text
    assert smalltalk.is_foreign(unicodedata.normalize("NFKC", "What is Olympic Park?"))
