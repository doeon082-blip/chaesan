"""채산 로컬 API 서버 (FastAPI). 기존 축제 앱(app.main)과 따로 실행한다: 규칙 5(기존 기능은 바꾸지 않는다).

실행: `uv run uvicorn app.chaesan.local.app:app --port 8100 --no-proxy-headers` (backend/ 에서)
  - --no-proxy-headers: 요청 제한이 위조된 X-Forwarded-For에 속지 않게(ratelimit.client_ip 참고)

방어: 질문 길이 제한(pydantic + 엔진), 질문 속 지시문 차단(엔진, LLM 호출 전), IP별 요청 제한(분당 10회),
본문 8KB 제한, 보안 헤더, /docs 기본 비공개, CORS는 허용 출처만. 오류 상세는 응답에 싣지 않는다.
"""

from __future__ import annotations

import asyncio
import hmac
import html
import json
import logging
import os
import re
import time
from collections import Counter
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Final, Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.middleware.gzip import GZipMiddleware
from starlette.requests import ClientDisconnect
from starlette.types import Scope

from app.chaesan.core import guard
from app.chaesan.core.catalog import load_catalog
from app.chaesan.core.config import KST, MAX_QUESTION_LEN
from app.chaesan.core.correct import load_vocab
from app.chaesan.core.demand import summarize as summarize_demand
from app.chaesan.core.engine import MSG_ERROR, Engine
from app.chaesan.ingest.aliases import ALIASES_PATH
from app.chaesan.ingest.cards import CARDS_DIR
from app.chaesan.ingest.load import BACKEND_DIR, DB_PATH
from app.chaesan.local.answer_cache import AnswerCache, make_key
from app.chaesan.local.clock import SystemClock
from app.chaesan.local.db import SqliteDB
from app.chaesan.local.demand import DEMAND_PATH, JsonlDemandSink, read_records
from app.chaesan.local.limits import DailyBudget, estimate_neurons
from app.chaesan.local.live_parking import make_live_source
from app.chaesan.local.llm import make_llm
from app.chaesan.local.public_api import make_holiday_source, make_mid_source, make_weather_source
from app.chaesan.local.ratelimit import MAX_BODY_BYTES, RateLimitMiddleware, client_ip
from app.chaesan.local.usage_log import FileUsageLog, Pseudonymizer, UsageSink, build_event

logger = logging.getLogger(__name__)
ASK_PATH = "/api/chaesan/ask"
WEB_DIR = (
    BACKEND_DIR.parent / "frontend"
)  # 화면 전체(HTML·CSS·JS·예시)는 저장소 루트의 frontend/. 서비스(Cloudflare)도 같은 폴더를 올린다
# 화면 CSP: 같은 출처의 파일만 허용한다(인라인 코드·외부 자원 없음). 통신도 같은 출처로만, 프레임에 넣을 수 없다.
PAGE_CSP: Final = (
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; "
    "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)
API_CSP: Final = "default-src 'none'"  # API 응답은 아무것도 불러올 수 없게
DEMAND_API_PATH = "/api/chaesan/demand"  # 기관 담당자용 개방 수요 요약(ADMIN_KEY가 있어야 열린다)
MIN_ADMIN_KEY_CHARS = 16  # 이보다 짧은 키는 쓰지 않는다(없는 것으로 보고 길을 닫는다)
ASK_LIMIT_PER_MINUTE = 10  # 질문 한 번에 LLM을 최대 3번 부르므로 축제 앱의 일반 한도보다 엄격하게


def _limit(raw: str | None, default: int, high: int) -> int:
    """환경변수 글자의 정수 설정(1~high). 없거나 이상하면 기본값."""
    try:
        return min(max(int((raw or "").strip() or default), 1), high)
    except ValueError:
        return default


# 동시에 처리하는 질문 수(기본 2: 로컬 LLM 한 대 수준. 클라우드 AI면 4까지 올려도 된다)
MAX_RUNNING = _limit(os.getenv("ASK_MAX_RUNNING"), 2, 8)
# 처리 순서를 기다리는 질문 수. 넘치면 기다리게 하지 않고 바로 503
MAX_WAITING = _limit(os.getenv("ASK_MAX_WAITING"), 4, 16)
MSG_BUSY = "지금은 질문이 많아요. 잠시 후 다시 물어봐 주세요."


class Gate:
    """동시 처리 제한. IP별 요청 제한만으로는 여러 IP가 한꺼번에 오는 것을 막지 못해 로컬 LLM에 질문이 쌓인다."""

    def __init__(self, running: int = MAX_RUNNING, waiting: int = MAX_WAITING) -> None:
        self._slots = asyncio.Semaphore(running)
        self._max_waiting = waiting
        self._waiting = 0

    @asynccontextmanager
    async def enter(self) -> AsyncIterator[None]:
        if self._slots.locked() and self._waiting >= self._max_waiting:
            raise HTTPException(status_code=503, detail=MSG_BUSY)
        self._waiting += 1
        try:
            await self._slots.acquire()
        finally:
            self._waiting -= 1
        try:
            yield
        finally:
            self._slots.release()


# 웹으로 내보내는 화면 파일(허용 목록). frontend/의 나머지(tests/·package.json·README.md·점 파일)는 내보내지 않는다.
PUBLIC_ENTRIES: Final = frozenset(
    {"index.html", "privacy.html", "terms.html", "licenses.html", "demand.html", "favicon.svg", "css", "js", "img", "data"}
)


CONTACT_PLACEHOLDER: Final = (
    "운영자 연락처는 서비스 설정으로 안내됩니다"  # 안내 페이지에 적어 둔 자리 문구(연락처가 있으면 서버가 바꿔 내보낸다)
)
CONTACT_PAGES: Final = frozenset({"privacy.html", "terms.html"})
_EMAIL: Final = re.compile(r"[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]{1,190}\.[A-Za-z]{2,24}")


def valid_contact(value: str | None) -> str | None:
    """문의 이메일 모양이면 그 값, 아니면 None. 페이지에 글자로 넣는 값이라 모양을 엄격히 본다(HTML 문자 불가)."""
    return value.strip() if value and _EMAIL.fullmatch(value.strip()) else None


class PublicFiles(StaticFiles):
    """StaticFiles에 '허용 목록'을 더한다: 시험·설정·문서 파일은 저장소에 있어도 서버가 내려주지 않는다.
    문의 이메일(CONTACT_EMAIL)은 저장소 파일에 적지 않고, 안내 페이지를 내보낼 때 서버가 자리 문구를 바꿔 넣는다
    (공개 저장소에 개인 연락처를 남기지 않는다)."""

    def __init__(self, *args: Any, contact: str | None = None, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._contact = valid_contact(contact)

    async def get_response(self, path: str, scope: Scope) -> Response:
        if path not in {".", ""} and path.split("/", 1)[0] not in PUBLIC_ENTRIES:
            raise HTTPException(status_code=404)
        if self._contact and path in CONTACT_PAGES:
            page = Path(str(self.directory)) / path
            if page.is_file():
                text = page.read_text(encoding="utf-8").replace(CONTACT_PLACEHOLDER, html.escape(self._contact))
                return HTMLResponse(text)
        return await super().get_response(path, scope)


class AskIn(BaseModel):
    question: str = Field(min_length=1, max_length=MAX_QUESTION_LEN)


FEEDBACK_PATH: Final = "/api/chaesan/feedback"


class FeedbackIn(BaseModel):
    """답 평가. 글자 칸이 없고 고를 수 있는 코드뿐이라 개인정보가 들어올 수 없다(알 수 없는 값은 거부)."""

    model_config = ConfigDict(extra="forbid")
    rating: Literal["up", "down"]
    lane: Literal["history", "facility", "news", "org", "data", "other"] = "other"
    reason: Literal["wrong_number", "unclear", "off_topic"] | None = None


async def read_question(request: Request) -> AskIn:
    """질문 본문을 읽는다(read_json의 질문용)."""
    return await read_json(request, AskIn, f"질문은 1자 이상 {MAX_QUESTION_LEN}자 이하로 써 주세요.")


async def read_json[M: BaseModel](request: Request, model: type[M], invalid_detail: str) -> M:
    """요청 본문을 **읽는 도중에** 크기를 제한하며 읽고 검사한다.

    왜: 요청 제한 미들웨어는 Content-Length 헤더만 보므로, 헤더 없이 조각(chunked)으로 큰 본문을 보내면 서버가 끝까지 읽어
    메모리를 쓴다. 질문 하나는 짧으니 MAX_BODY_BYTES를 넘는 순간 읽기를 멈추고 413으로 끊는다.
    """
    if "application/json" not in request.headers.get("content-type", ""):
        raise HTTPException(status_code=415, detail="JSON 형식으로 보내 주세요.")
    chunks: list[bytes] = []
    total = 0
    try:
        async for chunk in request.stream():
            total += len(chunk)
            if total > MAX_BODY_BYTES:
                raise HTTPException(status_code=413, detail="요청 본문이 너무 큽니다.")
            chunks.append(chunk)
    except ClientDisconnect as exc:  # 보내는 도중 연결이 끊김: 서버 오류(500)가 아니라 잘못된 요청으로 끝낸다
        raise HTTPException(status_code=400, detail="요청을 끝까지 받지 못했어요.") from exc
    try:
        return model.model_validate_json(b"".join(chunks))
    except ValidationError as exc:  # 검증 상세(내부 필드 이름 등)는 돌려주지 않고 일반 문장만
        raise HTTPException(status_code=422, detail=invalid_detail) from exc


class ChaesanRateLimit(RateLimitMiddleware):
    """기존 요청 제한(IP 판별·본문 크기 검사 포함)을 그대로 쓰고 채산 전용 규칙만 바꾼다. 기존 파일은 수정하지 않는다."""

    def _rule(self, request: Request) -> tuple[str, int, int]:
        if request.url.path == ASK_PATH:
            return "chaesan|ask", ASK_LIMIT_PER_MINUTE, 60
        if request.url.path == FEEDBACK_PATH:
            return "chaesan|feedback", 30, 60
        if request.url.path == DEMAND_API_PATH:
            return "chaesan|demand", 10, 60  # 키 추측 시도를 느리게 한다
        if not request.url.path.startswith("/api/"):
            return "static", 600, 60  # 화면 파일(모듈 10여 개)을 한 번 열 때 한도에 걸리지 않게
        return "default", 60, 60


def build_engine(
    cards_dir: Path = CARDS_DIR, db_path: Path = DB_PATH, aliases: Path = ALIASES_PATH, *, record_demand: bool = True
) -> Engine:
    """파일에서 엔진을 만든다. 파일이 없거나 형식이 틀리면 시작할 때 바로 멈춘다(조용히 빈 데이터로 시작하지 않는다)."""
    return Engine(
        db=SqliteDB(db_path),
        llm=make_llm(),  # LLM_PROVIDER에 따라 Ollama 또는 Workers AI
        clock=SystemClock(),
        catalog=load_catalog(cards_dir),
        vocab=load_vocab(aliases),
        # 개발용 검사, 스모크는 실제 시민 수요 통계에 섞이지 않게 끈다
        sink=JsonlDemandSink() if record_demand else None,
        live_source=make_live_source(),  # KSPO_PARKING_API_KEY가 있을 때만 실시간 주차 질문에 답한다
        holiday_source=make_holiday_source(),  # DATA_GO_KR_KEY가 있을 때만 공휴일, 날씨 질문에 답한다
        weather_source=make_weather_source(),
        mid_source=make_mid_source(),
    )


def create_app(
    engine: Engine | None = None,
    *,
    rate_limit: bool | None = None,
    gate: Gate | None = None,
    usage: UsageSink | None = None,
    budget: DailyBudget | None = None,
    cache: AnswerCache | None = None,
    admin_key: str | None = None,
    demand_path: Path = DEMAND_PATH,
) -> FastAPI:
    """usage: 사용 기록을 받는 곳(None이면 기록하지 않는다. 시험이 파일을 만들지 않게 기본값은 없음)."""
    limiter = gate or Gate()
    secret = admin_key if admin_key is not None else os.getenv("ADMIN_KEY", "")
    answers = cache if cache is not None else AnswerCache()  # 같은 질문의 정상 답을 1시간 메모리에 둔다(한도 절약)
    daily = budget or DailyBudget.from_env()  # 하루 질문 한도(AI 무료 한도를 한 사람이 다 쓰지 못하게)
    docs_on = os.getenv("ENABLE_DOCS", "off").lower() == "on"

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.engine = engine or build_engine()
        logger.info("chaesan started: llm=%s", getattr(app.state.engine, "llm_label", "unknown"))  # 어느 모델인지만(키·주소 없음)
        yield

    app = FastAPI(
        title="채산(비공식)",
        lifespan=lifespan,
        docs_url="/docs" if docs_on else None,
        redoc_url=None,
        openapi_url="/openapi.json" if docs_on else None,
    )

    @app.exception_handler(Exception)
    async def unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        """예상 못 한 오류도 시민에게는 일반 안내 문장만 준다(오류 종류·경로·내부 문장은 로그에만 남긴다)."""
        logger.error("unhandled error: %s", type(exc).__name__)  # 메시지에 질문·경로가 섞일 수 있어 종류만 기록
        return JSONResponse({"detail": MSG_ERROR}, status_code=500)

    enabled = rate_limit if rate_limit is not None else os.getenv("RATE_LIMIT", "on").lower() != "off"
    pseudonym = Pseudonymizer()

    @app.middleware("http")
    async def security_headers(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        is_api = request.url.path.startswith("/api/")
        response.headers["Content-Security-Policy"] = API_CSP if is_api else PAGE_CSP
        # 답(API)은 저장하지 않는다. 화면 파일은 ETag로 변경 여부만 확인한다(변경 없으면 304: 모듈 40여 개를 다시 받지 않게).
        response.headers["Cache-Control"] = "no-store" if is_api else "no-cache"
        # 브라우저 기능을 모두 끄고(카메라·마이크·위치 등), 다른 출처가 이 페이지와 창·자원을 공유하지 못하게 한다.
        response.headers["Permissions-Policy"] = (
            "camera=(), microphone=(), geolocation=(), payment=(), usb=(), interest-cohort=()"
        )
        response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
        response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
        if request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https":
            response.headers["Strict-Transport-Security"] = "max-age=31536000"  # HTTPS로만 접속하게(HTTPS일 때만 의미가 있다)
        return response

    app.add_middleware(ChaesanRateLimit, enabled=enabled)
    app.add_middleware(GZipMiddleware, minimum_size=600)  # 글자 파일을 줄여 보낸다(비밀값이 없는 공개 내용)

    if usage is not None:
        sink = usage

        # 가장 바깥에 붙인다(요청 제한이 막은 429도 기록하려고). 경로가 /api/인 요청만, 건강 확인(/api/health)은 소음이라 뺀다.
        @app.middleware("http")
        async def usage_logging(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
            started = time.perf_counter()
            status_code = 500  # 처리 중 예외가 나면 기록은 500으로 남긴다
            try:
                response = await call_next(request)
                status_code = response.status_code
                return response
            finally:
                path = request.url.path
                if path.startswith("/api/") and path != "/api/health":
                    now = datetime.now(KST)
                    try:
                        sink.record(
                            build_event(
                                now=now,
                                method=request.method,
                                path=path,
                                status_code=status_code,
                                elapsed_ms=round((time.perf_counter() - started) * 1000),
                                ip_pseudonym=pseudonym(client_ip(request), now),
                                extra=getattr(request.state, "usage", None),
                            )
                        )
                    except Exception:  # 기록 실패(어떤 종류든)가 시민의 응답을 500으로 바꾸면 안 된다
                        logger.warning("usage log failed", exc_info=False)

    @app.get(DEMAND_API_PATH)
    async def demand_summary(request: Request) -> JSONResponse:
        """기관 담당자용 개방 수요 요약(월, 사유, 갈래, 자료, 낱말별 건수). 질문 원문은 기록에 없으므로 응답에도 없다.
        ADMIN_KEY가 없거나 짧으면 이 길은 없는 것처럼 404. 키는 상수 시간으로 비교하고 응답에 되돌려 주지 않는다."""
        if len(secret) < MIN_ADMIN_KEY_CHARS:
            raise HTTPException(status_code=404)
        given = request.headers.get("x-admin-key", "")
        if not hmac.compare_digest(given.encode("utf-8"), secret.encode("utf-8")):
            raise HTTPException(status_code=401, detail="확인할 수 없어요.")
        records = read_records(demand_path)
        summary = summarize_demand(records)
        engine_now = request.app.state.engine
        namer = getattr(engine_now, "card_name", None)
        counts: Counter[str] = Counter()
        for rec in records:
            for cid in rec.get("cards", ()):
                if isinstance(cid, str):
                    name = namer(cid) if namer else None
                    counts[f"{cid} {name}" if name else cid] += 1
        summary["by_card"] = dict(counts.most_common(10))
        return JSONResponse(summary)

    @app.get("/api/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post(ASK_PATH)
    async def ask(request: Request) -> JSONResponse:
        body = await read_question(request)
        ip = client_ip(request)
        over_limit = daily.check(ip) is not None  # 하루 AI 사용량을 넘었으면 AI를 부르지 않고 코드로만 답한다(예산을 쓰지 않는다)
        engine_now = request.app.state.engine
        text_for_key = engine_now.cache_text(body.question) if hasattr(engine_now, "cache_text") else None
        key = make_key(text_for_key, datetime.now(KST).date()) if text_for_key else None
        card = answers.get(key) if key else None  # 적중하면 AI도 대기열도 쓰지 않고 한도도 쓰지 않는다
        if card is None:
            async with limiter.enter():
                card = await (engine_now.ask(body.question, ai=False) if over_limit else engine_now.ask(body.question))
            if key and not over_limit:
                answers.put(key, card)
        daily.charge(ip, estimate_neurons(int(card.meta.get("input_tokens") or 0), int(card.meta.get("output_tokens") or 0)))
        # 처리 결과 요약만 남긴다(질문·답변 글자는 싣지 않는다). 사용 기록 미들웨어가 요청 기록에 합쳐 쓴다.
        now = datetime.now(KST)
        request.state.usage = {
            "q_len": len(body.question),
            "q_hash": pseudonym(body.question, now),
            "result": card.status,
            "no_ai": bool(over_limit or card.meta.get("no_ai")),
            "cache_hit": card.meta.get("cache") == "hit",
            "llm": getattr(request.app.state.engine, "llm_label", "unknown"),  # 이름을 모르는 엔진도 기록은 계속
            "intent": card.meta.get("intent"),
            "llm_calls": card.meta.get("llm_calls"),
            "input_tokens": card.meta.get("input_tokens"),
            "output_tokens": card.meta.get("output_tokens"),
            "rows_read": card.meta.get("rows_read"),
            "llm_ms_max": max(card.meta.get("llm_ms") or [0]),
            "llm_ms_total": sum(card.meta.get("llm_ms") or [0]),
            "engine_ms": card.meta.get("elapsed_ms"),
            "sources": [str(src.get("id")) for src in card.sources],
            "corrections": len(card.corrections),
            "unsupported_numbers": len(card.unsupported_numbers),
            "documents": len(card.documents),
            "evidence_rows": len(card.evidence_rows),
        }
        if card.status == "blocked":
            raise HTTPException(status_code=400, detail=guard.BLOCK_MESSAGE)
        if card.status == "error":
            raise HTTPException(status_code=503, detail=MSG_ERROR)
        return JSONResponse(json.loads(json.dumps(card.to_dict(), ensure_ascii=False, default=str)))

    @app.post(FEEDBACK_PATH)
    async def feedback(request: Request) -> JSONResponse:
        """답 평가(도움이 됨, 아쉬움과 이유 코드)를 사용 기록에 남긴다. 질문·답 글자는 받지도 않는다."""
        body = await read_json(request, FeedbackIn, "평가 값이 올바르지 않아요.")
        request.state.usage = {"feedback": body.rating, "feedback_reason": body.reason, "intent": body.lane}
        return JSONResponse({"ok": True})

    @app.api_route(ASK_PATH, methods=["GET", "PUT", "PATCH", "DELETE"], include_in_schema=False)
    async def ask_wrong_method() -> Response:
        # 화면용 정적 마운트('/')가 POST 전용 경로의 다른 방식 요청을 404로 가로채지 못하게 405를 직접 돌려준다
        return Response(status_code=405, headers={"Allow": "POST"})

    # 화면 파일은 API 경로를 모두 등록한 뒤 맨 마지막에 '/'로 붙인다(먼저 붙이면 /api/...를 가려 버린다).
    # directory가 없으면 StaticFiles가 시작할 때 바로 오류를 낸다 → 화면 없이 조용히 뜨지 않는다.
    app.mount("/", PublicFiles(directory=WEB_DIR, html=True, contact=os.getenv("CONTACT_EMAIL")), name="web")
    return app


app = create_app(usage=FileUsageLog())
