"""실행 환경 어댑터 인터페이스(db, llm, clock).

어댑터 = 로컬(sqlite3·Ollama·시스템 시각)과 서비스(D1·Workers AI·요청 시각)에서 바뀌는 부분만 감싼 얇은 층.
core 코드는 이 인터페이스만 알고, 구현은 local/ 과 worker/ 에 둔다.
D1 바인딩이 비동기라서 세 어댑터 모두 async로 통일한다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Protocol


@dataclass(slots=True)
class QueryResult:
    rows: list[dict[str, Any]] = field(default_factory=list)
    # 이 쿼리가 읽은 행 수. D1 무료 한도(하루 읽기 행 수)를 보기 위해 로그에 남긴다.
    rows_read: int = 0


@dataclass(slots=True)
class LLMResult:
    text: str
    # 질문당 비용·무료 한도 계산(F·G단계)에 쓰는 토큰 수. 제공사가 안 주면 0.
    input_tokens: int = 0
    output_tokens: int = 0


class LLMError(RuntimeError):
    """LLM을 부를 수 없거나 응답을 받지 못했다. 메시지에는 내부 주소·모델 이름·예외 상세를 담지 않는다(상세는 어댑터 로그에만).
    quota=True는 사용량 한도(HTTP 429) 때문이라는 뜻이다: 엔진이 '사용량 안내'와 '일반 오류 안내'를 가른다."""

    def __init__(self, message: str = "", *, quota: bool = False, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.quota = quota
        self.retry_after = retry_after  # 제공자가 알려 준(또는 정한) 다시 시도해도 되는 초. 모르면 None


@dataclass(frozen=True, slots=True)
class LiveReading:
    """실시간 주차현황 공개 API가 알려 준 값. parked는 API가 준 주차 대수 합계(코드가 범위만 검사한다)."""

    parked: int


class LiveSource(Protocol):
    async def parked_now(self) -> LiveReading | None:
        """지금의 주차 대수. 불러오지 못하거나 모양이 이상하면 None(엔진이 안내 문장을 낸다)."""
        ...


@dataclass(frozen=True, slots=True)
class Holiday:
    """한국천문연구원 특일 정보의 공휴일 하나(날짜와 이름)."""

    day: date
    name: str


class HolidaySource(Protocol):
    async def holidays(self, year: int, month: int) -> list[Holiday] | None:
        """그 달의 공휴일(없으면 빈 목록). 불러오지 못하면 None."""
        ...


@dataclass(frozen=True, slots=True)
class WeatherHour:
    """기상청 단기예보의 한 시각: 기온(도), 강수확률(%), 강수 형태 코드(0 없음, 1 비, 2 비나 눈, 3 눈, 4 소나기)."""

    day: date
    hour: int
    temp: int | None
    rain_chance: int | None
    precipitation: int | None


class WeatherSource(Protocol):
    async def forecast(self, now: datetime) -> list[WeatherHour] | None:
        """지금 시점의 단기예보(앞으로 며칠, 시간별). 불러오지 못하면 None."""
        ...


@dataclass(frozen=True, slots=True)
class MidDay:
    """기상청 중기예보의 하루(4~10일 뒤): 최저, 최고 기온(도), 강수확률(%, 오전과 오후가 나뉘지 않는 날은 같은 값), 날씨 글."""

    day: date
    temp_min: int | None
    temp_max: int | None
    rain_chance: int | None
    sky: str | None


class MidSource(Protocol):
    async def days(self, now: datetime) -> list[MidDay] | None:
        """지금 시점의 중기예보(서울 기준). 불러오지 못하면 None."""
        ...


class DB(Protocol):
    async def query(self, sql: str, params: tuple[Any, ...] = ()) -> QueryResult:
        """읽기 전용 조회. 쓰기는 하지 않는다(로컬은 mode=ro로 연다)."""
        ...


class LLM(Protocol):
    async def chat_json(
        self, system: str, user: str, schema: dict[str, Any], *, max_tokens: int, temperature: float
    ) -> LLMResult:
        """JSON 한 덩어리를 돌려받는다. 형식 검사는 core.guard.parse_guarded_json이 한다."""
        ...


class Clock(Protocol):
    async def now(self) -> datetime:
        """KST 시각(tz 포함)."""
        ...


class DemandSink(Protocol):
    async def record(self, record: dict[str, Any]) -> None:
        """개방 수요 한 건을 저장한다. record에는 질문 원문이 없다(core.demand가 코드화된 값만 만든다)."""
        ...
