"""코드가 질문에서 뽑는 검색어: 말투·데이터 이름은 빼고 내용 낱말만."""

from __future__ import annotations

from app.chaesan.core.keywords import MAX_TERMS, content_terms


def test_drops_question_words_and_josa() -> None:
    assert content_terms("수영장 관련 언론 기사는 처음 언제 나왔어요?") == ["수영장", "언론", "기사"]
    assert content_terms("사전정보공표에 2023년도 정보공개 목록 관련 자료가 있어?", ["사전정보공표"]) == ["2023년도", "정보공개"]


def test_excludes_data_names_and_generic_words() -> None:
    out = content_terms("언론보도에서 음악분수 기사는 언제 나왔어?", ["언론보도"])
    assert "언론보도" not in out and "음악분수" in out


def test_caps_and_dedupes() -> None:
    out = content_terms("가나다 라마바 사아자 차카타 파하나 가나다")
    assert len(out) == MAX_TERMS and len(set(out)) == len(out)


def test_empty_or_only_stopwords() -> None:
    assert content_terms("") == [] and content_terms("알려줘 언제 어디?") == []
