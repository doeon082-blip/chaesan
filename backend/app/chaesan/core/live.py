"""실시간 주차현황 질문 판정과 답 문장(코드만 쓴다, AI 없음).

왜 AI 없이: 값이 하나뿐이고 지금 값을 그대로 전하는 질문이라, AI가 끼면 숫자를 바꿀 위험과 비용만 늘어난다.
어떤 질문이 이 경로로 오는지는 좁게 잡는다('지금, 현재, 실시간' + 주차 + 수량이나 혼잡을 묻는 말). 과거 연도나 월이 든 질문,
'지금까지', 미래('내일')는 보내지 않아서 기존 질문의 답이 바뀌지 않는다.
"""

from __future__ import annotations

import re
from typing import Final

_NOW: Final = re.compile(r"(?:지금|현재|실시간|방금|이 시각)(?!\s*까지)")
# '오늘 주차해도 돼?'처럼 가능 여부를 묻는 말은 '오늘'도 지금으로 읽는다(자리, 가능, 해도 같은 말이 함께 있을 때만)
_TODAY_CAN: Final = re.compile(r"오늘.*(?:주차\s*(?:해도|가능|할\s*수|돼|되나|될까)|자리|여유|빌까|빈\s*곳)")
_PARKING: Final = re.compile(r"주차")
_ASK: Final = re.compile(r"몇\s*대|대수|얼마|많|붐비|붐벼|혼잡|꽉|가득|만차|현황|상황|차\s*있")
# 시간 말이 없어도 '주차 가능해?'는 지금 자리를 묻는 말로 읽는다(다른 뜻일 수 있는 말은 뺀다)
_CAN: Final = re.compile(r"주차\s*(?:해도|가능|할\s*수|돼|되나|될까)|주차장?\s*자리|주차\s*여유|빈\s*자리")
_CROWD: Final = re.compile(r"붐벼|붐비|붐빌|혼잡|꽉\s*찼|한산|사람\s*많|차\s*많")
_NOT_CAN: Final = re.compile(
    r"기록|몇\s*번|몇\s*건|횟수|적이|있었|통계|평균|가장|언제|몇\s*월|요금|무료|할인|규정|방법|시간|면제|예약|제한|금지|위반"
)
_NOT_NOW: Final = re.compile(r"(?:19|20)\d{2}\s*년|\d{1,2}\s*월|내일|모레|다음|작년|지난|어제|올해|내년|예측")

MSG_LIVE_DOWN: Final = "지금은 실시간 주차현황을 불러오지 못했어요. 잠시 뒤에 다시 물어봐 주세요."
SOURCE_ID: Final = "15168686"
SOURCE_NAME: Final = "올림픽공원 실시간 주차현황 (한국체육산업개발 공개 API)"
SOURCE_URL: Final = "https://www.data.go.kr/data/15168686/openapi.do"


def is_live_parking_question(text: str) -> bool:
    """지금 주차 대수나 혼잡을 묻는 질문인가. 과거나 미래 표현이 있으면 아니다."""
    if _NOT_NOW.search(text) or not _PARKING.search(text):
        return False
    if (_CAN.search(text) or _CROWD.search(text)) and not _NOT_CAN.search(text):
        return True  # 시간 말이 없는 '주차 가능해?'는 지금 자리를 묻는 말
    return bool(
        (_NOW.search(text) and _ASK.search(text))
        or _TODAY_CAN.search(text)
        or (_NOW.search(text) and re.search(r"해도|가능|자리|여유|돼\??$", text))
    )


def live_parking_answer(parked: int, hhmm: str) -> str:
    """공개 API 값을 그대로 전하는 문장. 혼잡 여부는 판단하지 않는다(기준이 되는 자료가 없다)."""
    return (
        f"{hhmm} 기준 올림픽공원 주차 대수는 {parked:,}대예요(동2문, 남2문, 북2문 구역 합계). "
        "붐비는 정도나 주차할 수 있는지는 판단하지 않았어요(전체 주차 면 수를 알려 주는 자료가 없어요). "
        "장기 주차는 출차 기록이 없어서 실제와 다를 수 있어요."
    )
