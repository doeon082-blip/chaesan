"""연계 데이터(15164822) 원본 XML 쪽들을 한글 헤더 CSV 한 개로 바꾼다(로컬 전용).

입력: data/raw/api/15164822/page_*.xml (kcisa_collect가 저장한 원본)
출력: data/raw/files/15164822.csv (UTF-8, 헤더는 specs.py의 한글 열 이름과 같다)
한 항목은 시간 단위 한 줄이다. 값은 글에서 꺼내 그대로 옮기고 계산하지 않는다(적재 단계가 형식을 검사한다).
  ISSUED_DATE  -> 일시, 날짜, 시
  TITLE        -> 공연명, 공연관람객수   ('공연명:<이름>,공연관람객수:<수>')
  DESCRIPTION  -> 주차대수, 방문객, 기온, 풍향, 강수량, 습도, 휴일
"""

from __future__ import annotations

import csv
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Final

from app.chaesan.ingest.kcisa_collect import API_DIR, safe_parse
from app.chaesan.ingest.load import RAW_DIR

HEADER: Final = ["일시", "날짜", "시", "주차대수", "방문객", "기온", "풍향", "강수량", "습도", "휴일", "공연명", "공연관람객수"]
_TITLE: Final = re.compile(r"공연명:(.*?)\s*,\s*공연관람객수:(\d*)\s*$", re.S)
_FIELDS: Final = ("주차대수", "방문객", "기온", "풍향", "강수량", "습도", "휴일")


class ConvertError(RuntimeError):
    """원본 모양이 예상과 달라 변환을 멈춘다(조용히 틀린 값을 만들지 않는다)."""


def parse_description(text: str) -> dict[str, str]:
    """'주차대수:474,방문객:2370, 기온:-1.0, ..., 휴일:임시 공휴일' -> 이름별 글. 휴일은 마지막이라 남은 글 전부다."""
    out: dict[str, str] = {}
    rest = text.strip()
    for name in _FIELDS:
        m = re.match(rf"\s*,?\s*{name}:", rest)
        if not m:
            raise ConvertError(f"설명에서 '{name}'을 찾지 못했습니다.")
        rest = rest[m.end() :]
        if name == "휴일":
            out[name] = rest.strip()
            break
        nxt = _FIELDS[_FIELDS.index(name) + 1]
        cut = re.search(rf"\s*,\s*{nxt}:", rest)
        if not cut:
            raise ConvertError(f"설명에서 '{nxt}'을 찾지 못했습니다.")
        out[name] = rest[: cut.start()].strip()
        rest = rest[cut.start() :]
    return out


def rows(pages: list[Path]) -> Iterator[list[str]]:
    for page in pages:
        root = safe_parse(page.read_bytes())
        for item in root.findall("body/items/item"):
            issued = (item.findtext("ISSUED_DATE") or "").strip()
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}", issued):
                raise ConvertError("일시 모양이 다릅니다.")
            title = _TITLE.match((item.findtext("TITLE") or "").strip())
            if title is None:
                raise ConvertError("제목 모양이 다릅니다.")
            show = re.sub(r"\s+", " ", title.group(1)).strip()
            d = parse_description(item.findtext("DESCRIPTION") or "")
            yield [issued, issued[:10], str(int(issued[11:13])), *(d[k] for k in _FIELDS[:6]), d["휴일"], show, title.group(2)]


def convert(api_id: str = "15164822") -> Path:
    pages = sorted((API_DIR / api_id).glob("page_*.xml"))
    if not pages:
        raise ConvertError("원본 쪽이 없습니다. 먼저 kcisa_collect를 실행하세요.")
    out = RAW_DIR / f"{api_id}.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(HEADER)
        writer.writerows(rows(pages))
    return out


if __name__ == "__main__":
    print(convert())
