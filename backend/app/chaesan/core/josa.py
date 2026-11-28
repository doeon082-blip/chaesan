"""조사 고르기: 받침이 있는지 보고 은/는, 을/를, 이/가, 과/와, 으로/로를 알맞게 붙인다.

왜: 지금까지 "'한체산'을(를) '한국체육산업개발'(으)로 읽었어요"처럼 조사를 둘 다 적어 어색하게 보였다.
화면에 그대로 나가는 문장이라 코드가 받침을 보고 하나만 고른다. 표준 라이브러리만 쓴다.

판단이 서지 않는 경우(영문 이름, 기호만 있는 경우, 빈 글)에는 기존처럼 '은(는)'을 적어 틀린 조사를 단정하지 않는다.
"""

from __future__ import annotations

from typing import Final, Literal

type Kind = Literal["은/는", "을/를", "이/가", "과/와", "으로/로"]

_HANGUL_START: Final = 0xAC00
_HANGUL_END: Final = 0xD7A3
_RIEUL: Final = 8  # 종성 ㄹ의 번호('으로/로'는 ㄹ받침에도 '로')

# 숫자는 읽는 소리 기준: 영(ㅇ) 일(ㄹ) 이 삼(ㅁ) 사 오 육(ㄱ) 칠(ㄹ) 팔(ㄹ) 구 → (받침 있음, ㄹ받침)
_DIGITS: Final[dict[str, tuple[bool, bool]]] = {
    "0": (True, False),
    "1": (True, True),
    "2": (False, False),
    "3": (True, False),
    "4": (False, False),
    "5": (False, False),
    "6": (True, False),
    "7": (True, True),
    "8": (True, True),
    "9": (False, False),
}
_FORMS: Final[dict[str, tuple[str, str]]] = {  # 종류 → (받침 있을 때, 없을 때)
    "은/는": ("은", "는"),
    "을/를": ("을", "를"),
    "이/가": ("이", "가"),
    "과/와": ("과", "와"),
    "으로/로": ("으로", "로"),
}


def _last_sound(word: str) -> tuple[bool, bool] | None:
    """글의 마지막 '소리 나는 글자'의 (받침 있음, ㄹ받침). 끝의 따옴표·괄호·문장부호는 건너뛴다. 알 수 없으면 None."""
    for ch in reversed(word.strip()):
        if _HANGUL_START <= ord(ch) <= _HANGUL_END:
            jong = (ord(ch) - _HANGUL_START) % 28
            return jong != 0, jong == _RIEUL
        if ch in _DIGITS:
            return _DIGITS[ch]
        if ch.isalpha():
            return None  # 영문 등: 읽는 소리를 알 수 없다
        # 그 밖의 문자(따옴표, 괄호, 마침표, 공백 …)는 건너뛰고 앞 글자를 본다
    return None


def particle(word: str, kind: Kind) -> str:
    """word 뒤에 붙일 조사. 알 수 없으면 '은(는)'처럼 둘 다 적은 표기."""
    with_final, without_final = _FORMS[kind]
    sound = _last_sound(word)
    if sound is None:
        return f"{with_final}({without_final})"
    has_final, rieul = sound
    if kind == "으로/로" and rieul:
        return without_final  # ㄹ받침은 '로'
    return with_final if has_final else without_final


def attach(word: str, kind: Kind) -> str:
    """word와 조사를 이어 붙인 글."""
    return word + particle(word, kind)
