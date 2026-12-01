"""인사·도움말·자기소개 응답. AI를 부르지 않고 코드가 바로 답한다.

왜: '안녕', '너 뭐 할 수 있어?' 같은 말은 데이터 질문이 아니어서 지금까지 "근거를 찾지 못했어요"라는 차가운 답이 나갔다.
심사자나 처음 온 시민이 가장 먼저 쳐 볼 만한 말이라, 채산이 무엇을 하는지와 물어볼 수 있는 질문을 알려 준다.

원칙
- 질문 **전체**가 인사·도움말·자기소개일 때만 반응한다(띄어쓰기·기호를 뺀 글에 전체 일치). 데이터 질문 속에 '도와줘'나 '사용법'이
  들어 있다고 가로채지 않는다.
- 이 답은 '데이터 답변'이 아니라 '안내'다(status="info"): 자료를 근거로 한 척하지 않고, 출처 목록도 붙이지 않는다.
- 본문의 예시 질문은 화면의 예시 파일(frontend/data/examples.json)에 있는 것과 같아야 한다(테스트가 비교).
"""

from __future__ import annotations

import re
from typing import Final, Literal

type Kind = Literal["greeting", "help", "about"]

_SQUASH: Final = re.compile(r"[^0-9a-z가-힣ㄱ-ㅎ]+")  # 소문자로 바꾼 뒤 한글·영문·숫자만 남긴다

_GREETING: Final = re.compile(
    r"(안녕(하세요|하십니까|하시오)?|하이|헬로|hello|hi|hey|ㅎㅇ|반가워(요)?|반갑습니다|처음뵙겠습니다)(채산(아|이야|님)?)?"
)
_SUBJECT: Final = r"(너|넌|너는|채산(이|은|는|아)?|여기(서)?|이서비스(는|에서)?)?"
_HELP: Final = re.compile(
    _SUBJECT + r"(도움말|사용법|사용방법|어떻게(쓰|사용|써|이용)\w{0,6}"
    r"|(뭐|뭘|무엇을|무슨)(를)?(할수|해줄수|도와줄수|물어|질문)\w{0,8}"
    r"|(어떤|무슨)질문\w{0,8}|(어떤|무슨)(도움|기능)\w{0,10}|도와줘(요)?|도움이필요\w{0,6})"
)
_ABOUT: Final = re.compile(
    r"(너|넌|너는|채산(이|은|는)?|당신(은)?)(누구|뭐|뭐하는|무엇)\w{0,6}"
    r"|(너|넌|너는|채산(이|은|는)?)?(누구고|누구이고|누군데)"
    r"((어떤|무슨)(도움|일|기능)|(뭘|뭐|무엇을)(도와|할|해))\w{0,10}"  # '누구고 어떤 도움을 줄 수 있어?'
    r"|자기소개\w{0,4}|소개\w{0,2}해(줘|주세요|봐)"
)

INTRO: Final = (
    "채산은 한국체육산업개발이 공공데이터포털에 개방한 데이터와 누리집 공개 기록을 근거로, "
    "출처와 함께 답하는 비공식 안내 서비스예요."
)
GREETING: Final = (
    "안녕하세요, 채산이에요. 한국체육산업개발의 개방 데이터와 공개 기록으로 출처와 함께 답해 드리는 "
    "비공식 안내 서비스예요. 궁금한 것을 편하게 물어보세요."
)
EXAMPLES: Final[tuple[tuple[str, str], ...]] = (
    ("역사", "한체산은 언제 설립됐어?"),
    ("시설 이용", "올림픽공원에서 반려견과 함께 입장할 수 있어요?"),
    ("소식", "올림픽공원 새 소식을 알려줘"),
    ("기관 정보", "한체산 사전정보공표 자료는 모두 몇 건이야?"),
    ("데이터", "올림픽공원 주차장에서 2024년 7월 시간대별 입차 합계는?"),
)


FOREIGN_NOTICE: Final = (
    "지금은 한국어로 쓴 질문에만 정확히 답할 수 있어요. 한국어로 다시 물어봐 주세요. "
    "(Chaesan currently answers questions written in Korean only. Please ask in Korean.)"
)
_MIN_LETTERS: Final = 3  # 글자(문자)가 이보다 적으면(숫자·기호·이모지뿐) 언어를 판단하지 않는다
_KOREAN_SHARE: Final = 0.2  # 글자 중 한글(자모 포함)이 이 비율보다 적으면 한국어 질문이 아니라고 본다


def is_foreign(text: str) -> bool:
    """질문이 한국어가 아닌가(영어·일본어·중국어 등). 글자의 20% 이상이 한글인 질문(KSPO 올림픽공원 주차)은 한국어로 본다.
    왜: 후보 선정·오타 보정·검색이 한국어 낱말 기준이라 다른 언어는 엉뚱한 답이 날 수 있다(측정 전이라 안내만 한다)."""
    letters = [c for c in text if c.isalpha()]
    if len(letters) < _MIN_LETTERS:
        return False
    # 한글 음절, 호환 자모(ㅋ), U+1100대 자모를 모두 한국어로 센다(입력을 NFKC로 정규화하면 호환 자모가 U+1100대로 바뀐다)
    ranges = (("가", "힣"), ("\u3130", "\u318f"), ("\u1100", "\u11ff"), ("\ua960", "\ua97f"))
    korean = sum(1 for c in letters if any(lo <= c <= hi for lo, hi in ranges))
    return korean / len(letters) < _KOREAN_SHARE


def detect(text: str) -> Kind | None:
    """질문 전체가 인사·도움말·자기소개이면 그 종류, 아니면 None(보통 질문으로 처리)."""
    s = _SQUASH.sub("", text.lower())
    if not s or len(s) > 40:  # 긴 글은 진짜 질문일 가능성이 높다
        return None
    if _GREETING.fullmatch(s):
        return "greeting"
    if _HELP.fullmatch(s):
        return "help"
    if _ABOUT.fullmatch(s):
        return "about"
    return None


def reply(kind: Kind) -> str:
    """종류별 안내 문장. 줄바꿈은 화면이 그대로 보여 준다."""
    lines = [f"{lane}: {question}" for lane, question in EXAMPLES]
    if kind == "greeting":
        return GREETING
    return (
        INTRO + " 이렇게 물어보실 수 있어요.\n" + "\n".join(lines) + "\n자료에 없는 내용은 모른다고 답하고, 답은 틀릴 수 있어요."
    )
