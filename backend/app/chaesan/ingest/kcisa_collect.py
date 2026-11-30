"""문화공공데이터광장(api.kcisa.kr) 오픈API에서 한체산 자료를 내려받아 원본 파일로 저장한다(로컬 전용, 사용자가 키를 가진 API만).

실행: `uv run --env-file .env python -m app.chaesan.ingest.kcisa_collect 15164822` (backend/ 에서)
- 서비스키는 환경변수 KSPO_SERVICE_KEY_<번호>에서만 읽는다(코드와 git에 두지 않는다). 키와 요청 주소는 출력하지 않는다.
- 기관 서버를 아끼려고 요청 사이를 띄우고, 한도 오류(HTTP 429)는 기다렸다가 다시 시도한다.
- 응답 XML은 외부에서 온 글이므로 DTD, ENTITY가 있으면 읽지 않는다(XML 폭탄 방지, 표준 라이브러리만 쓰는 규칙 때문).
- 저장: data/raw/api/<번호>/page_<n>.xml (원본 그대로), 변환은 별도 단계(convert_connected)에서 한다.
"""

from __future__ import annotations

import argparse
import logging
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Final

from app.chaesan.ingest.load import BACKEND_DIR

logger = logging.getLogger(__name__)
API_DIR: Final = BACKEND_DIR / "data" / "raw" / "api"
PAGE_SIZE: Final = 1000
PAUSE_S: Final = 15.0  # 요청 사이 간격(기관이 429로 알려 온 한도를 넘지 않게)
RETRY_WAIT_S: Final = 60.0
MAX_RETRIES: Final = 5
# 번호 -> 요청 주소(문화공공데이터광장 오픈API 상세 화면에서 확인한 것)
ENDPOINTS: Final[dict[str, str]] = {
    "15164822": "https://api.kcisa.kr/openapi/API_CPM_009/request",  # 올림픽공원 2025 차량입출차, 공연, 날씨정보 등 연계 데이터
    "15100882": "https://api.kcisa.kr/openapi/service/rest/meta/KSCnoti",  # 공지사항
    "15100884": "https://api.kcisa.kr/openapi/service/rest/meta/KSCopno",  # 올림픽공원 올팍소식
    "3037877": "https://api.kcisa.kr/openapi/service/rest/meta/KSCperf",  # 올림픽공원 공연정보
    "15038496": "https://api.kcisa.kr/openapi/service/rest/meta/KSClost",  # 올림픽공원 및 미사경정공원 유실물 정보
}


class CollectError(RuntimeError):
    """내려받기를 멈춘다. 메시지에 키와 주소를 담지 않는다."""


def safe_parse(raw: bytes) -> ET.Element:
    """DTD, ENTITY가 든 XML은 거부하고 나머지를 읽는다."""
    if re.search(rb"<!DOCTYPE|<!ENTITY", raw, re.IGNORECASE):
        raise CollectError("DTD나 ENTITY가 든 응답은 읽지 않습니다.")
    try:
        return ET.fromstring(raw)  # noqa: S314
    except ET.ParseError as exc:
        raise CollectError("XML을 읽지 못했습니다.") from exc


def fetch_page(url: str, key: str, page: int) -> bytes:
    query = urllib.parse.urlencode({"serviceKey": key, "numOfRows": PAGE_SIZE, "pageNo": page})
    for attempt in range(MAX_RETRIES):
        try:
            req = urllib.request.Request(f"{url}?{query}", headers={"User-Agent": "Mozilla/5.0"})  # noqa: S310
            with urllib.request.urlopen(req, timeout=120) as res:  # noqa: S310 (주소는 이 파일의 고정 값)
                return bytes(res.read())
        except urllib.error.HTTPError as exc:
            if exc.code != 429 or attempt == MAX_RETRIES - 1:
                raise CollectError(f"HTTP {exc.code}") from exc
            logger.warning("429: %s초 기다립니다", RETRY_WAIT_S)
            time.sleep(RETRY_WAIT_S)
        except (urllib.error.URLError, TimeoutError) as exc:
            raise CollectError(type(exc).__name__) from exc
    raise CollectError("재시도를 다 썼습니다.")


def collect(api_id: str) -> Path:
    url = ENDPOINTS.get(api_id)
    key = os.environ.get(f"KSPO_SERVICE_KEY_{api_id}", "").strip()
    if url is None or not key:
        raise CollectError(f"{api_id}: 주소나 서비스키 설정이 없습니다.")
    out = API_DIR / api_id
    out.mkdir(parents=True, exist_ok=True)
    page, total = 1, None
    while True:
        raw = fetch_page(url, key, page)
        root = safe_parse(raw)
        if (root.findtext("header/resultCode") or "") != "0000":
            raise CollectError(f"결과 코드 {root.findtext('header/resultCode')}")
        if total is None:
            total = int(root.findtext("body/totalCount") or 0)
        (out / f"page_{page:03d}.xml").write_bytes(raw)
        print(f"{api_id}: {page}쪽 저장 (전체 {total}건)")
        if page * PAGE_SIZE >= total:
            return out
        page += 1
        time.sleep(PAUSE_S)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("api_id", choices=sorted(ENDPOINTS))
    collect(parser.parse_args().api_id)


if __name__ == "__main__":
    main()
