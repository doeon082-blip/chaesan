"""채산 답변 엔진 (로컬·서비스 공통, 표준 라이브러리만).

흐름(지시서 E단계):
  질문 정제(인젝션 방어) → 오타 보정 → 기간 해석 → 후보 데이터 선정(코드) → 계획(LLM 1회, JSON)
  → 코드가 검사·실행(SQL 또는 문서 검색) → 설명(LLM 1회) → 숫자·한글 수 대조 → 답변 카드

원칙: 숫자·날짜·판정은 코드가 계산하고 LLM은 계획과 설명만 한다. LLM 호출은 질문당 최대 MAX_LLM_CALLS(3)번이고
이 한도는 코드(_llm_json)가 강제한다. 근거가 없으면 지어내지 않고 "모른다"로 답하며 개방 수요를 기록한다(질문 원문은 저장 안 함).
어떤 입력에도 예외를 밖으로 던지지 않는다: 실패는 status="error"인 카드로 돌려주고 상세는 로그에만 남긴다.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any, Final, Literal

from app.chaesan.core import chat, demand, external, forecast, guard, josa, keywords, live, pattern, smalltalk
from app.chaesan.core.answer import (
    ANSWER_SCHEMA,
    NO_BODY_BADGE,
    build_explain_prompt,
    card_badges,
    column_labels,
    fallback_answer,
    find_unsupported_numbers,
    has_hangul_number,
    hour_label,
    hour_numbers,
    is_hour_column,
    join_parts,
    numbers_in,
    parse_answer_parts,
    rows_sentence,
    summarize_table,
    unsupported_derived,
)
from app.chaesan.core.catalog import Card, Catalog
from app.chaesan.core.config import (
    AGGREGATE_COLUMN_KO,
    ANSWER_MAX_TOKENS,
    DOC_HITS,
    DOC_SOURCES,
    EVIDENCE_ROWS_FOR_LLM,
    MAX_ANSWER_CHARS,
    MAX_LLM_CALLS,
    NOTICE,
    PLAN_MAX_TOKENS,
    SQL_ROW_LIMIT,
)
from app.chaesan.core.correct import Corrector, Vocab
from app.chaesan.core.dates import period_end
from app.chaesan.core.forecast_specs import FORECAST_SPECS
from app.chaesan.core.planner import (
    GENERIC,
    INTENTS,
    PLAN_SCHEMA,
    Candidate,
    Plan,
    PlanError,
    Ranking,
    build_plan_prompt,
    name_terms,
    parse_plan,
    rank_cards,
    schema_lines,
)
from app.chaesan.core.ports import (
    DB,
    LLM,
    Clock,
    DemandSink,
    Holiday,
    HolidaySource,
    LiveSource,
    LLMError,
    MidSource,
    WeatherSource,
)
from app.chaesan.core.search import Hit, SearchResult, boosted_sources, list_docs_in_period, search_docs, squash_text
from app.chaesan.core.sql_guard import SqlRejected, validate_sql
from app.chaesan.core.sql_rules import forbidden_aggregate
from app.chaesan.core.when import Prefer, When, parse_when

logger = logging.getLogger(__name__)

type Status = Literal[
    "answered", "info", "chat", "unknown", "clarify", "blocked", "planned", "error"
]  # info: 인사·도움말 안내(데이터 답변 아님)

MSG_UNKNOWN: Final = (
    "아쉽지만 한체산 개방 데이터에서는 이 질문에 답할 근거를 찾지 못했어요. "
    "그럴듯하게 지어내는 건 제 일이 아니라서, 추측해서 말씀드리지 않을게요."
)
MSG_ERROR: Final = "앗, 지금은 답을 만들지 못했어요. 잠시 뒤에 다시 물어봐 주세요."
MSG_NO_AI: Final = (
    "오늘은 질문이 많이 몰려서 AI가 잠깐 쉬고 있어요. 숫자를 계산하거나 풀어서 설명해야 하는 질문은 "
    "한국 시간 오전 9시 이후에 다시 물어봐 주세요. 기사, 사전정보공표, FAQ, 연혁처럼 "
    "문서를 찾는 질문(날짜 조건이 있는 것 포함)은 "
    "지금도 찾아 드릴 수 있고, 예시 질문도 그대로 볼 수 있어요."
)
HINT_LIMIT: Final = 2  # 모른다고 할 때 권하는 예시 질문 수


def unknown_hints(ranking: Ranking | None) -> list[str]:
    """모른다고 할 때 대신 물어볼 만한 질문(코드가 고름, AI 호출 없음). 질문이 가리킨 데이터 카드의 사람이 확인한 예시 질문을 먼저
    권하고, 가리킨 데이터가 없으면 기본 예시를 권한다. 실제로 답이 나오는 질문이며 화면이 눌러서 묻는 칩으로 보여 준다."""
    picks: list[str] = []
    if ranking is not None and not ranking.fallback:
        for cand in ranking.candidates[:3]:
            if cand.card.example_questions and cand.card.example_questions[0] not in picks:
                picks.append(cand.card.example_questions[0])
    for _, q in smalltalk.EXAMPLES:
        if len(picks) >= HINT_LIMIT:
            break
        if q not in picks:
            picks.append(q)
    return picks[:HINT_LIMIT]


def unknown_text(ranking: Ranking | None) -> str:
    """모른다는 답 문장 + 대신 물어볼 질문(글에도 넣어 둔다: 칩을 못 그리는 환경과 복사한 글에서도 보이게)."""
    return MSG_UNKNOWN + " 대신 이런 질문은 답해 드릴 수 있어요: " + ", ".join(f"'{q}'" for q in unknown_hints(ranking)) + "."


def unknown_card(ranking: Ranking | None, notes: list[str], text: str | None = None) -> AnswerCard:
    """모른다 카드: 문장과 눌러서 물을 수 있는 예시 질문(suggestions)을 함께 준다."""
    return AnswerCard("unknown", text or unknown_text(ranking), corrections=notes, suggestions=unknown_hints(ranking))


NO_AI_BADGE: Final = "AI 없이 찾은 결과"
# 앞뒤 3일, 7개의 월-일을 묶음 변수로 받는다
# 월 단위 자료를 기간 없이 물어도 답이 되는 말(가장 많은 달, 평균, 추이 등)
_SUPERLATIVE: Final = re.compile(
    r"가장|제일|최대|최소|평균|언제|몇\s*월|추이|변화|비교|합계|총|전체|모두|전부|통틀|순위|늘|줄|많|적|높|낮|예측|예상|내년|올해|작년|지난"
)
_QUANTITY: Final = re.compile(r"대수|이용자|이용객|몇\s*(?:명|대)")  # 수량을 묻는 말('얼마'는 요금과 헷갈려 뺀다)
_NOT_QUANTITY: Final = re.compile(r"요금|가격|비용|무료|할인|요율")  # 수량이 아니라 돈, 값을 묻는 말
_MONTHLY_CARDS: Final = frozenset({"15131671", "15133891"})  # 월 단위 기록 자료(월별 주차, 테니스장)
# 이 낱말이 든 질문은 AI의 일반 상식이 아니라 데이터로만 답한다(잡담 모드로 보내지 않는다)
_PLACE_WORDS: Final = ("사람많", "붐비", "붐벼", "혼잡", "한산", "주말", "평일", "주차", "입장", "방문", "이용", "날씨")
_CROWD_Q: Final = re.compile(r"사람|방문객|붐비|붐벼|혼잡|주차")
LLM_CALL_TIMEOUT_S: Final = 30.0  # AI 한 번 호출의 최대 시간(어댑터 제한 22초보다 길게: 어댑터가 먼저 끊는 것이 정상)
MSG_DB_DOWN: Final = "지금은 자료를 불러오지 못했어요. 잠시 뒤에 다시 물어봐 주세요."
CLIMATE_SQL: Final = "SELECT temp_c FROM t_15164822 WHERE temp_c IS NOT NULL AND substr(obs_date, 6, 5) IN (?, ?, ?, ?, ?, ?, ?)"
FORECAST_BADGE: Final = "예측값: 과거 기록으로 계산"
LIVE_BADGE: Final = "공개 API 값: 저장하지 않음"
MSG_FUTURE: Final = (
    "내일이나 모레처럼 앞으로의 날짜는 예보 자료가 있어야 알려 드릴 수 있는데, 아직 연결하지 못했어요. "
    "대신 지난 기록으로는 답해 드릴 수 있어요(연결 예정으로 기록해 둘게요)."
)
MSG_CONFLICT: Final = "말씀하신 날짜와 요일이 서로 달라요. 날짜나 요일을 한 번만 더 확인해 주세요."
_ASC: Final = re.compile(r"언제부터|언제\s*처음|처음|최초|맨\s*처음|가장\s*먼저|첫\s*(?:기사|보도|소식)|제일\s*오래")
_DESC: Final = re.compile(r"최근|요즘|최신|가장\s*늦|마지막|방금|이번에")
FORECAST_GROUPS: Final = frozenset({"parking", "facility_usage", "sports_courses"})  # 미래 날짜는 예보가 필요한 갈래


@dataclass(slots=True)
class AnswerCard:
    status: Status
    answer: str
    evidence_kind: Literal["table", "documents", "none"] = "none"
    evidence_rows: list[dict[str, Any]] = field(default_factory=list)
    documents: list[dict[str, Any]] = field(default_factory=list)
    sources: list[dict[str, Any]] = field(default_factory=list)
    badges: list[str] = field(default_factory=list)
    corrections: list[str] = field(default_factory=list)
    suggestions: list[str] = field(default_factory=list)
    unsupported_numbers: list[str] = field(default_factory=list)
    notice: str = NOTICE
    parts: dict[str, Any] = field(default_factory=dict)  # 긴 답을 보기 좋게 나눈 것: headline(결론), points(풀이), note(주의)
    how: dict[str, Any] = field(default_factory=dict)  # '이 답은 이렇게 만들었어요': 어느 단계를 AI가, 어느 단계를 코드가 했는지
    column_labels: dict[str, str] = field(default_factory=dict)  # 근거 표와 그래프의 열 이름을 한글로 보이기 위한 값
    meta: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class _Budget(RuntimeError):
    """LLM 호출 한도(질문당 3번)를 다 썼다."""


class _NotAnswering(RuntimeError):
    """설명 단계에서 LLM이 '근거가 질문에 직접 답하지 못한다'고 스스로 판단했다(예: 질문과 뜻이 다른 열)."""


class _QueryFailed(RuntimeError):
    """계획의 SQL이 실행에 실패했다(열 이름 오류 등). 상세는 로그에만, 재계획에는 고정 문장만 알려 준다."""


@dataclass(slots=True)
class _Ctx:
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    rows_read: int = 0
    llm_ms: list[int] = field(default_factory=list)  # AI 호출 한 번마다 걸린 시간(밀리초): 느린 응답이 AI 탓인지 가르는 용도
    ai_failed: bool = False  # AI 서버 오류로 코드 전용 경로로 넘어왔는가(하루 한도 초과와 구분한다)
    quota: bool = False  # 그 오류가 사용량 한도(HTTP 429)였는가
    live: bool = False  # 실시간 값으로 답했는가(저장하면 안 되는 답)
    forecast: bool = False  # 코드가 예측한 답인가(화면에서 예측 표시)
    ai_written: bool = False  # 답 문장을 AI가 썼는가(숫자 대조까지 통과한 설명만 True, 대체 문장이면 False)
    no_ai: bool = False  # True면 AI를 부르지 않고 코드로만 답한다(하루 한도 초과·AI 서버 오류 때)
    intent: str = "unknown"
    plan_ok: bool = False
    hangul_number: bool = False
    query_failed: bool = False  # SQL 실행이 실패한 적이 있는가(자료 창고 장애와 잘못된 SQL을 가르는 데 쓴다)


@dataclass(slots=True)
class _Evidence:
    rows: list[dict[str, Any]] = field(default_factory=list)
    hits: list[Hit] = field(default_factory=list)
    cards: list[Card] = field(default_factory=list)
    # 문서 검색 전체에 대한 요약(코드가 센 값): 상위 몇 건이 아니라 일치한 모든 문서 기준
    sql: str | None = None  # 코드가 검사하고 실행한 SQL(설명 LLM이 결과 열의 뜻을 알도록 보여 준다)
    total: int = 0
    first_date: str | None = None
    last_date: str | None = None
    capped: bool = False
    forecast_lines: list[str] = field(default_factory=list)  # 예측 근거를 설명 AI에게 알리는 줄(코드가 만든다)
    fallback_text: str = ""  # AI가 없거나 숫자 대조에 걸렸을 때 쓰는 코드 문장(예측 답용)
    extra_numbers: list[int] = field(default_factory=list)  # 코드가 계산한 값이라 답에 말해도 되는 숫자(검증 오차 등)
    how_extra: dict[str, Any] = field(default_factory=dict)

    @property
    def kind(self) -> Literal["table", "documents", "none"]:
        return "table" if self.rows else "documents" if self.hits else "none"


def _parse_day(text: str | None, *, end: bool) -> date | None:
    if not text:
        return None
    parsed = period_end(text)
    if parsed is None:
        return None
    if end:
        return parsed[2]
    year, month, _ = parsed
    return date(year, month or 1, 1)


def _card_range(card: Card) -> tuple[date, date] | None:
    start, stop = _parse_day(card.period_start, end=False), _parse_day(card.period_end, end=True)
    return (start, stop) if start and stop else None


class Engine:
    def __init__(
        self,
        *,
        db: DB,
        llm: LLM,
        clock: Clock,
        catalog: Catalog,
        vocab: Vocab,
        sink: DemandSink | None = None,
        corrector: Corrector | None = None,
        live_source: LiveSource | None = None,
        holiday_source: HolidaySource | None = None,
        weather_source: WeatherSource | None = None,
        mid_source: MidSource | None = None,
    ) -> None:
        self._live, self._holidays, self._weather = live_source, holiday_source, weather_source
        self._mid = mid_source
        self._db, self._llm, self._clock, self._catalog, self._sink = db, llm, clock, catalog, sink
        self._corrector = corrector or Corrector(vocab)
        self._weights = {c.id: c.weight for c in catalog.cards.values()}
        self._boost_names = {c.id: name_terms(c) for c in catalog.loaded() if c.id in DOC_SOURCES}
        # 질문에 이 낱말이 있으면 기관, 시설에 관한 말이다: 대화 모드로 보내지 않고 근거로만 답하거나 모른다고 한다
        self._domain_terms = frozenset(
            squash_text(t)
            for t in [
                *GENERIC,
                *vocab.abbreviations,
                *vocab.abbreviations.values(),
                *(t for c in catalog.cards.values() for t in name_terms(c)),
            ]
            if len(squash_text(t)) >= 2
        )
        # 개방 수요 기록에 넣어도 되는 낱말: 사전·보호 낱말·데이터 이름뿐(이름·전화번호 같은 개인정보는 여기에 없다)
        self._whitelist = frozenset(
            [*vocab.words, *vocab.known, *vocab.abbreviations, *(t for c in catalog.cards.values() for t in name_terms(c))]
        )

    @property
    def llm_label(self) -> str:
        """어느 LLM으로 답했는지 구분하는 이름(사용 기록용). 어댑터가 label을 주지 않으면 'unknown'."""
        return str(getattr(self._llm, "label", "unknown"))

    # ------------------------------------------------------------------ 공개 진입점

    def card_name(self, card_id: str) -> str | None:
        """데이터 카드 번호의 이름(개방 수요 요약 화면용). 없는 번호면 None."""
        card = self._catalog.cards.get(card_id)
        return card.name if card else None

    def cache_text(self, question: str) -> str | None:
        """답 캐시 키로 쓸 질문(정제·오타 보정을 마친 글). 차단·인사·되묻기는 캐시하지 않으므로 None. AI를 부르지 않는다."""
        try:
            clean = guard.check_user_input(question)
        except guard.InjectionBlocked:
            return None
        if smalltalk.detect(clean) is not None or smalltalk.is_foreign(clean):
            return None
        fixed = self._corrector.correct(clean)
        return None if fixed.needs_confirmation else fixed.text

    async def ask(self, question: str, *, ai: bool = True) -> AnswerCard:
        """ai=False면 AI를 부르지 않는다(하루 한도 초과 때). AI 서버가 오류를 내면 같은 코드 전용 경로로 다시 답한다."""
        started = time.perf_counter()
        ctx = _Ctx(no_ai=not ai)
        try:
            try:
                card = await self._ask(question, ctx)
            except (LLMError, _Budget) as exc:
                if ctx.no_ai:
                    raise
                ctx.no_ai = True  # AI가 안 될 때도 문서형 질문은 코드만으로 찾아 준다
                ctx.quota = bool(
                    getattr(exc, "quota", False)
                )  # AI 서버의 사용량 한도 오류인가(그러면 사용량 안내, 아니면 일반 오류 안내)
                ctx.ai_failed = True
                card = await self._ask(question, ctx)
        except (LLMError, _Budget):
            card = AnswerCard("error", MSG_ERROR)
        except Exception:
            logger.exception("chaesan engine failure")  # 상세는 로그에만. 질문 원문은 기록하지 않는다
            card = AnswerCard("error", MSG_ERROR)
        card.meta = {
            "llm_calls": ctx.calls,
            "input_tokens": ctx.input_tokens,
            "output_tokens": ctx.output_tokens,
            "rows_read": ctx.rows_read,
            "llm_ms": list(ctx.llm_ms),
            "elapsed_ms": round((time.perf_counter() - started) * 1000),
            "intent": ctx.intent,
            "plan_ok": ctx.plan_ok,
            "hangul_number": ctx.hangul_number,
            "no_ai": ctx.no_ai,
            "ai_written": ctx.ai_written,
            "forecast": ctx.forecast,
            "live": ctx.live,
        }
        return card

    # ------------------------------------------------------------------ 본 흐름

    async def _ask(self, question: str, ctx: _Ctx) -> AnswerCard:
        try:
            clean = guard.check_user_input(question)
        except guard.InjectionBlocked:
            return AnswerCard("blocked", guard.BLOCK_MESSAGE)  # LLM을 부르기 전에 끝낸다
        kind = smalltalk.detect(clean)
        if kind is not None:  # 인사·도움말·자기소개: AI를 부르지 않고 안내 카드로 끝낸다(자료를 근거로 한 답이 아니다)
            return AnswerCard("info", smalltalk.reply(kind))
        if chat.is_crisis(clean):  # 자해를 암시하는 말: AI 없이 고정 안내문으로(상담전화 안내)
            return AnswerCard("chat", chat.CRISIS_REPLY)
        if smalltalk.is_foreign(clean):  # 한국어가 아닌 질문: AI를 부르지 않고 한국어로 물어 달라고 안내한다
            return AnswerCard("info", smalltalk.FOREIGN_NOTICE)
        now = await self._clock.now()
        today = now.date()
        fixed = self._corrector.correct(clean)
        notes = [c.describe() for c in fixed.corrections]
        if fixed.needs_confirmation:  # 확신이 중간이면 고치지 않고 되묻는다(LLM 호출 없음)
            asks = [s.describe() for s in fixed.suggestions]
            return AnswerCard("clarify", " ".join(asks), corrections=notes, suggestions=asks)
        q = fixed.text
        if self._live is not None and live.is_live_parking_question(q):
            return await self._live_parking(now, notes, ctx)
        outside = await self._external_answer(q, today, now, notes, ctx)
        if outside is not None:
            return outside
        ranking = rank_cards(q, self._catalog)

        if ranking.planned and not any(c.direct for c in ranking.candidates):
            names = ", ".join(c.name for c in ranking.planned[:2])
            await self._record(now, "planned_api", "unknown", ranking, q, [c.id for c in ranking.planned])
            return AnswerCard(
                "planned",
                f"'{names}'{josa.particle(names, '은/는')} 아직 채산에 연결하지 않은 데이터예요. 연결 예정 목록에 기록해 둘게요.",
                corrections=notes,
            )

        top = ranking.candidates[0].card if ranking.candidates else None
        data_range = _card_range(top) if top else None
        prefer: Prefer = "future" if top is not None and top.group == "events_news" else "past"
        when = parse_when(q, today, data_range, prefer)
        if when is not None and when.conflict:
            return AnswerCard("clarify", MSG_CONFLICT, corrections=notes)
        usual = await self._pattern_answer(q, today, when, notes, ctx)
        if usual is not None:
            return usual
        predicted = await self._forecast_answer(q, today, when, None if ranking.fallback else top, notes, ctx)
        if predicted is not None:
            return predicted
        if when is not None and when.future and top is not None and top.group in FORECAST_GROUPS:
            await self._record(now, "planned_api", "unknown", ranking, q, [])
            return AnswerCard("planned", MSG_FUTURE, corrections=notes)

        if when is not None and when.weekdays and ranking.fallback and _CROWD_Q.search(q):
            usual_wd = await self._weekday_usual(
                q, when, notes, ctx
            )  # 어느 자료인지 안 잡힌 '주말에 사람 많아?'도 평소 값으로 답한다
            if usual_wd is not None:
                ctx.intent, ctx.plan_ok = "data", True
                return usual_wd
        vague = self._vague_monthly(q, when, ranking, top)
        if vague is not None:
            ctx.intent, ctx.plan_ok = "data", True
            computed = await self._vague_computed(q, when, top, notes, ctx)  # 되묻기 전에 코드가 계산한 값부터 준다
            return computed if computed is not None else AnswerCard("clarify", vague, corrections=notes)
        if ctx.no_ai:
            return await self._ask_without_ai(q, today, when, ranking, notes, ctx)
        plan, evidence = await self._plan_and_run(q, today, when, ranking, ctx)
        if plan is None:  # 계획을 두 번 시도했지만 쓸 만한 계획이 없다
            if ctx.query_failed and not await self._db_alive():  # 자료 창고 장애를 '근거 없음'이라고 말하지 않는다
                return AnswerCard("error", MSG_DB_DOWN, corrections=notes)
            return unknown_card(ranking, notes)
        if not plan.answerable or evidence is None or evidence.kind == "none":
            rescued = await self._doc_fallback(q, when, ranking, plan, ctx)  # AI가 놓친 문서를 코드 검색어로 한 번 더 찾는다
            if rescued is not None:
                plan, evidence = rescued
        ctx.intent, ctx.plan_ok = plan.intent, True
        if not plan.answerable:
            squashed = squash_text(q)
            about_domain = any(
                t in squashed for t in (*self._domain_terms, *_PLACE_WORDS)
            )  # 올림픽공원, 한체산 같은 기관 낱말이 든 질문
            offtopic = (
                ranking.fallback and not ranking.planned and not about_domain and not ctx.no_ai
            )  # 데이터를 전혀 가리키지 않는 말
            talk = await self._chat(q, ctx, notes) if offtopic else None  # 잡담은 채산 페르소나로 대답
            if talk is not None:
                return talk
            await self._record(now, "no_data", plan.intent, ranking, q, [])
            return unknown_card(ranking, notes)
        if evidence is None or evidence.kind == "none":
            await self._record(now, "no_evidence", plan.intent, ranking, q, plan.card_ids)
            doc_sources = [i for i in plan.card_ids if i in DOC_SOURCES]
            if doc_sources and when is not None:
                # '최근 소식'의 기간(최근 30일)에 기록이 없다: 없다고만 하지 않고 가장 최근 기록을 보여 준다(정렬은 코드)
                cands = {c.card.id: c.card for c in ranking.candidates}
                listed = await self._doc_list_fallback(q, None, doc_sources, plan, cands, ctx)
                if listed is not None:
                    try:
                        return await self._finish(q, today, None, listed[1], notes, ctx)
                    except _NotAnswering:
                        pass
            latest = await self._latest_outside_window(plan, when, today, ctx)
            return unknown_card(ranking, notes, latest)
        if evidence.kind == "documents" and not self._hits_mention_question(q, evidence, ranking):
            # AI가 고른 문서가 질문의 내용 낱말을 하나도 담지 않았다(예: '안전관련 예산현황'을 물었는데 '예산서'만 찾음).
            # 이대로 설명하면 질문의 이름을 따라 말하는 답이 나올 수 있어, 코드 검색어로 찾은 문서가 있으면 그것으로 바꾼다.
            swapped = await self._doc_fallback(q, when, ranking, plan, ctx)
            if swapped is not None:
                plan, evidence = swapped
        try:
            return await self._finish(q, today, when, evidence, notes, ctx)
        except _NotAnswering:  # 근거가 질문과 맞지 않는다: 억지로 답하지 않고 모른다고 하며 수요로 남긴다
            rescued = await self._doc_fallback(q, when, ranking, plan, ctx) if ctx.calls < MAX_LLM_CALLS else None
            if (
                rescued is not None
            ):  # AI가 고른 근거가 엉뚱했다면, 코드 검색어로 찾은 문서로 설명을 한 번 더 만든다(마지막 AI 호출)
                try:
                    return await self._finish(q, today, when, rescued[1], notes, ctx)
                except _NotAnswering:
                    pass
            await self._record(now, "no_data", plan.intent, ranking, q, plan.card_ids)
            return unknown_card(ranking, notes)

    # ------------------------------------------------------------------ 계획 + 실행(재계획 1회)

    async def _llm_json(
        self,
        ctx: _Ctx,
        parts: tuple[str, str, str],
        schema: dict[str, Any],
        max_tokens: int,
        temperature: float,
        *,
        chat_mode: bool = False,
    ) -> dict[str, Any]:
        if ctx.no_ai or ctx.calls >= MAX_LLM_CALLS:
            raise _Budget
        task, data, instruction = parts
        nonce, canary = guard.new_nonce(), guard.new_canary()
        system = guard.build_system_prompt(task, nonce, canary, chat=chat_mode)
        user = f"{guard.wrap_untrusted(data, nonce)}\n\n{instruction}"
        ctx.calls += 1
        started = time.perf_counter()
        try:
            try:
                res = await asyncio.wait_for(
                    self._llm.chat_json(system, user, schema, max_tokens=max_tokens, temperature=temperature),
                    LLM_CALL_TIMEOUT_S,
                )
            except TimeoutError as exc:  # 어댑터가 시간 제한을 못 지켜도 한 번의 AI 호출이 질문 전체를 붙잡지 않게 한다
                raise LLMError("AI 응답 시간이 초과됐습니다.") from exc
        finally:  # 실패한 호출의 시간도 남긴다(시간 초과가 느린 응답의 흔한 원인이다)
            ctx.llm_ms.append(round((time.perf_counter() - started) * 1000))
        ctx.input_tokens += res.input_tokens
        ctx.output_tokens += res.output_tokens
        return guard.parse_guarded_json(res.text, canary)

    async def _plan_and_run(
        self, q: str, today: date, when: When | None, ranking: Ranking, ctx: _Ctx
    ) -> tuple[Plan | None, _Evidence | None]:
        cands = {c.card.id: c.card for c in ranking.candidates}
        feedback: str | None = None
        direct_names = ", ".join(c.card.name for c in ranking.candidates if c.direct)[:120]
        for attempt in range(2):  # 계획 1회 + 재계획 1회
            parts = build_plan_prompt(q, today, when, ranking.candidates, feedback)
            # 재계획은 온도를 올린다: 온도 0이면 같은 입력에 같은 출력이 나와 거부된 계획을 그대로 되풀이한다(실제 모델에서 관찰)
            temperature = 0.0 if attempt == 0 else 0.4
            try:
                data = await self._llm_json(ctx, parts, PLAN_SCHEMA, PLAN_MAX_TOKENS, temperature)
                plan = parse_plan(data, cands, period_ok=bool(when and when.start and when.end))
                if not plan.answerable:
                    if attempt == 0 and direct_names:
                        # 질문이 데이터 이름을 직접 말했는데 첫 계획이 '답할 수 없음'이면 한 번 더 판단한다.
                        # 온도 0에서도 호출마다 판단이 달라져(같은 질문 8번 중 3번 '모른다') 있는 자료를 놓친다.
                        # 근거 없는 질문(직접 언급 없음)은 다시 묻지 않는다.
                        feedback = f"질문이 직접 가리키는 자료({direct_names})가 후보에 있다. 그 자료로 다시 판단한다"
                        continue
                    return plan, None
                return plan, await self._execute(plan, q, when, cands, ctx)
            except guard.OutputRejected:
                feedback = "JSON 형식이 올바르지 않다"
            except PlanError as exc:
                feedback = str(exc)
            except SqlRejected as exc:
                feedback = f"SQL 검사를 통과하지 못했다({exc})"
            except _QueryFailed:
                ctx.query_failed = True
                feedback = "SQL 실행 오류(후보의 표·열 이름을 그대로 쓴다)"
        return None, None

    async def _execute(self, plan: Plan, q: str, when: When | None, cands: Mapping[str, Card], ctx: _Ctx) -> _Evidence:
        ev = _Evidence()
        used: dict[str, Card] = {}
        if plan.sql:
            allowed = {t for i in plan.card_ids for t in cands[i].tables}
            sql = validate_sql(plan.sql, allowed)  # 실행 직전 검사: 계획 단계의 검사와 별개로 한 번 더
            if when is not None and when.weekdays and any(i in _MONTHLY_CARDS for i in plan.card_ids):
                raise SqlRejected("월 단위 기록이라 요일 조건으로 구할 수 없다. 요일별 값은 이 자료에 없다고 답한다")
            meaning = forbidden_aggregate(sql, q)  # 읽기만 하는 안전한 SQL이어도 뜻이 틀린 집계(상태 값의 합)는 거부한다
            if meaning:
                raise SqlRejected(meaning)
            try:
                res = await self._db.query(sql)
            except Exception as exc:  # DB 오류 종류는 어댑터마다 다르다(sqlite3.Error, D1 오류 …)
                logger.warning("chaesan sql failed: %s", type(exc).__name__)
                raise _QueryFailed from exc
            ctx.rows_read += res.rows_read
            logger.info("chaesan query rows_read=%d rows=%d", res.rows_read, len(res.rows))
            ev.rows = res.rows[:SQL_ROW_LIMIT]
            ev.sql = sql
            words = set(re.findall(r"[a-z0-9_]+", sql.lower()))
            used.update({c.id: c for c in cands.values() if any(t.lower() in words for t in c.tables)})
        sources = [i for i in plan.card_ids if i in DOC_SOURCES]
        period = when is not None and when.start is not None and when.end is not None
        if sources and (plan.search_terms or period):
            order = self._order(q, plan.intent)
            docs: SearchResult | None = None
            if plan.search_terms:
                names = {i: terms for i, terms in self._boost_names.items() if i in sources}
                docs = await search_docs(
                    self._db,
                    plan.search_terms,
                    weights=self._weights,
                    source_ids=sources,
                    boosted=boosted_sources(q, names),
                    start=when.start if when else None,
                    end=when.end if when else None,
                    order=order,
                    limit=DOC_HITS,
                )
                ctx.rows_read += docs.rows_read
            if (docs is None or not docs.hits) and period and when is not None:
                # 검색어가 문서 본문에 없어도(예: '2020년 12월', '연혁') 코드가 해석한 기간만으로 목록을 뽑는다
                docs = await list_docs_in_period(
                    self._db,
                    weights=self._weights,
                    source_ids=sources,
                    start=when.start,
                    end=when.end,
                    order=order,
                    limit=DOC_HITS,
                )
                ctx.rows_read += docs.rows_read
            if docs is not None:
                ev.hits = docs.hits
                ev.total, ev.first_date, ev.last_date, ev.capped = docs.total, docs.first_date, docs.last_date, docs.capped
                used.update({h.source_id: cands[h.source_id] for h in ev.hits if h.source_id in cands})
        ev.cards = list(used.values())
        return ev

    async def _chat(self, q: str, ctx: _Ctx, notes: list[str]) -> AnswerCard | None:
        """데이터와 상관없는 말에 '채산' 페르소나로 대답한다(AI 호출 1번).
        기관 사실을 말했다고 표시했거나 검사에 걸리면 None: 호출한 쪽이 '모른다'로 끝낸다.
        올림픽공원, 한체산 질문은 여기로 오지 않는다(후보 카드가 있으면 근거로만 답한다)."""
        parts = chat.build_chat_prompt(q)
        try:
            data = await self._llm_json(ctx, parts, chat.CHAT_SCHEMA, chat.CHAT_MAX_TOKENS, chat.CHAT_TEMPERATURE, chat_mode=True)
        except (guard.OutputRejected, _Budget):
            return None
        reply = chat.check_reply(data, q, guard.sanitize_output_text)
        if reply is None:
            return None
        ctx.ai_written = True
        return AnswerCard("chat", reply, corrections=notes)  # 이어 물을 질문은 화면의 이어서 물어볼 질문 줄이 보여 준다

    async def _external_answer(self, q: str, today: date, now: datetime, notes: list[str], ctx: _Ctx) -> AnswerCard | None:
        """공휴일과 날씨 질문: 공공데이터포털 값을 코드가 그대로 전한다(AI 없음, 값은 저장하지 않음). 해당 없으면 None."""
        if self._holidays is not None and external.is_holiday_question(q):
            return await self._holiday_card(q, today, notes, ctx)
        if self._weather is not None and external.is_weather_question(q):
            return await self._weather_card(q, today, now, notes, ctx)
        return None

    @staticmethod
    def _external_card(
        text: str, rows: list[dict[str, Any]], labels: dict[str, str], source: dict[str, Any], notes: list[str], ctx: _Ctx
    ) -> AnswerCard:
        ctx.live, ctx.intent, ctx.plan_ok = True, "data", True
        card = AnswerCard(
            "answered", text, "table", rows, sources=[dict(source)], badges=[LIVE_BADGE], corrections=notes, column_labels=labels
        )
        card.how = {"datasets": [source["name"]], "kind": "live", "found": len(rows), "ai_wrote": False, "numbers_ok": True}
        card.how["ai_calls"] = 0
        return card

    async def _holiday_card(self, q: str, today: date, notes: list[str], ctx: _Ctx) -> AnswerCard:
        when = parse_when(q, today, None, "future")  # 연도 없는 '12월'은 앞으로 올 12월
        if when is None or when.start is None or when.end is None:
            start, end = today.replace(day=1), today.replace(day=1)  # 날짜 말이 없으면 이번 달
            end = date(end.year + (end.month == 12), end.month % 12 + 1, 1) - timedelta(days=1)
        elif "올해" in q or "금년" in q:
            start, end = date(today.year, 1, 1), date(today.year, 12, 31)
        else:
            start, end = when.start, when.end
        found: list[Holiday] = []
        cur, last = date(start.year, start.month, 1), date(end.year, end.month, 1)
        for _ in range(12):  # 한 번에 최대 12개월
            if cur > last:
                break
            month = await self._holidays.holidays(cur.year, cur.month) if self._holidays is not None else None
            if month is None:
                ctx.live, ctx.intent, ctx.plan_ok = True, "data", True
                return AnswerCard("info", external.MSG_EXTERNAL_DOWN, corrections=notes)
            found += month
            cur = date(cur.year + (cur.month == 12), cur.month % 12 + 1, 1)
        text = external.holiday_answer(start, end, found)
        rows = [{"date": h.day.isoformat(), "name": h.name} for h in sorted(found, key=lambda h: h.day) if start <= h.day <= end]
        return self._external_card(text, rows, {"date": "날짜", "name": "공휴일 이름"}, external.SOURCE_HOLIDAY, notes, ctx)

    async def _weather_card(self, q: str, today: date, now: datetime, notes: list[str], ctx: _Ctx) -> AnswerCard | None:
        when = parse_when(q, today, None, "future")
        day = today if when is None or when.start is None else when.start
        if when is not None and when.start is not None and when.end is not None and when.end != when.start:
            return await self._weather_days_card(when, today, now, notes, ctx)  # '이번 주말'처럼 며칠을 묻는 경우
        if self._mid is not None and external.mid_days_ok(day, today):
            mid = await self._mid.days(now)
            found = external.mid_summary(day, mid) if mid is not None else None
            if found is None:
                ctx.live, ctx.intent, ctx.plan_ok = True, "data", True
                return AnswerCard("info", external.MSG_EXTERNAL_DOWN, corrections=notes)
            labels = {
                "date": "날짜",
                "temp_min": "최저 기온(도)",
                "temp_max": "최고 기온(도)",
                "rain_chance": "강수확률(%)",
                "sky": "날씨",
            }
            return self._external_card(found[0], list(found[1]), labels, external.SOURCE_MID, notes, ctx)
        if day > today and not external.weather_days_ok(day, today):
            climate = await self._climate_card(day, notes, ctx)  # 예보가 없는 먼 날은 지난해 같은 시기 기온을 참고로 보여 준다
            if climate is not None:
                return climate
        if not external.weather_days_ok(day, today):
            ctx.live, ctx.intent, ctx.plan_ok = True, "data", True
            return AnswerCard(
                "info", "기상청 단기예보는 오늘부터 3일 뒤까지만 있어요. 그 밖의 날씨는 알려 드릴 수 없어요.", corrections=notes
            )
        hours = await self._weather.forecast(now) if self._weather is not None else None
        summary = external.weather_summary(day, hours) if hours is not None else None
        if summary is None:
            ctx.live, ctx.intent, ctx.plan_ok = True, "data", True
            if day == today and hours is not None:  # 밤 11시가 넘으면 발표가 다음 날부터라 오늘 남은 예보가 없다
                return AnswerCard("info", "오늘은 남은 시간대의 예보가 없어요. 내일 날씨를 물어봐 주세요.", corrections=notes)
            return AnswerCard("info", external.MSG_EXTERNAL_DOWN, corrections=notes)
        text, rows = summary
        labels = {"hour": "시각", "rain_chance": "강수확률(%)", "temp": "기온(도)"}
        return self._external_card(text, list(rows), labels, external.SOURCE_WEATHER, notes, ctx)

    async def _weather_days_card(self, when: When, today: date, now: datetime, notes: list[str], ctx: _Ctx) -> AnswerCard | None:
        """며칠을 묻는 날씨 질문(이번 주말 등): 날마다 단기, 중기예보 값을 코드가 잇는다(AI 없음). 7일 넘으면 None."""
        if when.start is None or when.end is None or (when.end - when.start).days > 6:
            return None
        days = [
            when.start + timedelta(days=i)
            for i in range((when.end - when.start).days + 1)
            if not when.weekdays or (when.start + timedelta(days=i)).weekday() in when.weekdays
        ][:4]
        hours = await self._weather.forecast(now) if self._weather is not None else None
        mid = await self._mid.days(now) if self._mid is not None else None
        sentences: list[str] = []
        rows: list[dict[str, Any]] = []
        sources: list[dict[str, Any]] = []
        for d in days:
            if external.weather_days_ok(d, today) and hours is not None:
                got = external.weather_summary(d, hours)
                if got is None:
                    continue
                temps = [h.temp for h in hours if h.day == d and h.temp is not None]
                chance = max((h.rain_chance for h in hours if h.day == d and h.rain_chance is not None), default=None)
                rows.append(
                    {"date": d.isoformat(), "temp_min": min(temps), "temp_max": max(temps), "rain_chance": chance, "sky": None}
                )
                sentences.append(got[0].split(". ")[0] + ".")
                src = external.SOURCE_WEATHER
            elif mid is not None and external.mid_days_ok(d, today):
                got_mid = external.mid_summary(d, mid)
                if got_mid is None:
                    continue
                rows.append(dict(got_mid[1][0]))
                sentences.append(got_mid[0].split(". ")[0] + ".")
                src = external.SOURCE_MID
            else:
                continue
            if src not in sources:
                sources.append(src)
        if not rows:
            return None
        text = (
            " ".join(sentences)
            + " 서울, 송파구 기준 예보라서 올림픽공원의 실제 날씨와 다를 수 있고, 시간이 지나면 바뀔 수 있어요."
        )
        labels = {
            "date": "날짜", "temp_min": "최저 기온(도)", "temp_max": "최고 기온(도)", "rain_chance": "강수확률(%)", "sky": "날씨",
        }  # fmt: skip
        card = self._external_card(text, rows, labels, sources[0], notes, ctx)
        card.sources = [dict(s) for s in sources]
        card.how = {
            "datasets": [s["name"] for s in sources],
            "kind": "live",
            "found": len(rows),
            "ai_wrote": False,
            "numbers_ok": True,
            "ai_calls": 0,
        }
        return card

    async def _climate_card(self, day: date, notes: list[str], ctx: _Ctx) -> AnswerCard | None:
        """예보가 없는 먼 날의 기온 참고: 2025년 같은 시기(앞뒤 3일) 기록을 코드가 센다(AI 없음). 모자라면 None."""
        c = self._catalog.cards.get("15164822")
        if c is None:
            return None
        keys = [(day + timedelta(days=d)).strftime("%m-%d") for d in range(-3, 4)]
        sql = CLIMATE_SQL
        try:
            res = await self._db.query(sql, tuple(keys))  # 고정 SQL, 값은 묶음 변수로만 넣는다
        except Exception as exc:
            logger.warning("chaesan climate query failed: %s", type(exc).__name__)
            return None
        ctx.rows_read += res.rows_read
        temps = [float(r["temp_c"]) for r in res.rows if isinstance(r["temp_c"], int | float)]
        text = pattern.climate_sentence(day, temps)
        if not text:
            return None
        ctx.live, ctx.intent, ctx.plan_ok = True, "data", True
        rows = [{"avg": round(sum(temps) / len(temps)), "min": round(min(temps)), "max": round(max(temps))}]
        card = AnswerCard(
            "answered", text, "table", rows,
            sources=[{"id": c.id, "name": c.name, "period": None, "url": c.portal_url}],
            badges=["지난해 기록 참고: 예보 아님"], corrections=notes,
            column_labels={"avg": "평균 기온(도)", "min": "최저 기온(도)", "max": "최고 기온(도)"},
        )  # fmt: skip
        card.how = {
            "datasets": [c.name],
            "kind": "usual",
            "found": len(temps),
            "ai_wrote": False,
            "numbers_ok": True,
            "ai_calls": 0,
        }
        return card

    async def _live_parking(self, now: datetime, notes: list[str], ctx: _Ctx) -> AnswerCard:
        """지금 주차 대수를 묻는 질문: 공개 API 값을 코드가 그대로 전한다(AI 없음, 값은 저장하지 않는다)."""
        ctx.live, ctx.intent, ctx.plan_ok = True, "data", True
        reading = await self._live.parked_now() if self._live is not None else None
        if reading is None:
            return AnswerCard("info", live.MSG_LIVE_DOWN, corrections=notes)
        hhmm = now.strftime("%H:%M")
        text = live.live_parking_answer(reading.parked, hhmm)
        if self._catalog.cards.get("15164822") is not None:
            obs = await self._load_obs(ctx)
            found = pattern.typical(obs, now.weekday(), now.hour, "parked") if obs else None
            if found is not None:
                text = f"{text} {pattern.reference_sentence(now.weekday(), now.hour, found)}"
        card = AnswerCard(
            "answered",
            text,
            "table",
            [{"checked_at": hhmm, "parked": reading.parked}],
            sources=[{"id": live.SOURCE_ID, "name": live.SOURCE_NAME, "period": None, "url": live.SOURCE_URL}],
            badges=[LIVE_BADGE],
            corrections=notes,
            column_labels={"checked_at": "확인 시각", "parked": "주차 대수"},
        )
        card.how = {
            "datasets": [live.SOURCE_NAME],
            "kind": "live",
            "found": 1,
            "ai_wrote": False,
            "numbers_ok": True,
            "ai_calls": 0,
        }
        return card

    async def _load_obs(self, ctx: _Ctx) -> list[pattern.Obs] | None:
        """연계 데이터의 시간별 기록을 고정 SQL로 읽는다(질문 글자가 들어가지 않는다). 실패하면 None."""
        sql = "SELECT obs_date, obs_hour, parked, visitors, temp_c FROM t_15164822 ORDER BY obs_date, obs_hour"
        try:
            res = await self._db.query(sql)
            obs = [
                pattern.Obs(date.fromisoformat(str(r["obs_date"])), int(r["obs_hour"]), r["parked"], r["visitors"], r["temp_c"])
                for r in res.rows
            ]
        except Exception as exc:
            logger.warning("chaesan pattern query failed: %s", type(exc).__name__)
            return None
        ctx.rows_read += res.rows_read
        return obs

    async def _vague_computed(
        self, q: str, when: When | None, top: Card | None, notes: list[str], ctx: _Ctx
    ) -> AnswerCard | None:
        """막연한 주차 질문에도 기본 값만 주지 않고 코드가 계산한 값을 준다(AI 없음).
        기간이 없으면 최근 달 값, 최근 12개월 평균, 다음 달 예측. 요일을 물으면 2025년 같은 요일의 시간대별 평소 값."""
        if top is None:
            return None
        if when is not None and when.weekdays:
            return await self._weekday_usual(q, when, notes, ctx)
        spec = FORECAST_SPECS.get(top.id)
        if spec is None:
            return None
        name, sql = spec.queries(q)[0]
        try:
            res = await self._db.query(sql)
        except Exception as exc:
            logger.warning("chaesan vague query failed: %s", type(exc).__name__)
            return None
        ctx.rows_read += res.rows_read
        series = sorted(spec.parse(r) for r in res.rows)
        if len(series) < 13:
            return None
        ly, lm, lv = series[-1]
        avg = round(sum(v for _, _, v in series[-12:]) / 12)
        nxt = (ly + (lm == 12), lm % 12 + 1)
        result = forecast.forecast_months(series, [nxt])
        text = (
            f"가장 최근인 {ly}년 {lm}월 {name} {spec.noun}는 {round(lv):,}{spec.unit}였고, "
            f"최근 12개월 평균은 한 달에 {avg:,}{spec.unit}이에요."
        )
        rows: list[dict[str, Any]] = [{"month": f"{ly}-{lm:02d}", "value": round(lv)}]
        if result is not None:
            p = result.points[0]
            note = "" if result.reliable else " 지난 12개월을 맞혀 본 오차가 커서 참고용이에요."
            text += (
                f" 다음 달({p.year}년 {p.month}월)은 약 {p.value:,}{spec.unit}"
                f"(대략 {p.low:,}~{p.high:,}{spec.unit})으로 예측돼요.{note}"
            )
            rows.append({"month": f"{p.year}-{p.month:02d}(예측)", "value": p.value})
        text += " 보고 싶은 달을 알려 주시면 그 달 값을 바로 알려 드려요."
        ctx.live = True  # 질문마다 계산한 값이라 캐시하지 않는다
        card = AnswerCard(
            "answered", text, "table", rows,
            sources=[{"id": top.id, "name": top.name, "period": f"{top.period_start}~{top.period_end}", "url": top.portal_url}],
            badges=["코드가 계산한 값(예측 포함)"], corrections=notes, column_labels={"month": "월", "value": spec.noun},
        )  # fmt: skip
        card.how = {
            "datasets": [top.name],
            "kind": "usual",
            "found": len(rows),
            "ai_wrote": False,
            "numbers_ok": True,
            "ai_calls": 0,
        }
        return card

    async def _weekday_usual(self, q: str, when: When, notes: list[str], ctx: _Ctx) -> AnswerCard | None:
        """요일을 물은 월 단위 자료 질문: 월 단위에는 요일이 없어 2025년 연계 데이터의 같은 요일 평소 값을 보여 준다."""
        c = self._catalog.cards.get("15164822")
        obs = await self._load_obs(ctx) if c is not None else None
        if c is None or obs is None:
            return None
        metric: pattern.Metric = "visitors" if re.search(r"사람|방문|이용객", q) else "parked"
        label, unit = ("올림픽공원 방문객", "명") if metric == "visitors" else ("올림픽공원 주차 대수", "대")
        parts: list[str] = []
        rows: list[dict[str, Any]] = []
        for wd in sorted(when.weekdays or ())[:2]:
            peaks = pattern.peak_hours(obs, wd, metric)
            if peaks:
                top_text = ", ".join(f"{h}시 {t.median:,}{unit}" for h, t in peaks)
                parts.append(f"{'월화수목금토일'[wd]}요일에는 {top_text} 순으로 많은 편이에요.")
                rows += [{"weekday": "월화수목금토일"[wd], "hour": h, "median": t.median} for h, t in peaks]
        if not parts:
            return None
        text = (
            f"{label}{josa.particle(label, '은/는')} "
            + " ".join(parts)
            + " 월 단위 자료에는 요일이 없어서 2025년 시간별 기록으로 계산한 평소 값이고, 행사와 날씨는 반영하지 못해요."
        )
        ctx.live = True
        card = AnswerCard(
            "answered", text, "table", rows,
            sources=[{"id": c.id, "name": c.name, "period": None, "url": c.portal_url}],
            badges=["평소 값: 지난 기록으로 계산, 예보 아님"], corrections=notes,
            column_labels={"weekday": "요일", "hour": "시각", "median": "평소 값(중앙값)"},
        )  # fmt: skip
        card.how = {
            "datasets": [c.name],
            "kind": "usual",
            "found": len(rows),
            "ai_wrote": False,
            "numbers_ok": True,
            "ai_calls": 0,
        }
        return card

    async def _db_alive(self) -> bool:
        """자료 창고가 응답하는지 가볍게 확인한다(SELECT 1)."""
        try:
            await self._db.query("SELECT 1")
        except Exception:
            return False
        return True

    @staticmethod
    def _vague_monthly(q: str, when: When | None, ranking: Any, top: Card | None) -> str | None:
        """월 단위 자료(주차, 테니스장)에 기간 없이 막연하게 묻거나 요일을 묻는 질문은 엉뚱한 총합으로 답하지 않고 되묻는다."""
        if top is None or ranking.fallback or top.id not in _MONTHLY_CARDS:
            return None
        span = f"{top.period_start}부터 {top.period_end}까지" if top.period_start and top.period_end else "기록된 기간"
        if when is not None and when.weekdays:
            return (
                f"이 자료는 월 단위 기록({span})이라 요일별 값은 없어요. "
                f"월을 정해서 물어봐 주세요. 예: '2025년 7월 {top.name}은?'"
            )
        if (
            when is None
            and top.id == "15131671"
            and len(squash_text(q)) <= 14
            and _QUANTITY.search(q)
            and not _NOT_QUANTITY.search(q)
            and not _SUPERLATIVE.search(q)
        ):
            return f"어느 기간이 궁금하세요? 이 자료는 월 단위 기록({span})이에요. 예: '2025년 7월 {top.name}은 얼마였어?'"
        return None

    async def _pattern_answer(self, q: str, today: date, when: When | None, notes: list[str], ctx: _Ctx) -> AnswerCard | None:
        """미래 하루의 방문객, 주차를 '예상'하라는 질문: 2025년 같은 요일, 시간대의 평소 값을 코드가 말한다(예보 아님, AI 없음).
        기록이 모자라거나 하루가 아니면 None으로 원래 흐름(연결 예정 안내)으로 간다."""
        if when is None or when.start is None or when.start != when.end or when.start <= today:
            return None
        if not pattern.is_pattern_question(q) or self._catalog.cards.get("15164822") is None:
            return None
        obs = await self._load_obs(ctx)
        if obs is None:
            return None
        metric: pattern.Metric = "parked" if re.search(r"주차|차량|차\s*가?\s*몇", q) else "visitors"
        label, unit = ("올림픽공원 주차 대수", "대") if metric == "parked" else ("올림픽공원 방문객", "명")
        weekday, hour = when.start.weekday(), pattern.hour_in(q)
        found = pattern.typical(obs, weekday, hour, metric) if hour is not None else None
        peaks = pattern.peak_hours(obs, weekday, metric) if hour is None else []
        text = pattern.pattern_sentence(when.start, label, unit, hour, found, peaks, pattern.leave_one_out_error(obs, metric))
        if not text:
            return None
        rows: list[dict[str, Any]] = (
            [{"hour": hour, "low": found.low, "median": found.median, "high": found.high}]
            if found is not None and hour is not None
            else [{"hour": h, "low": t.low, "median": t.median, "high": t.high} for h, t in peaks]
        )
        c = self._catalog.cards["15164822"]
        ctx.live, ctx.intent, ctx.plan_ok = True, "data", True  # 오늘의 값이 아니라 날짜에 따라 달라지므로 캐시하지 않는다
        card = AnswerCard(
            "answered", text, "table", rows,
            sources=[{"id": c.id, "name": c.name, "period": None, "url": c.portal_url}],
            badges=["평소 값: 지난 기록으로 계산, 예보 아님"], corrections=notes,
            column_labels={"hour": "시각", "low": "아래 사분위", "median": "평소 값(중앙값)", "high": "위 사분위"},
        )  # fmt: skip
        card.how = {
            "datasets": [c.name],
            "kind": "usual",
            "found": len(rows),
            "ai_wrote": False,
            "numbers_ok": True,
            "ai_calls": 0,
        }
        return card

    async def _forecast_answer(
        self, q: str, today: date, when: When | None, top: Card | None, notes: list[str], ctx: _Ctx
    ) -> AnswerCard | None:
        """자료 기록이 끝난 뒤의 달(내년, 다음 달 등)을 묻는 월별 자료 질문이면, 코드가 과거 기록으로 예측하고 설명만 AI가 한다.
        예측할 수 없으면(None) 원래 흐름으로 간다: 요일 조건, 하루 단위, 기록이 짧은 자료, 24개월보다 먼 미래."""
        spec = FORECAST_SPECS.get(top.id) if top is not None else None
        if spec is None or top is None or when is None or when.start is None or when.end is None or when.weekdays:
            return None
        if (when.end - when.start).days < 27:  # 월별 자료라 하루, 한 주는 예측하지 않는다('내일'은 예보가 필요한 질문)
            return None
        targets: list[tuple[int, int]] = []
        cur = date(when.start.year, when.start.month, 1)
        while cur <= when.end and len(targets) < 12:
            targets.append((cur.year, cur.month))
            cur = date(cur.year + (cur.month == 12), cur.month % 12 + 1, 1)
        rows: list[dict[str, Any]] = []
        results: list[tuple[str, forecast.ForecastResult]] = []
        for name, sql in spec.queries(q):
            try:
                res = await self._db.query(sql)  # 고정 SQL(질문 글자가 들어가지 않는다)
            except Exception as exc:
                logger.warning("chaesan forecast query failed: %s", type(exc).__name__)
                return None
            ctx.rows_read += res.rows_read
            series = [spec.parse(r) for r in res.rows]
            if spec.fill_zero and series:
                have = {(yy, mm): v for yy, mm, v in series}
                lo, hi = min(have), max(have)
                filled: list[tuple[int, int, float]] = []
                cy, cm = lo
                while (cy, cm) <= hi:
                    filled.append((cy, cm, have.get((cy, cm), 0.0)))
                    cy, cm = (cy + 1, 1) if cm == 12 else (cy, cm + 1)
                series = filled
            last = max(((y, m) for y, m, _ in series), default=None)
            if last is None or (targets[0][0], targets[0][1]) <= last:
                return None  # 기록이 있는 달이 섞여 있으면 예측이 아니라 기록으로 답한다
            result = forecast.forecast_months(series, targets)
            if result is None:
                return None
            results.append((name, result))
            for p in result.points:
                row: dict[str, Any] = {spec.group_column: name} if spec.group_column else {}
                row.update({"month": f"{p.year}-{p.month:02d}", "low": p.low, "high": p.high, "forecast": p.value})
                rows.append(row)
        if not rows:
            return None
        ev = _Evidence(rows=rows, cards=[top])
        first = results[0][1]
        ev.fallback_text = " ".join(forecast.forecast_sentence(f"{n} {spec.noun}", spec.unit, r) for n, r in results)
        reliable = all(r.reliable for _, r in results)
        ev.forecast_lines = [
            f"[예측] 아래 값은 {spec.history_text}으로 코드가 계산한 예측이며, 실제로 일어난 일이 아니다. "
            "사실처럼 말하지 않고 '예측'이라고 말한다.",
            "[예측] 열 설명: low=낮은 쪽 값, high=높은 쪽 값, forecast=예측 값. "
            "세 통계 모델(작년 같은 달, 계절 평균, 감쇠 추세)의 평균이다.",
            "[예측] 마지막 12개월을 가려 놓고 맞혀 본 평균 오차는 "
            + ", ".join(f"{n} {round(r.mape * 100)}%" for n, r in results)
            + "이다. "
            + ("오차가 작아 참고할 만하다고 말해도 된다." if reliable else "오차가 커서 '참고용'이라고 꼭 말한다."),
            f"[예측] 질문한 기간은 {when.label}이고 {first.last[0]}년 {first.last[1]}월까지의 "
            f"실제 기록 {first.n_history}개월을 썼다.",
        ]
        ev.extra_numbers = [
            forecast.BACKTEST_MONTHS,
            *(round(r.mape * 100) for _, r in results),
            *(r.n_history for _, r in results),
        ]
        ev.how_extra = {
            "kind": "forecast",
            "history_months": first.n_history,
            "mape_percent": round(first.mape * 100),
            "reliable": reliable,
        }
        ctx.intent, ctx.plan_ok = "data", True
        card = await self._finish(q, today, when, ev, notes, ctx)
        card.column_labels = {
            "lot": "장소",
            "member_type": "구분",
            "month": "월",
            "low": "낮은 쪽",
            "high": "높은 쪽",
            "forecast": f"예측 {spec.noun}",
        }
        ctx.forecast = True
        return card

    async def _ask_without_ai(
        self, q: str, today: date, when: When | None, ranking: Ranking, notes: list[str], ctx: _Ctx
    ) -> AnswerCard:
        """AI 없이 답한다. 데이터 이름을 직접 말한 문서형 질문만 코드 검색어로 찾아 문서 목록(과 원문 링크)으로 보여 준다.
        숫자 계산·설명이 필요한 질문은 AI 사용량 안내로 끝낸다: 코드만으로 숫자를 지어내지 않는다."""
        found = await self._doc_fallback(q, when, ranking, Plan("unknown", True, (), "", ()), ctx)
        if found is None:
            if (
                ctx.ai_failed and not ctx.quota
            ):  # 한도 때문이 아닌 AI 서버 오류: 사용량 안내 대신 일반 오류 안내(화면의 다시 시도 단추)
                return AnswerCard("error", MSG_ERROR)
            return AnswerCard("info", MSG_NO_AI, corrections=notes)
        plan, evidence = found
        ctx.intent, ctx.plan_ok = plan.intent, True
        return await self._finish(
            q, today, when, evidence, notes, ctx
        )  # 설명 호출이 막혀 있어 숫자 없는 대체 문장 + 문서 목록이 나간다

    @staticmethod
    def _hits_mention_question(q: str, ev: _Evidence, ranking: Ranking) -> bool:
        """문서 근거 중 하나라도 질문의 내용 낱말(숫자 아닌 것)을 제목·본문에 담았는가. 낱말·직접 지목한 출처가 없으면 True."""
        if not any(c.direct and c.card.id in DOC_SOURCES for c in ranking.candidates):
            return True
        names = [squash_text(t) for c in ranking.candidates if c.direct and c.card.id in DOC_SOURCES for t in name_terms(c.card)]
        words = [
            squash_text(w)
            for w in keywords.content_terms(q, [*names, *(squash_text(g) for g in GENERIC)])
            if not any(ch.isdigit() for ch in w)
        ]
        if not words:
            return True
        return any(w in squash_text(f"{h.title} {h.body or ''}") for h in ev.hits for w in words)

    async def _doc_fallback(
        self, q: str, when: When | None, ranking: Ranking, plan: Plan, ctx: _Ctx
    ) -> tuple[Plan, _Evidence] | None:
        """AI가 '답할 수 없음'(또는 빈 근거)으로 끝냈는데 질문이 문서형 데이터를 직접 가리키면,
        코드가 질문에서 뽑은 검색어로 찾아본다.
        조건: 직접 언급된 문서 출처가 있고, 숫자 아닌 검색어를 모두 맞춘 문서가 있어야 한다.
        AI 호출은 늘지 않는다(설명 1회만 남는다). 조건에 안 맞으면 None: 근거 없는 질문에 억지 답을 만들지 않는다."""
        cands = {c.card.id: c.card for c in ranking.candidates}
        sources = [c.card.id for c in ranking.candidates if c.direct and c.card.id in DOC_SOURCES]
        broad = not sources
        if broad:
            # 데이터 이름이 안 나온 일상 질문('주차 요금은?')도 모든 문서 출처에서 검색어를 모두 맞춘 문서가 있으면 답한다
            sources = [i for i in DOC_SOURCES if i in self._catalog.cards]
            cands = {**{i: self._catalog.cards[i] for i in sources}, **cands}
            if not sources:
                return None
        names = [t for c in ranking.candidates if c.direct and c.card.id in DOC_SOURCES for t in name_terms(c.card)]
        terms = keywords.content_terms(q, [squash_text(n) for n in names] + [squash_text(g) for g in GENERIC])
        if not terms:
            return None if broad else await self._doc_list_fallback(q, when, sources, plan, cands, ctx)
        intent = plan.intent if plan.intent in INTENTS and plan.intent != "unknown" else "org"
        guess = Plan(intent, True, tuple(sources), "", tuple(terms))
        try:
            # 기간은 적용하지 않는다: 제목의 연도와 등록일이 달라 기간으로 거르면 있는 문서를 놓친다(검색어 일치로 확인)
            ev = await self._execute(guess, q, None, cands, ctx)
        except Exception:  # 보완 검색의 실패는 원래의 '모른다'를 바꾸지 못한다
            logger.warning("chaesan doc fallback failed")
            return None
        # 숫자가 든 검색어(2014년, 11월)는 어느 문서에나 맞아 근거가 못 된다: 글자 검색어를 모두 맞춘 문서가 있을 때만 받아들인다
        words = {squash_text(w) for w in terms if not any(ch.isdigit() for ch in w)}
        if ev.kind == "none" or not words or not any(words <= set(h.matched_terms) for h in ev.hits):
            # 검색어로는 못 찾았지만 날짜 조건('가장 최근', '2020년 12월')이 있으면 그 조건만으로 목록을 뽑아 본다
            return None if broad else await self._doc_list_fallback(q, when, sources, guess, cands, ctx)
        ev.hits = [h for h in ev.hits if words <= set(h.matched_terms)]  # 근거로는 글자 검색어를 모두 맞춘 문서만 쓴다
        return guess, ev

    async def _doc_list_fallback(
        self, q: str, when: When | None, sources: list[str], plan: Plan, cands: Mapping[str, Card], ctx: _Ctx
    ) -> tuple[Plan, _Evidence] | None:
        """검색어가 없는 문서 질문('가장 최근 것은?', '2020년 12월에는 무슨 일이?')은 날짜 조건만으로 목록을 뽑는다.
        기간이 있으면 그 기간, '가장 최근·언제부터'면 전체 기간을 날짜순으로 보여 준다(정렬은 코드가 정한다).
        둘 다 없으면 무엇을 보여 줄지 알 수 없으므로 None: 근거 없는 질문에 억지 목록을 만들지 않는다."""
        period = when is not None and when.start is not None and when.end is not None
        order = self._order(q, plan.intent)
        # 소식 갈래라서 최신순이 된 것만으로는 부족하다: 질문에 '가장 최근'이나 '언제부터' 같은 말이 직접 있어야 한다
        if not period and not (_ASC.search(q) or _DESC.search(q)):
            return None
        start = when.start if period and when and when.start else date(1900, 1, 1)
        end = when.end if period and when and when.end else date(2999, 12, 31)
        try:
            res = await list_docs_in_period(
                self._db, weights=self._weights, source_ids=sources, start=start, end=end, order=order, limit=DOC_HITS
            )
        except Exception:  # 보완 목록의 실패는 원래의 '모른다'를 바꾸지 못한다
            logger.warning("chaesan doc list fallback failed")
            return None
        ctx.rows_read += res.rows_read
        if not res.hits:
            return None
        ev = _Evidence(hits=res.hits, total=res.total, first_date=res.first_date, last_date=res.last_date, capped=res.capped)
        ev.cards = list({h.source_id: cands[h.source_id] for h in res.hits if h.source_id in cands}.values())
        intent = plan.intent if plan.intent in INTENTS and plan.intent != "unknown" else "org"
        return Plan(intent, True, tuple(sources), "", ()), ev

    async def _latest_outside_window(self, plan: Plan, when: When | None, today: date, ctx: _Ctx) -> str | None:
        """해석한 기간 안에 문서가 없을 때, 같은 출처에서 가장 최근 기록이 언제인지(코드가 센 값)를 알려 준다.
        '요즘 무슨 행사가?'에 그냥 '근거가 없어요'라고만 하면, 자료가 오래돼서 없는 것인지 처음부터 없는 것인지 알 수 없다."""
        sources = [i for i in plan.card_ids if i in DOC_SOURCES]
        if when is None or when.start is None or when.end is None or not sources:
            return None
        res = await list_docs_in_period(
            self._db, weights=self._weights, source_ids=sources, start=date(1900, 1, 1), end=today, order="date_desc", limit=1
        )
        ctx.rows_read += res.rows_read
        if res.last_date is None:
            return None
        return f"{when.label}({when.start}~{when.end}) 기간의 기록은 없어요. 이 자료에서 가장 최근 기록은 {res.last_date}예요."

    @staticmethod
    def _order(q: str, intent: str) -> Literal["score", "date_asc", "date_desc"]:
        """'언제부터·처음'이면 오래된 순, '최근·마지막'(또는 소식 갈래)이면 최신순. 안 그러면 점수순.
        상위 몇 건만 보여 주면서 '처음'을 말하면 틀리므로, 날짜 질문의 정렬은 LLM이 아니라 코드가 정한다."""
        if _ASC.search(q):
            return "date_asc"
        if _DESC.search(q) or intent == "news":
            return "date_desc"
        return "score"

    @staticmethod
    def _evidence_lines(ev: _Evidence, names: Mapping[str, str]) -> list[str]:
        lines: list[str] = list(ev.forecast_lines)
        if ev.hits:
            note = " (검색 후보 상한에 걸려 일부일 수 있어요)" if ev.capped else ""
            lines.append(
                f"[요약] 일치하는 문서 총 {ev.total}건, 가장 이른 날짜 {ev.first_date}, 가장 늦은 날짜 {ev.last_date}{note}. "
                f"아래는 그중 {len(ev.hits)}건."
            )
        for i, row in enumerate(ev.rows[:EVIDENCE_ROWS_FOR_LLM], start=1):
            cells = ", ".join(
                f"{k}={v}({hour_label(v)})"
                if is_hour_column(k) and isinstance(v, int) and not isinstance(v, bool)
                else f"{k}={guard.sanitize_untrusted(str(v), 80)[0]}"
                for k, v in row.items()
            )
            lines.append(f"{i}) {cells}")
        if ev.rows:
            shown = min(len(ev.rows), EVIDENCE_ROWS_FOR_LLM)
            capped = ""
            if len(ev.rows) >= SQL_ROW_LIMIT:  # 조회 상한에 닿으면 실제 행은 더 많을 수 있다
                capped = f" 조회 상한({SQL_ROW_LIMIT}행)에 닿아 더 많을 수 있으니 '{SQL_ROW_LIMIT}개 이상'처럼 말한다."
            total_line = f"[요약] 조회된 행은 총 {len(ev.rows)}개이고 위에는 앞의 {shown}개만 보여 준다."
            lines.append(f"{total_line} 개수를 말할 때는 이 총 행 수를 쓴다.{capped}")
        lines += summarize_table(ev.rows, capped=len(ev.rows) >= SQL_ROW_LIMIT)[
            0
        ]  # 합계, 평균, 최대와 최소는 코드가 계산해서 준다(LLM이 직접 계산하지 않게)
        for h in ev.hits:
            body = f" / {guard.sanitize_untrusted(h.body, 120)[0]}" if h.body else ""
            title = guard.sanitize_untrusted(h.title, 120)[0]  # 데이터 속 지시문은 삭제한 사본만 LLM에 준다
            lines.append(f"- [{h.doc_date or '날짜 없음'}] {title}{body} (출처 {names.get(h.source_id, h.source_id)})")
        return lines

    async def _finish(self, q: str, today: date, when: When | None, ev: _Evidence, notes: list[str], ctx: _Ctx) -> AnswerCard:
        names = {c.id: c.name for c in ev.cards}
        caveats = [cv for c in ev.cards[:1] for cv in c.caveats]
        count = len(ev.rows) if ev.rows else len(ev.hits)
        unsupported: list[str] = []
        answer = ev.fallback_text or fallback_answer("table" if ev.rows else "documents", count, ev.first_date, ev.last_date)
        if not ev.fallback_text and ev.rows:  # 결과가 적은 표는 '표로 정리했어요' 대신 값을 코드가 한 문장으로 읽어 준다
            row_columns = tuple(c for owner in ev.cards for c in owner.columns)
            row_keys = sorted({k for r in ev.rows for k in r})
            answer = rows_sentence(ev.rows, column_labels(row_columns, row_keys)) or answer
        parts: dict[str, Any] = {}
        try:
            data = await self._llm_json(
                ctx,
                build_explain_prompt(
                    q,
                    self._evidence_lines(ev, names),
                    caveats,
                    schema_lines(ev.cards),
                    [guard.sanitize_untrusted(ev.sql, 400)[0]] if ev.sql else [],
                ),
                ANSWER_SCHEMA,
                ANSWER_MAX_TOKENS,
                0.2,
            )
            if data.get("answers_question") is False:
                raise _NotAnswering
            made = parse_answer_parts(data, guard.sanitize_output_text, MAX_ANSWER_CHARS)
            text = join_parts(made) if made else ""
            if made and text:
                allowed: list[dict[str, Any]] = [
                    *ev.rows,
                    *({"title": h.title, "date": h.doc_date, "body": h.body} for h in ev.hits),
                    {
                        "n": count,
                        "total": ev.total,
                        "shown": len(ev.hits),
                        "shown_rows": min(len(ev.rows), EVIDENCE_ROWS_FOR_LLM),
                    },
                    {"first": ev.first_date, "last": ev.last_date},
                    {"forecast_numbers": [str(n) for n in ev.extra_numbers]},
                    # 소수 값(평균 3703.4)은 화면에서 반올림해 말하는 것이 자연스러워서 정수와 소수 한 자리 반올림도 허용한다
                    {
                        "rounded": [
                            str(round(v, d))
                            for r in ev.rows
                            for v in r.values()
                            if isinstance(v, float) and not isinstance(v, bool)
                            for d in (0, 1)
                        ]
                    },
                    {"periods": [f"{c.period_start}~{c.period_end}" for c in ev.cards]},
                    {"when": [str(when.start), str(when.end)] if when and when.start else []},
                    {"summary": [str(n) for n in summarize_table(ev.rows, capped=len(ev.rows) >= SQL_ROW_LIMIT)[1]]},
                    {"hours": [str(n) for n in hour_numbers()] if any(is_hour_column(k) for r in ev.rows for k in r) else []},
                    {
                        "caveats": [c[:120] for c in caveats[:3]]
                    },  # 설명 AI에게 사실로 준 주의점(사람이 확인한 문장)의 숫자와 날짜도 말할 수 있다
                ]
                unsupported = find_unsupported_numbers(text, allowed)
                # 배·% 같은 견준 값은 코드가 계산한 값과 사람이 확인한 주의점 속 숫자만 허용한다
                caveat_values = [v for _, v in numbers_in(" ".join(c[:120] for c in caveats[:3]))]
                summary_nums = [
                    *summarize_table(ev.rows, capped=len(ev.rows) >= SQL_ROW_LIMIT)[1],
                    *map(Decimal, ev.extra_numbers),
                ]
                unsupported += [d for d in unsupported_derived(text, [*summary_nums, *caveat_values]) if d not in unsupported]
                ctx.hangul_number = has_hangul_number(text)
                if not unsupported and not ctx.hangul_number:
                    answer = text  # 숫자 대조를 통과한 설명만 쓴다. 아니면 숫자 없는 대체 답 + 근거 표
                    parts = made if made["points"] or made["note"] else {}  # 결론 하나뿐이면 나눌 것이 없다
                    ctx.ai_written = True
        except (guard.OutputRejected, _Budget):
            logger.info("chaesan explanation skipped")
        badges: list[str] = [NO_AI_BADGE] if ctx.no_ai else []
        for c in ev.cards:
            badges += [b for b in card_badges(c, today) if b not in badges]
        if any(not h.body_available for h in ev.hits) and NO_BODY_BADGE not in badges:
            badges.append(NO_BODY_BADGE)
        sources = [
            {
                "id": c.id,
                "name": c.name,
                "period": f"{c.period_start}~{c.period_end}" if c.period_start else None,
                "url": c.portal_url,
            }
            for c in ev.cards
        ]
        docs = [
            {
                "title": h.title,
                "date": h.doc_date,
                "source": names.get(h.source_id, h.source_id),
                "url": h.url,
                "body_available": h.body_available,
            }
            for h in ev.hits
        ]
        card = AnswerCard("answered", answer, ev.kind, ev.rows, docs, sources, badges, notes, [], unsupported)
        card.parts = parts
        if ev.how_extra:
            card.badges.append(FORECAST_BADGE)
        card.how = {
            "datasets": [c.name for c in ev.cards],
            "sql": ev.sql or "",  # 코드가 검사하고 읽기 전용으로 실행한 조회문(AI가 짠 것)
            "found": len(ev.rows) if ev.rows else (ev.total or len(ev.hits)),
            "kind": ev.kind,
            "ai_wrote": ctx.ai_written,  # 답 문장을 AI가 썼고 숫자 대조까지 통과했는가
            "numbers_ok": not unsupported,
            "ai_calls": ctx.calls,
            **ev.how_extra,
        }
        if ev.rows:
            aggregated = any(
                t.startswith("s_") for c in ev.cards for t in c.tables
            )  # 집계 표(s_*)를 읽었으면 그 열의 한글 이름도 쓴다
            known = [{"name": k, "ko": v} for k, v in AGGREGATE_COLUMN_KO.items()] if aggregated else []
            columns = [col for c in ev.cards for col in c.columns] + known
            keys = {k for r in ev.rows for k in r}
            card.column_labels = column_labels(columns, sorted(keys))
        return card

    # ------------------------------------------------------------------ 개방 수요 기록

    async def _record(
        self, now: Any, reason: demand.Reason, intent: str, ranking: Ranking, q: str, card_ids: Sequence[str]
    ) -> None:
        if self._sink is None:
            return
        top: Candidate | None = ranking.candidates[0] if ranking.candidates and not ranking.fallback else None
        ids = list(card_ids) or ([top.card.id] if top else [])
        group = top.card.group if top else None
        rec = demand.make_record(
            now=now, reason=reason, intent=intent, group=group, card_ids=ids, terms=demand.topic_terms(q, self._whitelist)
        )
        try:
            await self._sink.record(rec)
        except Exception:  # 기록 실패가 답을 막으면 안 된다
            logger.warning("chaesan demand sink failed")
