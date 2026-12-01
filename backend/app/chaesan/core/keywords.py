"""질문에서 검색어를 코드가 직접 뽑는다(로컬·서비스 공통, 표준 라이브러리만).

왜: 문서 검색의 검색어는 보통 AI가 고르는데, AI는 같은 질문에도 가끔 '답할 수 없음'이라고 판단해(온도 0에서도) 있는 문서를 놓친다.
데이터 이름을 직접 말한 문서형 질문에 한해, AI가 두 번 다 놓치면 이 함수의 검색어로 코드가 한 번 더 찾아본다.
질문 말투(알려줘, 언제, 있어)와 데이터 이름 자체(언론보도, 사전정보공표)는 검색어에서 뺀다: 이름은 출처를 고르는 데 이미 쓰였다.
"""

from __future__ import annotations

import re
from collections.abc import Collection
from typing import Final

_WORD: Final = re.compile(r"[0-9A-Za-z가-힣]+")
MIN_LEN: Final = 2
MAX_TERMS: Final = 4
# 질문의 말투·접속 낱말(내용이 없는 말). 데이터나 장소 이름은 넣지 않는다.
STOP: Final = frozenset(
    {
        "알려줘", "알려주세요", "알려", "언제", "어디", "어디서", "무엇", "무슨", "어떤",
        "어떻게", "얼마", "얼마예요", "얼마에요", "얼마야", "얼마인가요", "얼마나", "몇", "있어", "있나요",
        "있는지", "있을까", "관련", "대한", "기관", "연도", "주요", "올라온", "요약", "요약해", "언제인지", "있는지요",
        "대해", "에서", "처음", "먼저", "가장", "최근", "마지막", "나왔어", "나왔어요",
        "나왔나요", "나온", "자료", "내용", "정보", "모두", "모든", "전체", "목록",
        "여부", "가능", "가능한가요", "되나요", "인가요", "일까", "궁금", "보려면", "찾아줘",
        "보여줘", "기사", "보도", "뉴스", "소식", "언론",
    }
)  # fmt: skip
_JOSA: Final = (
    "에서는",
    "에서",
    "으로",
    "에는",
    "에도",
    "까지",
    "부터",
    "이나",
    "은",
    "는",
    "이",
    "가",
    "을",
    "를",
    "의",
    "에",
    "도",
    "와",
    "과",
    "로",
)


def _strip_josa(word: str) -> str:
    """낱말 끝의 조사를 뗀다(떼고 2글자 이상 남을 때만)."""
    if any(ch.isdigit() for ch in word):  # 2023년도의 '도'처럼 숫자가 낀 낱말의 끝은 조사가 아니다
        return word
    for j in _JOSA:
        if word.endswith(j) and len(word) - len(j) >= MIN_LEN:
            return word[: -len(j)]
    return word


def content_terms(question: str, exclude: Collection[str] = ()) -> list[str]:
    """질문의 내용 낱말(조사 뗀 것) 최대 MAX_TERMS개. exclude는 이미 쓴 데이터 이름 조각(squash 형태 포함 여부로 거른다)."""
    drop = [e for e in exclude if e]
    out: list[str] = []
    for raw in _WORD.findall(question):
        w = _strip_josa(raw)
        if len(w) < MIN_LEN or w in STOP or w in out:
            continue
        if any(
            w == e or (len(e) >= 4 and e in w) for e in drop
        ):  # 이름과 같거나 긴 이름을 품은 낱말만 뺀다(기관 ⊂ 기관장은 남긴다)
            continue
        out.append(w)
    return out[:MAX_TERMS]
