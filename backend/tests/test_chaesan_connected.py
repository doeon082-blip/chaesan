"""문화공공데이터광장 연계 데이터 수집과 변환 시험(네트워크 없이 가짜 XML만 쓴다)."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.chaesan.ingest import convert
from app.chaesan.ingest.convert_connected import HEADER, ConvertError, parse_description, rows
from app.chaesan.ingest.kcisa_collect import CollectError, safe_parse

PAGE = """<response><header><resultCode>0000</resultCode></header><body><items>
<item><TITLE>공연명:,공연관람객수:0</TITLE><ISSUED_DATE>2025-01-15 06:00:00</ISSUED_DATE>
<DESCRIPTION><![CDATA[주차대수:702,방문객:2106, 기온:-4.8, 풍향:2.1, 강수량:, 습도:51,휴일:]]></DESCRIPTION></item>
<item><TITLE>공연명:THE BOYZ FAN-CON &lt;THE B LAND&gt;, 앙코르
,공연관람객수:8600</TITLE><ISSUED_DATE>2025-02-01 13:00:00</ISSUED_DATE>
<DESCRIPTION>주차대수:474,방문객:2370, 기온:-1.0, 풍향:3.7, 강수량:0.8, 습도:73,휴일:임시 공휴일</DESCRIPTION></item>
</items><totalCount>2</totalCount></body></response>"""


def test_description_is_split_by_known_names_and_holiday_is_the_rest() -> None:
    d = parse_description("주차대수:474,방문객:2370, 기온:-1.0, 풍향:3.7, 강수량:0.8, 습도:73,휴일:추석 연휴(10.5.) 대체공휴일")
    assert d == {
        "주차대수": "474",
        "방문객": "2370",
        "기온": "-1.0",
        "풍향": "3.7",
        "강수량": "0.8",
        "습도": "73",
        "휴일": "추석 연휴(10.5.) 대체공휴일",
    }
    assert parse_description("주차대수:1,방문객:2, 기온:3, 풍향:4, 강수량:, 습도:5,휴일:")["강수량"] == ""
    with pytest.raises(ConvertError):
        parse_description("주차대수:1,방문객:2")  # 이름이 빠지면 조용히 넘어가지 않는다


def test_rows_keep_commas_in_show_names_and_split_the_time(tmp_path: Path) -> None:
    page = tmp_path / "page_001.xml"
    page.write_text(PAGE, encoding="utf-8")
    out = list(rows([page]))
    assert len(out[0]) == len(HEADER) == 12
    assert out[0][:3] == ["2025-01-15 06:00:00", "2025-01-15", "6"] and out[0][9] == "" and out[0][10] == "" and out[0][11] == "0"
    assert out[1][10] == "THE BOYZ FAN-CON <THE B LAND>, 앙코르" and out[1][11] == "8600" and out[1][9] == "임시 공휴일"


def test_unexpected_shapes_stop_the_conversion(tmp_path: Path) -> None:
    bad = tmp_path / "page_001.xml"
    bad.write_text(PAGE.replace("2025-01-15 06:00:00", "어제"), encoding="utf-8")
    with pytest.raises(ConvertError):
        list(rows([bad]))


def test_external_xml_with_entities_is_refused() -> None:
    bomb = b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><x>&a;</x>'
    with pytest.raises(CollectError):
        safe_parse(bomb)
    with pytest.raises(CollectError):
        safe_parse(b"<not xml")
    assert safe_parse(PAGE.encode()).findtext("header/resultCode") == "0000"


def test_real_converter_accepts_empty_and_rejects_text() -> None:
    assert convert.real("") == (None, None) and convert.real("-4.8") == (-4.8, None)
    assert (
        convert.real("많음") == (None, "많음") and convert.real("nan") == (None, "nan") and convert.real("inf") == (None, "inf")
    )
