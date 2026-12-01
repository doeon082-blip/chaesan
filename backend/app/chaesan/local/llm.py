"""LLM 어댑터: Ollama(내 컴퓨터)와 Cloudflare Workers AI(서비스) 둘 다 OpenAI 호환 `/chat/completions` 주소를 쓴다.

LLM 제공사마다 도구 호출(tool calling) 형식이 달라서 쓰지 않고, 응답을 JSON 스키마로 고정(response_format)한 뒤
core가 검사한다(core.guard.parse_guarded_json). 그래서 제공사를 바꿔도 이 파일만 바뀐다.
오류 상세(내부 주소·모델 이름·응답 본문)와 비밀값(API 토큰)은 로그에도 남기지 않고 LLMError에는 일반 문장만 담는다.

어느 쪽을 쓸지는 환경변수 `LLM_PROVIDER`(ollama | workers_ai | openai_compat, 기본 ollama)로 정한다 → `make_llm()`.
`LLM_FALLBACKS`(쉼표로 구분한 제공자 이름)를 주면 앞의 제공자가 한도(429)나 장애로 실패할 때
다음 제공자로 넘어간다(`FallbackLLM`).
"""

from __future__ import annotations

import logging
import os
import re
import time
from collections.abc import Callable
from typing import Any, Final

import httpx

from app.chaesan.core.config import LOCAL_MODEL
from app.chaesan.core.ports import LLM, LLMError, LLMResult

logger = logging.getLogger(__name__)
# httpx는 INFO 단계에서 요청 주소 전체를 로그에 남긴다. Workers AI 주소에는 계정 ID가 들어 있으므로 경고 이상만 남게 한다.
for _noisy in ("httpx", "httpcore"):
    logging.getLogger(_noisy).setLevel(logging.WARNING)
PUBLIC_ERROR: Final = "AI 서비스를 일시적으로 사용할 수 없습니다."
# 참고(측정): 프롬프트가 같으면 온도 0에서 출력이 같다(seed 유무와 무관).
# 같은 질문의 결과가 실행마다 달라지는 것은 프롬프트에 매번 새로 넣는 1회용 난수(데이터 구분자 nonce, 유출 감지 canary) 때문이다.
# 보안 장치라 없애지 않으므로 정확도는 3회 반복의 범위로 잰다.

OLLAMA_TIMEOUT_S: Final = 180.0  # 내 컴퓨터는 모델 첫 로딩이 느릴 수 있다
WORKERS_AI_TIMEOUT_S: Final = (
    22.0  # 이보다 오래 걸리면 포기하고 AI 없는 경로로 넘어간다(화면은 30초에 포기하고, AI 호출이 55~60초 걸린 일이 있었다)
)
# Cloudflare Workers AI: 로컬에서 튜닝한 gemma4 26B와 같은 계열의 모델(Neurons 소모는 대시보드에서 확인).
WORKERS_AI_MODEL: Final = "@cf/google/gemma-4-26b-a4b-it"
_ACCOUNT_ID = re.compile(
    r"[0-9a-f]{32}"
)  # Cloudflare 계정 ID 모양. 주소에 끼워 넣기 전에 검사해 엉뚱한 값이 주소를 바꾸지 못하게 한다
_MODEL_NAME = re.compile(r"@?[A-Za-z0-9._\-]+(?:/[A-Za-z0-9._\-]+)*")


def _retry_after(resp: httpx.Response) -> float | None:
    """실패한 응답에서 쉴 시간(초): Retry-After 헤더가 있으면 그 값, 서버 과부하(5xx)이면 20초, 모르면 None."""
    raw = resp.headers.get("retry-after", "").strip()
    try:
        value = float(raw)
    except ValueError:
        value = 0.0
    if value > 0:
        return min(value, COOLDOWN_S)
    return 20.0 if resp.status_code >= 500 else None


async def _complete(
    url: str, headers: dict[str, str], payload: dict[str, Any], timeout: float, transport: httpx.AsyncBaseTransport | None
) -> LLMResult:
    """OpenAI 호환 /chat/completions를 한 번 부르고 (본문, 입력 토큰, 출력 토큰)을 돌려준다. 실패는 LLMError(일반 문장)."""
    try:
        async with httpx.AsyncClient(timeout=timeout, transport=transport) as client:
            resp = await client.post(url, json=payload, headers=headers)
            resp.raise_for_status()
            body = resp.json()
        text = body["choices"][0]["message"]["content"] or ""
        usage = body.get("usage") or {}
    except httpx.HTTPStatusError as exc:
        # 상태 코드만 남긴다(401=토큰 문제, 429=한도, 5xx=상대 서버). 본문·주소·헤더는 남기지 않는다.
        logger.warning("llm call failed: HTTP %s", exc.response.status_code)
        raise LLMError(PUBLIC_ERROR, quota=exc.response.status_code == 429, retry_after=_retry_after(exc.response)) from exc
    except (httpx.HTTPError, KeyError, IndexError, ValueError, TypeError) as exc:
        logger.warning("llm call failed: %s", type(exc).__name__)
        # 시간 초과나 연결 실패는 잠깐의 혼잡인 경우가 많아 10분이 아니라 30초만 쉬게 한다
        raise LLMError(PUBLIC_ERROR, retry_after=30.0 if isinstance(exc, httpx.TimeoutException) else None) from exc
    return LLMResult(text, int(usage.get("prompt_tokens", 0)), int(usage.get("completion_tokens", 0)))


class OllamaLLM:
    """내 컴퓨터의 Ollama(OpenAI 호환 주소). 개발·로컬 시연용."""

    def __init__(
        self,
        base_url: str | None = None,
        model: str = LOCAL_MODEL,
        timeout: float | None = None,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._base = (base_url or os.getenv("OLLAMA_BASE_URL") or "http://localhost:11434").rstrip("/")
        self._model = model
        self.label = f"ollama:{model}"  # 사용 기록에 남기는 이름(주소·키 없음)
        self._timeout = timeout or OLLAMA_TIMEOUT_S
        self._transport = transport  # 테스트에서 가짜 서버를 끼우는 자리

    async def chat_json(
        self, system: str, user: str, schema: dict[str, Any], *, max_tokens: int, temperature: float
    ) -> LLMResult:
        payload = {
            "model": self._model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "stream": False,
            "temperature": temperature,
            "max_tokens": max_tokens,
            # gemma4는 추론(reasoning) 모델이라 답 전에 생각 토큰을 길게 써서 max_tokens에 걸려 JSON이 잘렸다(실제 측정:
            # 계획 단계가 500토큰에서 두 번 다 잘림). 생각을 끄면 응답이 2초 → 0.3초로 줄고 토큰도 준다.
            "reasoning_effort": "none",
            "response_format": {"type": "json_schema", "json_schema": {"name": "chaesan", "strict": True, "schema": schema}},
        }
        return await _complete(f"{self._base}/v1/chat/completions", {}, payload, self._timeout, self._transport)


class WorkersAILLM:
    """Cloudflare Workers AI(OpenAI 호환 주소). 서비스용: 내 컴퓨터를 켜 두지 않아도 된다.

    계정 ID와 API 토큰은 환경변수(CLOUDFLARE_ACCOUNT_ID, CLOUDFLARE_API_TOKEN)에서만 읽는다(코드·git에 두지 않는다).
    무료 한도는 하루 10,000 Neurons(00:00 UTC에 초기화). 넘으면 429가 오고, 화면은 예시 답으로 안내한다.
    """

    def __init__(
        self,
        account_id: str | None = None,
        api_token: str | None = None,
        model: str | None = None,
        timeout: float | None = None,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        account = (account_id or os.getenv("CLOUDFLARE_ACCOUNT_ID") or "").strip()
        token = (api_token or os.getenv("CLOUDFLARE_API_TOKEN") or "").strip()
        name = (model or os.getenv("CLOUDFLARE_AI_MODEL") or WORKERS_AI_MODEL).strip()
        # 값은 오류 문장에 넣지 않는다(비밀값이 로그에 남지 않게).
        if not _ACCOUNT_ID.fullmatch(account):
            raise ValueError("CLOUDFLARE_ACCOUNT_ID가 비었거나 형식이 맞지 않습니다(영문 소문자·숫자 32자).")
        if not token:
            raise ValueError("CLOUDFLARE_API_TOKEN이 비어 있습니다.")
        if not _MODEL_NAME.fullmatch(name):
            raise ValueError("CLOUDFLARE_AI_MODEL 형식이 맞지 않습니다.")
        self._url = f"https://api.cloudflare.com/client/v4/accounts/{account}/ai/v1/chat/completions"
        self._headers = {"Authorization": f"Bearer {token}"}
        self._model = name
        self.label = f"workers_ai:{name}"
        self._timeout = timeout or WORKERS_AI_TIMEOUT_S
        self._transport = transport

    def __repr__(self) -> str:  # 로그·오류 출력에 토큰이 딸려 나오지 않게
        return f"WorkersAILLM(model={self._model!r})"

    async def chat_json(
        self, system: str, user: str, schema: dict[str, Any], *, max_tokens: int, temperature: float
    ) -> LLMResult:
        payload = {
            "model": self._model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "temperature": temperature,
            "max_tokens": max_tokens,
            # gemma-4는 추론(생각) 모델이라 켜 두면 생각에 토큰을 다 써서 본문이 비어 돌아온다(실측: 출력 100토큰 전부 생각,
            # content 빈 문자열). Workers AI 문서의 방법으로 끈다(로컬 Ollama의 reasoning_effort="none"과 같은 목적).
            "chat_template_kwargs": {"enable_thinking": False},
            # Workers AI JSON 모드: json_schema에 스키마 자체를 넣는다(공식 문서 형식).
            "response_format": {"type": "json_schema", "json_schema": schema},
        }
        return await _complete(self._url, self._headers, payload, self._timeout, self._transport)


def strictify(schema: Any) -> Any:
    """엄격한 구조화 출력(strict)을 요구하는 제공자(Groq 등)용 사본: 모든 object에 additionalProperties=false를 두고
    properties의 모든 칸을 required에 넣는다. 원본 스키마는 바꾸지 않는다(다른 제공자는 원본을 그대로 쓴다)."""
    if isinstance(schema, dict):
        out = {k: strictify(v) for k, v in schema.items()}
        if out.get("type") == "object" and isinstance(out.get("properties"), dict):
            out["additionalProperties"] = False
            out["required"] = list(out["properties"])
        return out
    if isinstance(schema, list):
        return [strictify(v) for v in schema]
    return schema


class OpenAICompatLLM:
    """OpenAI 호환 `/chat/completions`를 내는 아무 제공자(Groq, OpenRouter, Gemini의 호환 주소 등)를 설정만으로 붙이는 어댑터.

    주소·키·모델은 환경변수(OPENAI_COMPAT_BASE_URL, OPENAI_COMPAT_API_KEY, OPENAI_COMPAT_MODEL)에서만 읽는다
    (코드·git에 두지 않는다).
    주소는 https만 받고(키가 평문으로 가지 않게), 키와 주소는 오류 문장과 로그에 남기지 않는다.
    """

    def __init__(
        self,
        base_url: str | None = None,
        api_key: str | None = None,
        model: str | None = None,
        timeout: float | None = None,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        label: str = "openai_compat",
    ) -> None:
        # 인자가 주어지면(빈 글자여도) 그 값을 쓴다: 제미나이 칸이 비었을 때 다른 제공자의 키로 넘어가지 않게
        base = (base_url if base_url is not None else os.getenv("OPENAI_COMPAT_BASE_URL") or "").strip().rstrip("/")
        key = (api_key if api_key is not None else os.getenv("OPENAI_COMPAT_API_KEY") or "").strip()
        name = (model if model is not None else os.getenv("OPENAI_COMPAT_MODEL") or "").strip()
        if not base.startswith("https://") or len(base) < 12:
            raise ValueError("OPENAI_COMPAT_BASE_URL은 https로 시작하는 주소여야 합니다.")
        if not key:
            raise ValueError("OPENAI_COMPAT_API_KEY가 비어 있습니다.")
        if not _MODEL_NAME.fullmatch(name):
            raise ValueError("OPENAI_COMPAT_MODEL이 비었거나 형식이 맞지 않습니다.")
        self._url = f"{base}/chat/completions"
        self._headers = {"Authorization": f"Bearer {key}"}
        self._model = name
        self.label = f"{label}:{name}"
        self._timeout = timeout or WORKERS_AI_TIMEOUT_S
        self._transport = transport

    def __repr__(self) -> str:  # 키가 로그에 딸려 나오지 않게
        return f"OpenAICompatLLM(model={self._model!r})"

    async def chat_json(
        self, system: str, user: str, schema: dict[str, Any], *, max_tokens: int, temperature: float
    ) -> LLMResult:
        payload = {
            "model": self._model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "temperature": temperature,
            "max_tokens": max_tokens,
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "chaesan", "strict": True, "schema": strictify(schema)},
            },
        }
        if "gpt-oss" in self._model:
            # 추론 모델이라 생각 토큰이 max_tokens를 먼저 써서 JSON이 잘린다(로컬 gemma4와 같은 문제). 생각을 줄인다
            payload["reasoning_effort"] = "low"
        return await _complete(self._url, self._headers, payload, self._timeout, self._transport)


COOLDOWN_S: Final = 600.0  # 한도(429)나 장애로 실패한 제공자는 이 시간 동안 건너뛴다(매 질문마다 실패를 기다리지 않게)


class UnavailableLLM:
    """쓸 수 있는 AI 제공자가 하나도 없을 때(키 미입력). 부를 때마다 사용량 안내 경로로 넘기는 오류를 낸다.
    서버는 시작되고 AI 없이 코드로 답하는 질문(날씨, 공휴일, 주차, 문서 목록 등)은 정상 동작한다."""

    async def chat_json(
        self, system: str, user: str, schema: dict[str, Any], *, max_tokens: int, temperature: float
    ) -> LLMResult:
        raise LLMError("AI 제공자가 설정되지 않았습니다.", quota=True)


class FallbackLLM:
    """제공자 여러 개를 순서대로 시도한다. 앞이 한도나 장애로 실패하면 다음으로 넘기고, 실패한 제공자는 잠시 쉬게 한다.

    왜: 무료 한도가 찬 동안에도 다른 제공자로 서비스를 이어 가려고. 모든 제공자가 실패하면 마지막 오류를 올리고,
    그것이 전부 한도 오류일 때만 quota=True로 올린다(엔진이 '하루 한도' 안내와 일반 오류를 가른다).
    label은 가장 최근에 답한 제공자 이름이다(사용 기록에 남긴다).
    """

    def __init__(
        self, providers: list[LLM], *, clock: Callable[[], float] = time.monotonic, cooldown_s: float = COOLDOWN_S
    ) -> None:
        if not providers:
            raise ValueError("제공자가 하나도 없습니다.")
        self._providers = providers
        self._clock = clock
        self._cooldown_s = cooldown_s
        self._resting: dict[int, float] = {}  # 제공자 번호 -> 다시 시도해도 되는 시각
        self.label = str(getattr(providers[0], "label", "unknown"))

    async def chat_json(
        self, system: str, user: str, schema: dict[str, Any], *, max_tokens: int, temperature: float
    ) -> LLMResult:
        now = self._clock()
        order = [i for i in range(len(self._providers)) if self._resting.get(i, 0.0) <= now]
        order = order or list(range(len(self._providers)))  # 모두 쉬는 중이면 처음부터 다시 시도한다
        errors: list[LLMError] = []
        for i in order:
            provider = self._providers[i]
            try:
                result = await provider.chat_json(system, user, schema, max_tokens=max_tokens, temperature=temperature)
            except LLMError as exc:
                errors.append(exc)
                rest = self._cooldown_s if exc.retry_after is None else min(max(exc.retry_after, 1.0), self._cooldown_s)
                self._resting[i] = self._clock() + rest  # 분당 한도처럼 곧 풀리는 실패는 짧게만 쉰다
                logger.warning("llm provider %s failed (quota=%s), trying next", getattr(provider, "label", i), exc.quota)
                continue
            self.label = str(getattr(provider, "label", self.label))
            self._resting.pop(i, None)
            return result
        # 제공자가 둘 이상인데 모두 실패했다: 한도든 장애든 AI 없는 경로(코드로 답하는 질문, 문서 목록, 안내)로 넘긴다.
        # 오류 카드만 보이는 것보다 낫다. 제공자가 하나뿐이면 예전처럼 한도일 때만 그렇게 한다.
        raise LLMError(PUBLIC_ERROR, quota=len(self._providers) > 1 or all(e.quota for e in errors))


GEMINI_BASE_URL: Final = "https://generativelanguage.googleapis.com/v1beta/openai"  # 구글 제미나이의 OpenAI 호환 주소


def make_gemini() -> OpenAICompatLLM:
    """구글 제미나이(무료 API 키): GEMINI_API_KEY와 GEMINI_MODEL만 읽고 주소는 고정이다."""
    return OpenAICompatLLM(GEMINI_BASE_URL, os.getenv("GEMINI_API_KEY") or "", os.getenv("GEMINI_MODEL") or "", label="gemini")


_PROVIDERS: Final[dict[str, Callable[[], LLM]]] = {
    "ollama": OllamaLLM,
    "workers_ai": WorkersAILLM,
    "openai_compat": OpenAICompatLLM,
    "gemini": make_gemini,
}


def make_llm() -> LLM:
    """환경변수 LLM_PROVIDER(ollama | workers_ai | openai_compat, 기본 ollama)와 선택 사항 LLM_FALLBACKS(쉼표로 구분)로
    LLM 어댑터를 만든다. 설정이 틀리면 시작할 때 바로 멈춘다. 대체 제공자가 없으면 하나만 쓴다(예전과 같다)."""
    names = [(os.getenv("LLM_PROVIDER") or "ollama").strip().lower()]
    names += [n.strip().lower() for n in (os.getenv("LLM_FALLBACKS") or "").split(",") if n.strip()]
    unknown = [n for n in names if n not in _PROVIDERS]
    if unknown:
        raise ValueError("LLM_PROVIDER와 LLM_FALLBACKS는 ollama, workers_ai, openai_compat, gemini 중에서만 고를 수 있습니다.")
    providers: list[LLM] = []
    for name in dict.fromkeys(names):  # 같은 이름 중복은 한 번만
        try:
            providers.append(_PROVIDERS[name]())
        except (
            ValueError
        ):  # 키가 비어 있는 제공자는 건너뛴다(서버가 죽지 않고 AI 없는 경로로 답한다). 키 값은 로그에 남기지 않는다
            logger.warning("llm provider %s skipped: 설정(키)이 비어 있음", name)
    if not providers:
        return UnavailableLLM()
    return providers[0] if len(providers) == 1 else FallbackLLM(providers)
