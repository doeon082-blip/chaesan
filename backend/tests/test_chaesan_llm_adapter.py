"""Ollama 어댑터 테스트(가짜 서버): 요청 모양, 토큰 수 읽기, 오류를 일반 문장으로 바꾸기."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
import pytest

from app.chaesan.core.ports import LLMError
from app.chaesan.local.llm import PUBLIC_ERROR, OllamaLLM

SCHEMA = {"type": "object", "properties": {"a": {"type": "string"}}, "required": ["a"]}


def llm(handler: Any) -> OllamaLLM:
    return OllamaLLM("http://ollama.test:11434/", transport=httpx.MockTransport(handler))


def call(client: OllamaLLM) -> Any:
    return asyncio.run(client.chat_json("시스템", "사용자", SCHEMA, max_tokens=123, temperature=0.2))


def test_request_shape_and_token_usage() -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200, json={"choices": [{"message": {"content": '{"a":"b"}'}}], "usage": {"prompt_tokens": 7, "completion_tokens": 3}}
        )

    res = call(llm(handler))
    assert (res.text, res.input_tokens, res.output_tokens) == ('{"a":"b"}', 7, 3)
    assert seen["url"] == "http://ollama.test:11434/v1/chat/completions"
    body = seen["body"]
    assert body["max_tokens"] == 123
    assert body["temperature"] == 0.2
    assert body["stream"] is False
    assert body["reasoning_effort"] == "none"  # 생각 토큰이 JSON을 잘라 먹지 않게
    assert body["response_format"]["json_schema"]["schema"] == SCHEMA
    assert [m["role"] for m in body["messages"]] == ["system", "user"]


def test_missing_usage_is_zero() -> None:
    res = call(llm(lambda r: httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})))
    assert (res.input_tokens, res.output_tokens) == (0, 0)


@pytest.mark.parametrize(
    "handler",
    [
        lambda r: httpx.Response(500, text="secret internal stack http://ollama.test gemma4:26b"),
        lambda r: httpx.Response(200, text="not json"),
        lambda r: httpx.Response(200, json={"choices": []}),
        lambda r: httpx.Response(200, json={"nope": 1}),
        lambda r: (_ for _ in ()).throw(httpx.ConnectError("refused http://ollama.test")),
        lambda r: (_ for _ in ()).throw(httpx.ReadTimeout("slow")),
    ],
)
def test_failures_become_a_generic_llm_error(handler: Any) -> None:
    with pytest.raises(LLMError) as err:
        call(llm(handler))
    assert str(err.value) == PUBLIC_ERROR  # 내부 주소·모델 이름·응답 본문이 새지 않는다


# --------------------------------------------------------------------------- Cloudflare Workers AI

from app.chaesan.local.llm import WORKERS_AI_MODEL, WorkersAILLM, make_llm  # noqa: E402

ACCOUNT = "0123456789abcdef0123456789abcdef"
TOKEN = "test-token-DO-NOT-LEAK"  # noqa: S105 (시험용 가짜 값)


def workers(handler: Any, **kw: Any) -> WorkersAILLM:
    return WorkersAILLM(ACCOUNT, TOKEN, transport=httpx.MockTransport(handler), **kw)


def test_workers_request_shape_and_auth() -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization")
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200, json={"choices": [{"message": {"content": '{"a":"b"}'}}], "usage": {"prompt_tokens": 11, "completion_tokens": 4}}
        )

    res = call(workers(handler))  # type: ignore[arg-type]
    assert (res.text, res.input_tokens, res.output_tokens) == ('{"a":"b"}', 11, 4)
    assert seen["url"] == f"https://api.cloudflare.com/client/v4/accounts/{ACCOUNT}/ai/v1/chat/completions"
    assert seen["auth"] == f"Bearer {TOKEN}"
    body = seen["body"]
    assert body["model"] == WORKERS_AI_MODEL == "@cf/google/gemma-4-26b-a4b-it"
    assert body["max_tokens"] == 123 and body["temperature"] == 0.2
    assert body["response_format"] == {"type": "json_schema", "json_schema": SCHEMA}  # Workers AI 문서 형식: 스키마 자체
    assert body["chat_template_kwargs"] == {"enable_thinking": False}  # 생각을 끄지 않으면 본문이 비어 돌아온다(실측)
    assert "reasoning_effort" not in body and "stream" not in body
    assert [m["role"] for m in body["messages"]] == ["system", "user"]


@pytest.mark.parametrize("status", [400, 401, 403, 429, 500, 502, 503])
def test_workers_http_errors_become_generic_and_never_leak_secrets(status: int, caplog: pytest.LogCaptureFixture) -> None:
    body = f"internal detail {TOKEN} {ACCOUNT} JSON Mode couldn't be met"
    with caplog.at_level("DEBUG"), pytest.raises(LLMError) as err:
        call(workers(lambda r: httpx.Response(status, text=body)))  # type: ignore[arg-type]
    assert str(err.value) == PUBLIC_ERROR
    assert err.value.quota is (status == 429)  # 사용량 한도(429)만 quota로 표시된다
    logged = caplog.text
    assert TOKEN not in logged and ACCOUNT not in logged and "internal detail" not in logged
    assert str(status) in logged  # 원인 파악용으로 상태 코드만 남는다


def test_workers_network_error_is_generic() -> None:
    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"refused {request.url}")

    with pytest.raises(LLMError) as err:
        call(workers(boom))  # type: ignore[arg-type]
    assert str(err.value) == PUBLIC_ERROR  # 주소(계정 ID가 든)는 오류 문장에 들어가지 않는다
    assert ACCOUNT not in str(err.value) and TOKEN not in str(err.value)


def test_workers_config_is_validated_without_echoing_values() -> None:
    for bad in ("", "short", ACCOUNT.upper(), ACCOUNT + "0", "../../evil/" + ACCOUNT[:20], "g" * 32):
        with pytest.raises(ValueError, match="CLOUDFLARE_ACCOUNT_ID") as err:
            WorkersAILLM(bad, TOKEN)
        assert bad not in str(err.value) or bad == ""
    with pytest.raises(ValueError, match="CLOUDFLARE_API_TOKEN"):
        WorkersAILLM(ACCOUNT, " ")
    with pytest.raises(ValueError, match="CLOUDFLARE_AI_MODEL"):
        WorkersAILLM(ACCOUNT, TOKEN, "bad model; DROP")


def test_workers_repr_hides_the_token() -> None:
    client = WorkersAILLM(ACCOUNT, TOKEN)
    assert TOKEN not in repr(client) and TOKEN not in str(client) and ACCOUNT not in repr(client)


def test_make_llm_selects_by_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LLM_PROVIDER", raising=False)
    assert isinstance(make_llm(), OllamaLLM)  # 기본은 Ollama
    monkeypatch.setenv("LLM_PROVIDER", "workers_ai")
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", ACCOUNT)
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", TOKEN)
    assert isinstance(make_llm(), WorkersAILLM)
    monkeypatch.setenv("LLM_PROVIDER", "Workers_AI ")  # 대소문자·공백은 너그럽게
    assert isinstance(make_llm(), WorkersAILLM)
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    with pytest.raises(ValueError, match="LLM_PROVIDER"):
        make_llm()
    monkeypatch.setenv("LLM_PROVIDER", "workers_ai")
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "")
    from app.chaesan.local.llm import UnavailableLLM

    assert isinstance(make_llm(), UnavailableLLM)  # 설정이 비면 서버가 죽지 않고 AI 없는 경로로 답한다(예전에는 시작할 때 멈췄다)


# --------------------------------------------------------------------------- 범용 어댑터와 제공자 넘기기


class _Fake:
    def __init__(self, label: str, *, fail: str | None = None) -> None:
        self.label = label
        self.fail = fail
        self.calls = 0

    async def chat_json(self, system: str, user: str, schema: Any, *, max_tokens: int, temperature: float) -> Any:
        from app.chaesan.core.ports import LLMError, LLMResult

        self.calls += 1
        if self.fail:
            raise LLMError("x", quota=self.fail == "quota")
        return LLMResult("{}", 1, 1)


def _run(coro: Any) -> Any:
    import asyncio

    return asyncio.run(coro)


def _call(llm: Any) -> Any:
    return _run(llm.chat_json("s", "u", {}, max_tokens=10, temperature=0))


def test_fallback_moves_to_next_provider_on_quota_and_remembers_who_answered() -> None:
    from app.chaesan.local.llm import FallbackLLM

    a, b = _Fake("a", fail="quota"), _Fake("b")
    chain = FallbackLLM([a, b])
    assert _call(chain).text == "{}" and chain.label == "b"
    assert (a.calls, b.calls) == (1, 1)
    _call(chain)  # a는 쉬는 중이라 건너뛴다(실패를 매번 기다리지 않는다)
    assert (a.calls, b.calls) == (1, 2)


def test_fallback_retries_a_resting_provider_after_the_cooldown() -> None:
    from app.chaesan.local.llm import FallbackLLM

    now = [0.0]
    a, b = _Fake("a", fail="quota"), _Fake("b")
    chain = FallbackLLM([a, b], clock=lambda: now[0], cooldown_s=100)
    _call(chain)
    now[0] = 101.0
    a.fail = None  # 한도가 풀렸다
    _call(chain)
    assert chain.label == "a" and a.calls == 2


def test_fallback_error_sends_the_engine_to_the_ai_less_path_when_every_provider_failed() -> None:
    from app.chaesan.core.ports import LLMError
    from app.chaesan.local.llm import FallbackLLM

    both = FallbackLLM([_Fake("a", fail="quota"), _Fake("b", fail="quota")])
    with pytest.raises(LLMError) as e1:
        _call(both)
    assert e1.value.quota is True
    mixed = FallbackLLM([_Fake("a", fail="quota"), _Fake("b", fail="down")])
    with pytest.raises(LLMError) as e2:
        _call(mixed)
    assert e2.value.quota is True  # 한도와 장애가 섞여 모두 실패해도 오류 카드 대신 AI 없는 경로로 답한다
    one = FallbackLLM([_Fake("a", fail="down")])
    with pytest.raises(LLMError) as e3:
        _call(one)
    assert e3.value.quota is False  # 제공자가 하나뿐이고 장애이면 예전처럼 일반 오류 안내
    with pytest.raises(LLMError):
        _call(one)  # 모두 쉬는 중이어도 처음부터 다시 시도한다(영원히 막히지 않는다)


def test_openai_compat_validates_settings_and_hides_the_key() -> None:
    from app.chaesan.local.llm import OpenAICompatLLM

    with pytest.raises(ValueError, match="https"):
        OpenAICompatLLM("http://api.example.com/v1", "k", "model-a")
    with pytest.raises(ValueError, match="KEY"):
        OpenAICompatLLM("https://api.example.com/v1", "", "model-a")
    with pytest.raises(ValueError, match="MODEL"):
        OpenAICompatLLM("https://api.example.com/v1", "k", "bad model!")
    ok = OpenAICompatLLM("https://api.example.com/v1/", "SECRET-KEY-123", "vendor/model-a")
    assert "SECRET" not in repr(ok) and ok.label == "openai_compat:vendor/model-a"


def test_openai_compat_calls_chat_completions_with_bearer_and_json_schema() -> None:
    from app.chaesan.local.llm import OpenAICompatLLM

    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers["authorization"]
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200, json={"choices": [{"message": {"content": '{"a":1}'}}], "usage": {"prompt_tokens": 3, "completion_tokens": 2}}
        )

    llm = OpenAICompatLLM("https://api.example.com/v1", "K", "m1", transport=httpx.MockTransport(handler))
    res = _call(llm)
    assert seen["url"] == "https://api.example.com/v1/chat/completions" and seen["auth"] == "Bearer K"
    assert seen["body"]["response_format"]["type"] == "json_schema" and (res.input_tokens, res.output_tokens) == (3, 2)


def test_make_llm_builds_the_chain_from_settings(monkeypatch: Any) -> None:
    from app.chaesan.local import llm as mod

    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    monkeypatch.delenv("LLM_FALLBACKS", raising=False)
    assert isinstance(mod.make_llm(), mod.OllamaLLM)  # 대체가 없으면 예전과 같다
    monkeypatch.setenv("LLM_FALLBACKS", "ollama, openai_compat")
    monkeypatch.setenv("OPENAI_COMPAT_BASE_URL", "https://api.example.com/v1")
    monkeypatch.setenv("OPENAI_COMPAT_API_KEY", "k")
    monkeypatch.setenv("OPENAI_COMPAT_MODEL", "m1")
    chain = mod.make_llm()
    assert isinstance(chain, mod.FallbackLLM) and chain.label.startswith("ollama:")  # 같은 이름 중복은 한 번만
    monkeypatch.setenv("LLM_FALLBACKS", "nope")
    with pytest.raises(ValueError, match="LLM_FALLBACKS"):
        mod.make_llm()


def test_make_llm_skips_providers_without_keys_and_never_crashes_the_server(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.chaesan.local.llm import UnavailableLLM, make_llm

    monkeypatch.setenv("LLM_PROVIDER", "openai_compat")
    monkeypatch.delenv("OPENAI_COMPAT_API_KEY", raising=False)
    monkeypatch.delenv("LLM_FALLBACKS", raising=False)
    llm = make_llm()
    assert isinstance(llm, UnavailableLLM)
    with pytest.raises(LLMError) as err:
        asyncio.run(llm.chat_json("s", "u", {}, max_tokens=10, temperature=0))
    assert err.value.quota is True  # 엔진이 AI 없는 경로로 답하게 한다


def test_gpt_oss_models_get_low_reasoning_effort_and_others_do_not() -> None:
    seen: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}], "usage": {}})

    from app.chaesan.local.llm import OpenAICompatLLM

    for model in ("openai/gpt-oss-20b", "llama-3.3-70b-versatile"):
        llm = OpenAICompatLLM("https://api.example.com/v1", "k", model, transport=httpx.MockTransport(handler))
        asyncio.run(llm.chat_json("s", "u", {"type": "object"}, max_tokens=10, temperature=0))
    assert seen[0].get("reasoning_effort") == "low" and "reasoning_effort" not in seen[1]


def test_strictify_closes_every_object_without_touching_the_original() -> None:
    from app.chaesan.local.llm import strictify

    original = {
        "type": "object",
        "properties": {
            "a": {"type": "string"},
            "b": {"type": "array", "items": {"type": "object", "properties": {"c": {"type": "integer"}}}},
        },
        "required": ["a"],
    }
    snapshot = json.dumps(original, sort_keys=True)
    out = strictify(original)
    assert out["additionalProperties"] is False and out["required"] == ["a", "b"]
    assert out["properties"]["b"]["items"]["additionalProperties"] is False
    assert json.dumps(original, sort_keys=True) == snapshot  # 원본은 그대로


def test_gemini_provider_uses_its_own_keys_and_is_skipped_when_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.chaesan.local.llm import GEMINI_BASE_URL, UnavailableLLM, make_llm

    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("OPENAI_COMPAT_API_KEY", "other-provider-key")  # 다른 제공자의 키로 넘어가면 안 된다
    monkeypatch.setenv("OPENAI_COMPAT_MODEL", "other-model")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    monkeypatch.delenv("LLM_FALLBACKS", raising=False)
    assert isinstance(make_llm(), UnavailableLLM)
    monkeypatch.setenv("GEMINI_API_KEY", "g-key")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-test")
    llm = make_llm()
    assert getattr(llm, "label", "") == "gemini:gemini-test" and GEMINI_BASE_URL.startswith("https://")


def test_retry_after_header_sets_a_short_rest_and_server_errors_rest_twenty_seconds() -> None:
    from app.chaesan.local.llm import FallbackLLM, _retry_after

    assert _retry_after(httpx.Response(429, headers={"retry-after": "7"})) == 7.0
    assert _retry_after(httpx.Response(429)) is None
    assert _retry_after(httpx.Response(503)) == 20.0
    assert _retry_after(httpx.Response(429, headers={"retry-after": "99999"})) == 600.0  # 상한

    class Fail:
        label = "fail"

        async def chat_json(self, *a: Any, **k: Any) -> Any:
            raise LLMError("x", quota=True, retry_after=5.0)

    class Ok:
        label = "ok"

        async def chat_json(self, *a: Any, **k: Any) -> Any:
            from app.chaesan.core.ports import LLMResult

            return LLMResult("{}", 1, 1)

    now = [0.0]
    chain = FallbackLLM([Fail(), Ok()], clock=lambda: now[0])
    asyncio.run(chain.chat_json("s", "u", {}, max_tokens=1, temperature=0))  # 첫 제공자 실패 -> 둘째로
    assert chain.label == "ok"
    now[0] = 6.0  # 5초 뒤에는 첫 제공자를 다시 시도한다(예전에는 10분 동안 건너뛰었다)
    order = [i for i in range(2) if chain._resting.get(i, 0.0) <= now[0]]
    assert order == [0, 1]
