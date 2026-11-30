"""문화공공데이터광장 '메타' 형식 오픈API(공지사항, 올팍소식, 공연정보, 유실물) 원본 XML을 한글 헤더 CSV로 바꾼다(로컬 전용).

입력: data/raw/api/<번호>/page_*.xml (kcisa_collect가 저장한 원본)
출력: data/raw/files/<번호>.csv (UTF-8, 헤더는 specs.py의 한글 열 이름과 같다)
이 API들의 사실(2026-11-30 실제 응답에서 확인):
- regDate는 글이 올라온 날이 아니라 광장이 가져온 시각이다(2020년 공지의 regDate가 2021-02).
  그래서 문서 날짜로 쓰지 않고 '수집일시'로만 둔다.
- description은 HTML이 두 번 이스케이프된 글이다(`&amp;lt;p&amp;gt;`).
  이스케이프를 풀고 태그를 지워 글만 남긴다(화면에는 글로만 쓴다).
- 같은 글이 여러 번 들어 있어(예: 1,000건 중 852건만 다른 제목) 제목과 내용이 같은 줄은 한 번만 둔다.
"""

from __future__ import annotations

import csv
import html
import re
import unicodedata
from collections.abc import Iterator
from pathlib import Path
from typing import Final

from app.chaesan.ingest.kcisa_collect import API_DIR, safe_parse
from app.chaesan.ingest.load import RAW_DIR

MAX_BODY: Final = 4000  # 본문은 이만큼만 둔다(검색에는 충분하고 DB가 커지지 않는다)
_BLOCK: Final = re.compile(r"<(style|script)\b.*?</\1\s*>", re.IGNORECASE | re.DOTALL)
_TAG: Final = re.compile(r"<[^>]+>")
_WS: Final = re.compile(r"\s+")
_COMMON: Final = ["제목", "내용", "수집일시", "분류"]
HEADERS: Final[dict[str, list[str]]] = {
    "15100882": _COMMON,
    "15100884": _COMMON,
    "15038496": _COMMON,
    "3037877": [*_COMMON, "장르", "소요시간", "장소", "시각"],
}
_TAGS: Final[dict[str, list[str]]] = {
    "15100882": ["title", "description", "regDate", "collectionDb"],
    "15100884": ["title", "description", "regDate", "collectionDb"],
    "15038496": ["title", "description", "regDate", "collectionDb"],
    "3037877": ["title", "description", "regDate", "collectionDb", "subjectKeyword", "extent", "spatial", "temporalCoverage"],
}


class ConvertError(RuntimeError):
    """원본 모양이 예상과 달라 변환을 멈춘다."""


def plain_text(raw: str | None) -> str:
    """이스케이프된 HTML을 글로 바꾼다. 이스케이프가 더 풀리지 않을 때까지(최대 3번) 풀고 태그와 남은 꺾쇠를 지운다."""
    text = raw or ""
    for _ in range(3):
        nxt = html.unescape(text)
        if nxt == text:
            break
        text = nxt
    text = _TAG.sub(" ", _BLOCK.sub(" ", text)).replace("<", " ").replace(">", " ")  # 스타일, 스크립트 블록은 내용까지 지운다
    return _WS.sub(" ", unicodedata.normalize("NFC", text)).strip()


def rows(api_id: str, pages: list[Path]) -> Iterator[list[str]]:
    tags = _TAGS[api_id]
    seen: set[tuple[str, str]] = set()
    for page in pages:
        root = safe_parse(page.read_bytes())
        if (root.findtext("header/resultCode") or "") != "0000":
            raise ConvertError("결과 코드가 정상이 아닙니다.")
        for item in root.findall("body/items/item"):
            values = [plain_text(item.findtext(t)) for t in tags]
            title, body = values[0], values[1][:MAX_BODY]
            if not title or (title, body) in seen:
                continue
            seen.add((title, body))
            collected = values[2]
            if collected and not re.fullmatch(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}", collected):
                raise ConvertError("수집일시 모양이 다릅니다.")
            yield [title, body, collected, values[3], *values[4:]]


def convert(api_id: str) -> Path:
    pages = sorted((API_DIR / api_id).glob("page_*.xml"))
    if api_id not in HEADERS or not pages:
        raise ConvertError("원본 쪽이 없거나 지원하지 않는 번호입니다.")
    out = RAW_DIR / f"{api_id}.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(HEADERS[api_id])
        writer.writerows(rows(api_id, pages))
    return out


if __name__ == "__main__":
    import sys

    for arg in sys.argv[1:]:
        print(convert(arg))
