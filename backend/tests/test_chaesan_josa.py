"""조사 고르기 테스트: 받침 유무, ㄹ받침의 '로', 숫자 읽는 소리, 따옴표·문장부호, 알 수 없는 경우의 안전한 표기."""

from __future__ import annotations

import pytest

from app.chaesan.core import josa
from app.chaesan.core.correct import Correction

CASES = [
    ("올림픽공원", "은/는", "은"),
    ("테니스", "은/는", "는"),
    ("한체산", "이/가", "이"),
    ("수영장 이용", "이/가", "이"),
    ("강좌", "을/를", "를"),
    ("보도자료", "을/를", "를"),
    ("정원현황", "과/와", "과"),
    ("올팍", "과/와", "과"),
    ("체육", "과/와", "과"),
    ("공연장", "으로/로", "으로"),
    ("서울", "으로/로", "로"),
    ("한국체육산업개발", "으로/로", "로"),
    ("테니스", "으로/로", "로"),
    ("2024", "은/는", "는"),
    ("7", "으로/로", "로"),
    ("10", "이/가", "이"),
    ("3", "을/를", "을"),
    ("6", "으로/로", "으로"),
    ("8", "으로/로", "로"),
    ("9", "은/는", "는"),
    ("0", "이/가", "이"),
]


@pytest.mark.parametrize(("word", "kind", "expected"), CASES)
def test_particle_follows_the_final_sound(word: str, kind: josa.Kind, expected: str) -> None:
    assert josa.particle(word, kind) == expected


@pytest.mark.parametrize("word", ["'올림픽공원 정보'", '"테니스장"', "올림픽공원)", "올림픽공원.", "올림픽공원 ", "(강좌정보)"])
def test_trailing_quotes_and_punctuation_are_skipped(word: str) -> None:
    assert josa.particle(word, "은/는") in {"은", "는"}
    assert josa.particle("'올림픽공원 정보'", "은/는") == "는"
    assert josa.particle("(강좌정보)", "은/는") == "는" and josa.particle("올림픽공원.", "이/가") == "이"


@pytest.mark.parametrize("word", ["", "   ", "API", "abc", "!!!", "..."])
def test_unknown_sound_falls_back_to_both_forms(word: str) -> None:
    assert josa.particle(word, "은/는") == "은(는)"
    assert josa.particle(word, "으로/로") == "으로(로)"
    assert josa.attach(word, "을/를").endswith("을(를)")


def test_correction_sentences_read_naturally() -> None:
    assert Correction("올팍", "올림픽공원", "abbreviation").describe() == "'올팍'을 '올림픽공원'으로 읽었어요"
    assert Correction("수영징", "수영장", "typo").describe() == "'수영징'을 '수영장'으로 읽었어요"
    assert Correction("한체산", "한국체육산업개발", "abbreviation").describe() == "'한체산'을 '한국체육산업개발'로 읽었어요"
    assert Correction("테니스짱", "테니스장", "typo").describe() == "'테니스짱'을 '테니스장'으로 읽었어요"
    assert "(" not in Correction("가나", "다라", "typo").describe()  # 한글이면 둘 다 적는 표기가 나오지 않는다
