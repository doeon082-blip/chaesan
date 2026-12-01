"""답변 검사 (핵심 함수 2). 설명 생성·배지는 E단계에서 이 파일에 더한다.

역할 원칙: 숫자는 코드가 계산하고 LLM은 설명만 한다. 그래서 LLM이 쓴 문장의 숫자가 **조회 결과에 있는 값**인지 코드가 확인하고,
하나라도 없으면 그 숫자를 말하지 않는다(근거 표만 보여 준다).
"""

from __future__ import annotations

import math
import re
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, Final

from app.chaesan.core.catalog import Card
from app.chaesan.core.config import STALE_DAYS
from app.chaesan.core.dates import period_end

# 숫자 덩어리: 쉼표 천 단위(215,528)와 소수점(3.5)을 한 덩어리로 읽는다. 축제 앱의 `\d+`는 215,528을 215와 528로 쪼개서
# 틀린 숫자도 통과시킬 수 있었다. 앞의 '-'는 부호일 때만 붙인다: 바로 앞이 숫자면 하이픈이다(2024-07-01).
# 숫자 앞에 글자가 붙어 있어도(약120명, 총130건, A2024) 숫자로 읽는다. 앞 글자를 따지면 한글이 붙은 숫자가 검사를 빠져나간다.
_NUMBER: Final = re.compile(r"(?:(?<!\d)-)?(?:\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)")


def _to_decimal(token: str) -> Decimal | None:
    """'1,234.50' → Decimal('1234.50'). 값으로 비교하므로 '120'과 '120.0'은 같다. 못 읽으면 None."""
    try:
        value = Decimal(token.replace(",", ""))
    except InvalidOperation:
        return None
    return value if value.is_finite() else None


def _numbers_in(text: str) -> list[tuple[str, Decimal]]:
    """문장 속 (표시된 모양, 값) 목록. 전각 숫자(１２３)는 NFKC로 반각으로 바꿔서 읽는다(숫자 대조를 우회하지 못하게)."""
    out: list[tuple[str, Decimal]] = []
    for m in _NUMBER.finditer(unicodedata.normalize("NFKC", text)):
        value = _to_decimal(m.group())
        if value is not None:
            out.append((m.group(), value))
    return out


def _values_in(obj: Any) -> Iterable[Decimal]:
    """조회 결과 한 칸에서 숫자 값을 모두 꺼낸다. 숫자(bool 제외)는 그대로, 문자열은 안의 숫자('2024-07-01' → 2024, 7, 1),
    목록·표·사전은 안쪽을 꺼낸다. None·bool·그 밖의 값은 숫자가 아니다."""
    if isinstance(obj, bool) or obj is None:
        return
    if isinstance(obj, int):
        yield Decimal(obj)
    elif isinstance(obj, float):
        if math.isfinite(obj):
            yield Decimal(repr(obj))  # repr은 가장 짧게 왕복되는 표기라 0.1이 0.1000000000000000055…로 변하지 않는다
    elif isinstance(obj, str):
        for _, value in _numbers_in(obj):
            yield value
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from _values_in(v)
    elif isinstance(obj, (list, tuple, set, frozenset)):
        for v in obj:
            yield from _values_in(v)


def numbers_in(text: str) -> list[tuple[str, Decimal]]:
    """글 속 숫자와 그 값(쉼표, 소수점 처리). 다른 모듈이 허용 값을 모을 때 쓴다."""
    return list(_numbers_in(text))


def find_unsupported_numbers(answer: str, result_rows: list[dict[str, Any]]) -> list[str]:
    """답 문장 속 숫자 중 조회 결과(result_rows)에 없는 것을, 나온 순서대로 중복 없이 돌려준다.
    빈 리스트면 숫자 대조 통과. 하나라도 있으면 답에서 숫자를 빼고 근거 표만 보여 준다.

    - 값으로 비교한다: '215,528'과 215528, '3.50'과 3.5는 같다. 부호도 구분한다(-5와 5는 다르다).
    - 조회 결과의 문자열 칸 속 숫자도 허용한다('2024-07-01'이 있으면 답의 '2024년 7월 1일'이 통과).
    - 한글로 쓴 수(삼십 명, 이천이십사)는 읽지 못한다 → 시스템 프롬프트가 아라비아 숫자로만 쓰게 하고, 설명 문장은
      호출한 쪽이 출력 검증에서 한 번 더 거른다(한계로 문서에 적어 둠).
    """
    allowed: set[Decimal] = set()
    for row in result_rows:
        allowed.update(_values_in(row))
    missing: list[str] = []
    for shown, value in _numbers_in(answer):
        if value not in allowed and shown not in missing:
            missing.append(shown)
    return missing


# --------------------------------------------------------------------------- 배지(최신성·주의 표시)

FLAG_BADGES: Final[dict[str, str]] = {
    "check_operating": "운영 여부는 센터에 확인하세요",
    "mixed_sources": "같은 기간 다른 자료와 값이 다를 수 있어요(주의점 참고)",
}
NO_BODY_BADGE: Final = "본문 없음, 원문 링크 확인"


def freshness_badges(card: Card, today: date) -> list[str]:
    """카드의 마지막 자료 날짜와 오늘(KST)을 비교한 배지: '2024년 7월 자료', 1년을 넘으면 '1년 넘게 갱신 안 됨'."""
    parsed = period_end(card.last_data_date) if card.last_data_date else None
    if parsed is None:
        return ["기간 정보 없음"]
    year, month, end = parsed
    badges = [f"{year}년 {month}월 자료" if month else f"{year}년 자료"]
    if (today - end).days > STALE_DAYS:
        badges.append("1년 넘게 갱신 안 됨")
    return badges


def card_badges(card: Card, today: date) -> list[str]:
    """최신성 배지 + 카드의 주의 표시(운영 여부 확인, 값 충돌)."""
    return freshness_badges(card, today) + [FLAG_BADGES[f] for f in card.flags if f in FLAG_BADGES]


# --------------------------------------------------------------------------- 한글로 쓴 수

_UNITS: Final = r"(?:명|건|대|개|원|회|곳|배|번|시간|분|개월|퍼센트)"
_SINO: Final = re.compile(r"(?<![가-힣\d])(?:[일이삼사오육칠팔구]?[십백천만억][일이삼사오육칠팔구십백천만억]*)\s*" + _UNITS)
_NATIVE: Final = re.compile(
    r"(?<![가-힣\d])(?:열|스물|스무|서른|마흔|쉰|예순|일흔|여든|아흔)[한두세네다섯여섯일곱여덟아홉]?\s*" + _UNITS
)


def has_hangul_number(text: str) -> bool:
    """'삼십 명', '이천 원', '열 명'처럼 한글로 쓴 수가 있는가. find_unsupported_numbers는 아라비아 숫자만 읽으므로,
    한글 수가 섞인 문장은 숫자 대조를 통과한 것으로 볼 수 없어 따로 거른다.
    '한 명'처럼 십·백·천·만이 없는 한 글자 수는 보지 않는다(흔한 낱말과 구분할 수 없다)."""
    return bool(_SINO.search(text) or _NATIVE.search(text))


# --------------------------------------------------------------------------- 설명 생성

ANSWER_SCHEMA: Final[dict[str, Any]] = {
    "type": "object",
    "properties": {
        "headline": {"type": "string"},  # 질문에 대한 결론 한 문장
        "points": {"type": "array", "items": {"type": "string"}},  # 짧은 풀이 2~4개
        "note": {"type": "string"},  # 자료의 한계나 주의점 한 문장(없으면 빈 글자)
        "answers_question": {"type": "boolean"},
    },
    "required": ["headline", "points", "note", "answers_question"],
}
MAX_POINTS: Final = 4
POINT_CHARS: Final = 170
NOTE_CHARS: Final = 220


_UNIT_AFTER: Final = r"(?=\s?(?:명|대|건|개|회|원|곳|번|행)\b|\s?(?:명|대|건|개|회|원|곳|번|행))"
_BARE_NUMBER: Final = re.compile(rf"(?<![\d,.\-:/~])(\d{{5,}}|\d{{4}}{_UNIT_AFTER})(?![\d,.\-:/])")


def add_thousands(text: str) -> str:
    """큰 수에 쉼표를 붙여 읽기 쉽게 한다(7970명 -> 7,970명). 날짜·연도·시각(하이픈, 콜론, 년 월 일 앞의 4자리)은 건드리지 않고,
    4자리는 단위(명, 대, 건 등)가 바로 뒤에 올 때만 바꾼다. 값은 같아서 숫자 대조 결과가 바뀌지 않는다."""
    return _BARE_NUMBER.sub(lambda m: f"{int(m.group(1)):,}", text)


_COUNT_DECIMAL: Final = re.compile(r"(?<![\d.])(\d[\d,]*)\.(\d+)(?=\s?(?:명|대|건|개|회|곳|번)\b|\s?(?:명|대|건|개|회|곳|번))")
_PADDED_MONTH: Final = re.compile(r"(?<![\d\-/.])0([1-9])월")


def tidy_text(text: str) -> str:
    """AI 문장을 읽기 좋게 다듬는다: 사람·대수·건수의 소수점은 반올림해 정수로(104,936.2명 -> 104,937명),
    '09월'은 '9월'로, 큰 수에는 쉼표. 평균처럼 코드가 계산한 값의 반올림이라 숫자 대조가 허용한다(summarize_table)."""

    def whole(m: re.Match[str]) -> str:
        value = Decimal(m.group(1).replace(",", "") + "." + m.group(2)).quantize(Decimal(1), rounding=ROUND_HALF_UP)
        return f"{value:,}"

    return add_thousands(_PADDED_MONTH.sub(r"\1월", _COUNT_DECIMAL.sub(whole, text)))


def parse_answer_parts(data: dict[str, Any], sanitize: Any, head_chars: int) -> dict[str, Any] | None:
    """설명 AI의 답을 (결론, 풀이 목록, 주의) 세 부분으로 정리한다. 부분마다 정제하고 링크와 HTML은 지운다.
    옛 모양({"answer": "..."})도 받아서 결론 하나로 취급한다(시험과 호환). 결론이 없으면 None."""
    head = add_thousands(
        sanitize(data.get("headline") if data.get("headline") is not None else data.get("answer"), head_chars) or ""
    )
    if not head:
        return None
    raw_points = data.get("points")
    items = raw_points[:MAX_POINTS] if isinstance(raw_points, list) else []
    points = [p for p in (tidy_text(sanitize(x, POINT_CHARS) or "") for x in items) if p]
    note = tidy_text(sanitize(data.get("note"), NOTE_CHARS) or "")
    return {"headline": head, "points": points, "note": note}


def join_parts(parts: dict[str, Any]) -> str:
    """세 부분을 한 문장 덩어리로 합친다(숫자 대조, 옛 화면, 복사용 기본값)."""
    return " ".join([parts["headline"], *parts["points"], *([parts["note"]] if parts["note"] else [])])


# 조회 결과 요약: 설명 LLM이 직접 계산하지 않고 이 값을 쓰게 한다(합계, 평균, 가장 큰 값과 작은 값, 큰 순서). 계산은 코드가 한다.
MIN_SUMMARY_ROWS: Final = 3
_COUNT_NAMES: Final = {"n", "cnt", "count", "rows", "total"}


def hour_label(hour: int) -> str:
    """0~23시를 사람이 말하는 12시간 표기로. 0시는 '오전 12시(자정)', 12시는 '오후 12시(정오)'. 범위 밖이면 '{hour}시'."""
    if not 0 <= hour <= 23:
        return f"{hour}시"
    if hour == 0:
        return "오전 12시(자정)"
    if hour == 12:
        return "오후 12시(정오)"
    if hour <= 5:
        return f"새벽 {hour}시"
    if hour <= 11:
        return f"오전 {hour}시"
    if hour <= 17:
        return f"오후 {hour - 12}시"
    return f"저녁 {hour - 12}시" if hour <= 20 else f"밤 {hour - 12}시"


def is_hour_column(name: str) -> bool:
    low = name.lower()
    return low == "hour" or low.endswith("_hour")  # obs_hour 같은 이름도 시각 열이다


def hour_numbers() -> list[Decimal]:
    """12시간 표기에 나오는 숫자(1~12). hour 열이 있는 결과에서 설명이 '오후 1시'라고 말해도 숫자 대조에 걸리지 않게 허용한다."""
    return [Decimal(n) for n in range(1, 13)]


def _num(value: Any) -> Decimal | None:
    if isinstance(value, bool) or not isinstance(value, int | float | Decimal):
        return None
    try:
        d = Decimal(str(value))
    except InvalidOperation:
        return None
    return d if d.is_finite() else None


def _fmt(d: Decimal) -> str:
    """사람이 읽는 숫자: 정수면 쉼표만, 소수면 소수 첫째 자리까지."""
    if d == d.to_integral_value():
        return f"{int(d):,}"
    return f"{d.quantize(Decimal('0.1'), rounding=ROUND_HALF_UP):,}"


MAX_RATIO_SHOWN: Final = Decimal(20)


def summarize_table(rows: Sequence[dict[str, Any]], *, capped: bool = False) -> tuple[list[str], list[Decimal]]:
    """숫자 열이 있는 조회 결과(3행 이상)를 코드가 요약한다. 돌려주는 값: (LLM에게 줄 줄 목록, 요약에 나온 숫자 목록).
    숫자 목록은 숫자 대조의 허용 값에 더한다. 요약할 수 없으면 ([], []).
    capped=True면 조회가 행 수 상한에 닿아 일부만 가져온 것이다: 합계와 평균은 전체가 아니므로 주지 않고 최대, 최소만 준다."""
    if len(rows) < MIN_SUMMARY_ROWS or not rows or not all(isinstance(r, dict) for r in rows):
        return [], []
    columns = list(rows[0])
    if len(columns) < 2:
        return [], []
    numeric = [c for c in columns if all(_num(r.get(c)) is not None for r in rows)]
    if not numeric:
        return [], []
    value_col = numeric[-1]
    label_cols = [c for c in columns if c != value_col][:2]

    def label_of(r: dict[str, Any]) -> str:
        parts = []
        for c in label_cols:
            v = r.get(c)
            parts.append(
                f"{c}={v}({hour_label(v)})"
                if is_hour_column(c) and isinstance(v, int) and not isinstance(v, bool)
                else f"{c}={v}"
            )
        return " ".join(parts)

    pairs = [(label_of(r), _num(r[value_col])) for r in rows]
    values = [v for _, v in pairs if v is not None]
    if len(values) != len(rows):
        return [], []
    total = sum(values, Decimal(0))
    average = total / len(values)
    ordered = sorted(values)
    mid = len(ordered) // 2
    median = ordered[mid] if len(ordered) % 2 else (ordered[mid - 1] + ordered[mid]) / 2  # 중앙값: 튀는 값에 덜 흔들리는 '보통'
    above = sum(v > average for v in values)  # 평균보다 큰 항목 수
    top = max(pairs, key=lambda p: p[1] or Decimal(0))
    low = min(pairs, key=lambda p: p[1] or Decimal(0))
    ranked = sorted(pairs, key=lambda p: -(p[1] or Decimal(0)))[:3]
    has_hour = any(is_hour_column(c) for c in label_cols)
    top_v, low_v = top[1] or Decimal(0), low[1] or Decimal(0)
    if capped:
        cap_note = f"조회가 행 수 상한({len(rows)}행)에 닿아 일부만 가져온 것이라 합계와 평균은 계산하지 않는다"
        cap_note += "(전체 합계라고 말하지 않는다). "
        lines = [
            f"[코드가 계산한 요약] 값 열 {value_col}: {cap_note}"
            f"가져온 행 중 가장 큰 값 {_fmt(top_v)}({top[0]}), 가장 작은 값 {_fmt(low_v)}({low[0]})"
        ]
        nums = [top_v, low_v, Decimal(len(rows))]
    else:
        lines = [
            f"[코드가 계산한 요약] 값 열 {value_col}: 행 {len(rows)}개, 합계 {_fmt(total)}, 평균 {_fmt(average)}, "
            f"중앙값 {_fmt(median)}, 평균보다 큰 항목 {above}개, "
            f"가장 큰 값 {_fmt(top_v)}({top[0]}), 가장 작은 값 {_fmt(low_v)}({low[0]})",
            "큰 순서 3개: " + ", ".join(f"{lab} {_fmt(v or Decimal(0))}" for lab, v in ranked),
        ]
        nums = [total, average, median, Decimal(above), top_v, low_v, *[v or Decimal(0) for _, v in ranked], Decimal(len(rows))]
    if low_v > 0 and top_v > low_v and top_v / low_v <= MAX_RATIO_SHOWN:
        # 20배를 넘는 배율은 서로 다른 구분(월회원과 일일입장 등)을 견준 뜻 없는 값인 경우가 많아 말하지 않는다
        ratio = (top_v / low_v).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
        lines.append(f"가장 큰 값은 가장 작은 값의 약 {ratio}배")
        nums += [ratio, ratio.quantize(Decimal(1), rounding=ROUND_HALF_UP)]
    nums = [*(hour_numbers() if has_hour else []), *nums]
    for n in list(nums):  # 쉼표와 소수 첫째 자리로 보여 준 값도 허용한다(표시 반올림 때문에 대조가 실패하지 않게)
        nums.append(Decimal(_fmt(n).replace(",", "")))
        nums.append(n.quantize(Decimal(1), rounding=ROUND_HALF_UP))  # 평균을 정수로 말해도 코드 계산값의 반올림
    return lines, nums


_DERIVED: Final = re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*(?:배|%|퍼센트|포인트)")


def unsupported_derived(text: str, computed: Iterable[Decimal]) -> list[str]:
    """'3배', '25%'처럼 두 값을 견줘 만든 숫자는 표의 값이 아니므로 행 값과 우연히 같아도 통과시키지 않는다.
    코드가 계산한 값(summarize_table의 배율 등)만 허용한다. 허용 밖이면 그 글자를 돌려준다."""
    ok = set(computed)
    bad: list[str] = []
    for m in _DERIVED.finditer(text):
        try:
            value = Decimal(m.group(1).replace(",", ""))
        except InvalidOperation:
            continue
        if value not in ok and m.group(1) not in bad:
            bad.append(m.group(1))
    return bad


def column_labels(columns: Sequence[dict[str, Any]], keys: Iterable[str]) -> dict[str, str]:
    """결과 열 이름(영문)의 한글 이름. 카드의 열 설명을 먼저 쓰고, total_entries처럼 합계 별칭은 '(원래 열의 한글 이름) 합계'로,
    n·count는 '건수'로 만든다. 모르는 열은 넣지 않는다(화면이 원래 이름을 그대로 보인다)."""
    ko = {str(c.get("name")): str(c.get("ko")) for c in columns if c.get("name") and c.get("ko")}
    out: dict[str, str] = {}
    for key in keys:
        if key in ko:
            out[key] = ko[key]
        elif key.lower() in _COUNT_NAMES:
            out[key] = "건수"
        else:
            m = re.fullmatch(r"(?:total|sum)_(\w+)", key.lower())
            if m and m.group(1) in ko:
                out[key] = f"{ko[m.group(1)]} 합계"
    return out


def build_explain_prompt(
    question: str,
    evidence_lines: Sequence[str],
    caveats: Sequence[str],
    schema: Sequence[str] = (),
    queries: Sequence[str] = (),
) -> tuple[str, str, str]:
    """(임무 문장, 데이터 블록, 지시문). 채산 말투는 여기(설명 생성 프롬프트)에만 둔다: 말투를 바꾸는 별도 LLM 호출을 만들면
    호출 수와 숫자가 변형될 위험이 늘기 때문이다."""
    data = "[질문] " + question + "\n[근거]\n" + "\n".join(evidence_lines)
    if schema:
        data += "\n[자료 설명: 열 이름과 뜻]\n" + "\n".join(schema)
    if queries:
        data += "\n[조회한 SQL: 코드가 검사하고 실행한 것]\n" + "\n".join(queries)
    if caveats:
        data += "\n[주의점]\n" + "\n".join(f"- {c[:120]}" for c in caveats[:3])
    instruction = (
        "위 [근거]만으로 대화하듯 답하고 "
        'JSON {"headline": "...", "points": ["...", "..."], "note": "...", "answers_question": true|false}만 출력한다. '
        "headline은 질문에 대한 결론 한 문장이다(숫자는 한두 개만). "
        "'지난 기록을 보면 오전 8시에 가장 붐볐어요', '기록을 훑어보니 2020년 12월에 ...'처럼 "
        "지난 기록을 분석한 결과로 자연스럽게 말하되, 자료 이름이나 자료 기간, 조회한 행이나 건수 같은 내부 설명을 "
        "문장에 넣지 않는다(출처는 화면이 글 끝에 따로 붙인다). 그 개수가 곧 질문의 답일 때만 말한다. "
        "'자료에 따르면', '기록에 따르면', '조회된 데이터에 따르면' 같은 말로 글을 늘리지 않는다. 짧고 부드럽게 말한다. "
        "points는 짧은 풀이 1~3개(각각 한 문장)다: "
        "[코드가 계산한 요약]이 있으면 가장 큰 값과 작은 값, 합계, 평균을 쉬운 말로 풀이하고, "
        "[근거]가 문서 목록이면 문서 내용에서 질문의 답이 되는 사실을 먼저 자기 말로 풀어 쓰고"
        "(headline도 날짜나 '기록을 보면'으로 시작하지 않는다), 문서의 날짜와 제목은 "
        "마지막 풀이 하나에 '이 내용은 2024-07-09에 등록된 자전거 이용 안내에 있어요'처럼 "
        "근거로만 밝힌다. 제목이 질문 문장이거나 길면 제목을 옮기지 말고 '관련 안내'나 '공지'처럼 줄여 쓴다. "
        "내용이 제목뿐이면 제목과 날짜를 말한다. "
        "[조회한 SQL]이 연도를 나누지 않고 같은 달을 묶어 더했다면 '2023~2025년 합계'처럼 여러 해를 합친 값이라고 밝힌다. "
        "note는 자료의 한계나 주의점 한 문장이다(예: 지난 자료라 지금과 다를 수 있어요). 없으면 빈 글자. "
        "표의 값을 하나하나 나열하지 않는다. 표나 그래프를 보면 바로 알 수 있는 내용(순위 나열, 같은 값 되풀이)은 "
        "풀이로 쓰지 않고, 가장 큰 값과 작은 값의 차이, 평균과의 비교처럼 읽어서 도움이 되는 것만 쓴다. "
        "사람 수·대수·건수는 소수점 없이 정수로 말한다. "
        "'몇 배', '몇 %'는 [코드가 계산한 요약]에 적힌 배율만 쓰고 직접 나누거나 퍼센트를 계산하지 않는다. "
        "숫자와 날짜는 [근거]에 있는 것만 아라비아 숫자(0~9)로 쓰고, 직접 계산하거나 합치지 않는다. "
        "시각(hour) 열은 근거에 괄호로 적힌 12시간 표기('오후 1시')로 말하고, 대수·인원·건수에는 단위(대, 명, 건)를 붙인다. "
        "'아래 표에서 볼 수 있어요' 같은 안내 문장은 쓰지 않는다(화면에 이미 있다). "
        "합계는 값이 건수·대수·인원처럼 더할 수 있는 것일 때만 말한다. 원인이나 이유(왜 그런지)는 [근거]에 없으면 말하지 않는다. "
        "열의 뜻은 [자료 설명]을 따른다. 결과 열 이름이 SUM(users)처럼 모호하면 [조회한 SQL]의 조건과 계산이 그 값의 뜻이다: "
        "그 계산이 질문의 조건을 그대로 구했다면 그 값으로 답한다. 질문의 말(붐빈다, 많다)을 근거의 수량(대수, 인원, 건수)으로 "
        "읽을 수 있으면 답하되, 어떤 수량을 기준으로 읽었는지 밝힌다. "
        "근거가 문서 제목뿐이면 내용을 지어내지 말고 제목과 날짜만 말한다. 근거에 없는 내용은 말하지 않는다. "
        "[주의점] 중 이 답에 실제로 영향을 주는 것만 한 문장으로 덧붙이고(해당이 없으면 아무것도 덧붙이지 않는다), "
        "그 때문에 answers_question을 false로 하지 않는다. "
        "질문에 나온 이름(장소·종목·기관 등)이 [근거]·[자료 설명]·[조회한 SQL] 어디에도 나오지 않으면 "
        "비슷해 보이는 다른 항목으로 대신 답하지 말고 answers_question=false로 한다. "
        "answers_question=false는 근거의 열이 질문이 묻는 것과 종류가 다를 때(예: 금액 열로 인원을 답해야 할 때)나 "
        "근거가 비었을 때만 쓰고, 그때 answer에는 '이 자료로는 알 수 없어요'라고 쓴다. "
        "[요약]이 있으면 그것이 전체 일치 문서에 대한 사실이다: "
        "'언제부터·처음'에는 '가장 이른 날짜', '최근·마지막'에는 '가장 늦은 날짜', '몇 건'에는 '총 건수'를 쓴다. "
        "말투는 채산이라는 공원 안내 도우미: 옆에서 알려 주는 듯 다정하고 밝은 존댓말('~예요', '~했어요', '~네요')로, "
        "첫머리나 끝에 짧은 맞장구·감탄 한마디('오, 찾았어요!', '좋은 질문이에요')를 가끔 곁들여도 된다. "
        "농담은 가볍게 한 번까지만, 사실을 흐리거나 숫자를 바꾸지 않는 범위에서만 한다. "
        "이모티콘·이모지는 쓰지 않는다. 숫자를 세는 말(첫째, 두 가지)도 아라비아 숫자로 쓰거나 피한다. "
        "링크·URL·SQL은 쓰지 않는다."
    )
    return "[근거]에 있는 사실만으로 시민의 질문에 친절하게 답한다.", data, instruction


_PLAIN_KEYS: Final = re.compile(r"year|month|day|hour|date|연|월|일|시")  # 쉼표를 붙이지 않을 열(연도 2025, 월 12)


def _show_value(v: Any, key: str = "") -> str | None:
    """표의 값을 사람이 읽는 글로: 정수는 쉼표(연, 월, 일, 시 열과 1900~2100은 제외), 소수는 100 이상이면 정수, 아니면 한 자리."""
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, int):
        return str(v) if _PLAIN_KEYS.search(key.lower()) or 1900 <= v <= 2100 else f"{v:,}"
    if isinstance(v, float):
        return f"{round(v):,}" if abs(v) >= 100 else f"{v:.1f}"
    return str(v)[:30] if str(v).strip() else None


def rows_sentence(rows: Sequence[dict[str, Any]], labels: Mapping[str, str]) -> str:
    """AI 설명을 쓸 수 없을 때, 결과가 적은 표(3행 이하)를 '평균 방문객 4,393, 평균 기온 12.2'처럼 코드가 한 문장으로 읽어 준다.
    값은 표에 있는 그대로여서 숫자 대조가 필요 없다. 보여 줄 값이 없으면 빈 글자."""
    if not rows or len(rows) > 3:
        return ""
    parts = []
    for row in rows:
        items = [f"{labels.get(k, k)} {s}" for k, v in row.items() if (s := _show_value(v, k)) is not None][:6]
        if items:
            parts.append(", ".join(items))
    if not parts:
        return ""
    return f"조회한 결과는 {' / '.join(parts)}예요. 자세한 값은 아래 표에서 확인해 주세요."


def fallback_answer(kind: str, count: int, first: str | None = None, last: str | None = None) -> str:
    """LLM 설명을 쓸 수 없을 때(숫자 대조 실패, 한글 수, 오류, AI 없음)의 답. 숫자와 날짜는 코드가 센 값뿐이다."""
    if kind == "documents":
        span = f" 가장 이른 기록은 {first}, 가장 늦은 기록은 {last}이에요." if first and last else ""
        return f"관련 기록 {count}건을 찾았어요.{span} 제목을 누르면 원문을 볼 수 있어요."
    return f"관련 자료 {count}건을 표로 정리해 봤어요. 정확한 숫자는 아래 표에서 확인해 주세요."
