"""답 캐시: 같은 질문의 완성된 답을 잠깐(기본 1시간) 메모리에 둔다.

왜: 같은 질문이 반복되면 AI를 다시 부르지 않아 무료 한도(하루 10,000 Neurons)를 아끼고, 같은 질문에 같은 답이 나가게 한다
(AI 판단이 호출마다 흔들려 답했다 모른다 했다 하는 문제도 줄어든다). 한도를 넘은 뒤에도 캐시에 있는 질문은 정상 답이 나간다.

'같은 질문'의 판정은 AI나 벡터가 아니라 코드가 한다: 정제·오타 보정을 거친 질문에서
띄어쓰기·기호를 지운 모양과 오늘 날짜가 같을 때만.
비슷한 뜻의 다른 문장은 일부러 맞히지 않는다(틀리게 묶으면 다른 질문에 엉뚱한 답이 나가므로, 못 맞히는 쪽이 안전하다).

저장 규칙
- 메모리에만 둔다(재시작하면 사라짐). 키는 질문 원문이 아니라 해시다. 답 카드는 공개 데이터로 만든 것이다.
- 정상 답(answered)만 둔다. 오류·되묻기·차단·연결 예정·모른다·'AI 없이 찾은 결과'·숫자 대조에 걸린 답은 두지 않는다
  (일시적인 AI 변동이나 한도 때문에 나온 결과가 1시간 고정되면 해롭다).
- 개수 상한을 넘으면 가장 오래된 것부터 지운다.
"""

from __future__ import annotations

import hashlib
import re
import threading
import time
import unicodedata
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import replace
from datetime import date
from typing import Final

from app.chaesan.core.engine import AnswerCard

DEFAULT_TTL_SECONDS: Final = 3600
DEFAULT_MAX_ENTRIES: Final = 500
_NOT_WORD: Final = re.compile(r"[^0-9a-z가-힣]+")


def make_key(text: str, today: date) -> str:
    """보정을 마친 질문과 날짜로 키를 만든다. 숫자는 그대로 둔다(2023년과 2024년은 다른 질문)."""
    shape = _NOT_WORD.sub("", unicodedata.normalize("NFKC", text).lower())
    return hashlib.sha256(f"{today.isoformat()}|{shape}".encode()).hexdigest()


def is_cacheable(card: AnswerCard) -> bool:
    """둬도 되는 답인가: 정상 답이고, AI 없이 만든 것이 아니며, 숫자 대조·한글 수 문제가 없었던 것."""
    meta = card.meta
    return (
        card.status == "answered"
        and not card.unsupported_numbers
        and not meta.get("no_ai")
        and not meta.get("hangul_number")
        and not meta.get("cache")
        and not meta.get("live")  # 실시간 값은 금방 낡는다
    )


class AnswerCache:
    """시간 제한이 있는 작은 LRU 캐시(스레드 안전)."""

    def __init__(
        self,
        ttl: float = DEFAULT_TTL_SECONDS,
        max_entries: int = DEFAULT_MAX_ENTRIES,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._ttl, self._max, self._clock = ttl, max_entries, clock
        self._items: OrderedDict[str, tuple[float, AnswerCard]] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key: str) -> AnswerCard | None:
        """적중하면 AI를 쓰지 않았음을 표시한 사본을, 없거나 만료됐으면 None."""
        with self._lock:
            item = self._items.get(key)
            if item is None:
                return None
            stored_at, card = item
            if self._clock() - stored_at > self._ttl:
                del self._items[key]
                return None
            self._items.move_to_end(key)
        meta = {**card.meta, "cache": "hit", "llm_calls": 0, "input_tokens": 0, "output_tokens": 0, "llm_ms": [], "rows_read": 0}
        return replace(card, meta=meta)

    def put(self, key: str, card: AnswerCard) -> bool:
        """둘 수 있는 답이면 저장하고 True."""
        if not is_cacheable(card):
            return False
        with self._lock:
            self._items[key] = (self._clock(), card)
            self._items.move_to_end(key)
            while len(self._items) > self._max:
                self._items.popitem(last=False)
        return True

    def __len__(self) -> int:
        with self._lock:
            return len(self._items)
