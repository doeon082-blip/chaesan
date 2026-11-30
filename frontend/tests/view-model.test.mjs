// 화면 값 정리 시험: 서버 응답을 그대로 보여 주되, 숫자 미확인·위험 링크·큰 표를 규칙대로 처리하는지.
import assert from "node:assert/strict";
import test from "node:test";
import { MAX_QUESTION, NUMBER_NOTICE, VISIBLE_ROWS, failureViewModel, toViewModel } from "../js/view-model.js";

const base = { status: "answered", answer: "올림픽공원 주차는 14시에 가장 많아요.", evidence_rows: [], documents: [], sources: [], badges: [], corrections: [], unsupported_numbers: [], notice: "" };

test("정상 응답: 한 줄 답·배지·출처가 그대로 나온다", () => {
  const vm = toViewModel({
    ...base,
    badges: ["2024년 7월 자료", "1년 넘게 갱신 안 됨"],
    sources: [{ name: "주차 현황", id: "15133891", period: "2024-07", url: "https://www.data.go.kr/data/15133891/fileData.do" }],
    evidence_rows: [{ hour: 14, users: 215528 }],
  });
  assert.equal(vm.answer, base.answer);
  assert.deepEqual(vm.badges.map((b) => b.alert), [false, true]);
  assert.equal(vm.sources[0].label, "주차 현황(15133891)");
  assert.equal(vm.sources[0].href, "https://www.data.go.kr/data/15133891/fileData.do");
  assert.deepEqual(vm.table.rows[0].map((c) => c.text), ["오후 2시", "215,528"]);
});

test("숫자 미확인이 있으면 한 줄 답을 숨기고 근거 표만 보인다", () => {
  const vm = toViewModel({ ...base, unsupported_numbers: ["999"], evidence_rows: [{ a: 1 }] });
  assert.equal(vm.answer, null);
  assert.equal(vm.numberNotice, NUMBER_NOTICE);
  assert.equal(vm.table.total, 1);
});

test("허용 밖·위험 링크는 링크가 되지 않고 글자만 남는다", () => {
  const vm = toViewModel({
    ...base,
    documents: [
      { date: "2024-01-01", title: "공지", url: "javascript:alert(1)", source: "누리집", body_available: true },
      { date: "", title: "외부", url: "https://evil.example/", source: "누리집", body_available: false },
      { date: "2024-02-01", title: "정상", url: "https://www.ksponco.or.kr/olympicpark/board.es?mid=a20601000", source: "누리집", body_available: true },
    ],
    sources: [{ name: "나쁜 출처", id: "1", period: "", url: "http://www.data.go.kr/" }],
  });
  assert.deepEqual(vm.documents.map((d) => d.href !== null), [false, false, true]);
  assert.equal(vm.documents[1].dateText, "날짜 없음");
  assert.equal(vm.documents[1].bodyMissing, true);
  assert.equal(vm.sources[0].href, null);
});

test("<script>가 든 문자열도 그대로 글자로 전달된다(걸러내지도 해석하지도 않는다)", () => {
  const vm = toViewModel({ ...base, answer: "<script>alert(1)</script>", evidence_rows: [{ x: "<img src=x onerror=alert(1)>" }] });
  assert.equal(vm.answer, "<script>alert(1)</script>");
  assert.equal(vm.table.rows[0][0].text, "<img src=x onerror=alert(1)>");
});

test("근거 표는 처음 20행만 보이고 전체 행 수를 알려 준다", () => {
  const rows = Array.from({ length: 21 }, (_, i) => ({ n: i }));
  const t = toViewModel({ ...base, evidence_rows: rows }).table;
  assert.equal(t.visible, VISIBLE_ROWS);
  assert.equal(t.total, 21);
  assert.equal(toViewModel({ ...base, evidence_rows: rows.slice(0, 20) }).table.visible, 20);
});

test("열은 모든 행의 열 이름 합집합(최대 12개), 빈 행·객체 아닌 행은 버린다", () => {
  const t = toViewModel({ ...base, evidence_rows: [{ a: 1 }, { a: 2, b: 3 }, null, 5, [1]] }).table;
  assert.deepEqual(t.columns, ["a", "b"]);
  assert.equal(t.total, 2);
  const wide = toViewModel({ ...base, evidence_rows: [Object.fromEntries(Array.from({ length: 30 }, (_, i) => [`c${i}`, i]))] }).table;
  assert.equal(wide.columns.length, 12);
});

test("서버의 모든 status를 표시하고, 모르는 값은 오류로", () => {
  for (const status of ["answered", "info", "unknown", "clarify", "planned", "blocked", "error"]) {
    assert.equal(toViewModel({ ...base, status }).status, status);
  }
  assert.equal(toViewModel({ ...base, status: "weird" }).status, "error");
});

test("응답 모양이 틀리면 일반 오류 카드(내부 내용을 보이지 않음)", () => {
  for (const bad of [null, undefined, "str", 5, [], {}, { answer: 5 }]) {
    const vm = toViewModel(bad);
    assert.equal(vm.status, "error");
    assert.ok(vm.answer.includes("답을 만들 수 없어요"));
  }
});

test("badges·corrections가 배열이 아니거나 이상한 값이어도 죽지 않는다", () => {
  const vm = toViewModel({ ...base, badges: "x", corrections: { a: 1 }, documents: "x", sources: 3, unsupported_numbers: "x" });
  assert.deepEqual([vm.badges, vm.corrections, vm.documents, vm.sources], [[], [], [], []]);
  assert.equal(vm.answer, base.answer);
  assert.deepEqual(toViewModel({ ...base, badges: ["ok", 5, ""] }).badges.map((b) => b.text), ["ok"]);
});

test("실패 카드: 종류별 문구, 서버 문장은 차단·혼잡·서버 오류에서만 쓰고 길이를 자른다", () => {
  assert.ok(failureViewModel("timeout").answer.includes("늦어지고"));
  assert.ok(failureViewModel("network").answer.includes("연결하지 못했어요"));
  assert.ok(failureViewModel("rate").answer.includes("예시 질문"));
  assert.ok(failureViewModel("invalid").answer.includes(String(MAX_QUESTION)));
  assert.equal(failureViewModel("blocked", "처리할 수 없는 질문이에요.").answer, "처리할 수 없는 질문이에요.");
  assert.equal(failureViewModel("timeout", "서버 상세 내부 정보").answer.includes("내부"), false);
  assert.equal(failureViewModel("busy", "x".repeat(500)).answer.length, 200);
  assert.ok(failureViewModel("unexpected-kind").answer.includes("답을 만들 수 없어요"));
  assert.ok(failureViewModel("offline").answer.includes("예시 질문"));
});

import { CHART_MAX_ROWS, LONG_ANSWER, chartOf, defaultView, followUps, isLongAnswer, tidyTitle } from "../js/view-model.js";

const hourly = (n) => Array.from({ length: n }, (_, i) => ({ hour: i, users: (i + 1) * 100 }));

test("갈래는 서버 meta.intent에서 온다(모르는 값은 null)", () => {
  assert.equal(toViewModel({ ...base, meta: { intent: "data" } }).lane, "data");
  assert.equal(toViewModel({ ...base, meta: { intent: "unknown" } }).lane, null);
  assert.equal(toViewModel({ ...base, meta: "x" }).lane, null);
  assert.equal(toViewModel(base).lane, null);
});

test("막대 그래프: 3~24행, 숫자 열이 있을 때만. 길이는 값/최댓값, 가장 큰 값 표시", () => {
  const t = toViewModel({ ...base, evidence_rows: hourly(4) }).table;
  assert.equal(t.chart.valueColumn, "users");
  assert.equal(t.chart.labelColumn, "hour");
  assert.deepEqual(t.chart.bars.map((b) => b.share), [0.25, 0.5, 0.75, 1]);
  assert.deepEqual(t.chart.bars.map((b) => b.top), [false, false, false, true]);
  assert.equal(t.chart.bars[3].label, "오전 3시"); // 시각은 12시간 표기로
  assert.equal(t.chart.bars[3].text, "400"); // 표와 같은 서식(1만 미만은 쉼표 없음)
  assert.equal(toViewModel({ ...base, evidence_rows: hourly(2) }).table.chart, null); // 너무 적음
  assert.equal(toViewModel({ ...base, evidence_rows: hourly(CHART_MAX_ROWS + 1) }).table.chart, null); // 너무 많음
  assert.notEqual(toViewModel({ ...base, evidence_rows: hourly(CHART_MAX_ROWS) }).table.chart, null);
});

test("막대 그래프를 그리지 않는 경우: 열 1개, 문자만 있는 표, 음수, 전부 0", () => {
  const rows = (f) => Array.from({ length: 4 }, (_, i) => f(i));
  assert.equal(toViewModel({ ...base, evidence_rows: rows((i) => ({ n: i + 1 })) }).table.chart, null);
  assert.equal(toViewModel({ ...base, evidence_rows: rows((i) => ({ a: "x", b: "y" + i })) }).table.chart, null);
  assert.equal(toViewModel({ ...base, evidence_rows: rows((i) => ({ a: i - 1, b: i - 2 })) }).table.chart, null); // 음수가 있는 열은 값 열이 못 된다
  assert.equal(toViewModel({ ...base, evidence_rows: rows(() => ({ a: "x", b: 0 })) }).table.chart, null);
  assert.equal(toViewModel({ ...base, evidence_rows: rows((i) => ({ a: "x", b: i === 1 ? null : 5 })) }).table.chart, null); // 빈 칸이 있으면 숫자 열이 아님
});

test("이름 칸은 값 열을 뺀 앞의 두 열을 합친다", () => {
  const rows = Array.from({ length: 3 }, (_, i) => ({ year: 2024, month: i + 1, place: "p", count: 10 * (i + 1) }));
  const c = toViewModel({ ...base, evidence_rows: rows }).table.chart;
  assert.equal(c.labelColumn, "year, month");
  assert.equal(c.bars[0].label, "2024, 1");
});

test("처음 보기는 그래프(가능하면) 아니면 표", () => {
  assert.equal(defaultView(toViewModel({ ...base, evidence_rows: hourly(5) })), "chart");
  assert.equal(defaultView(toViewModel({ ...base, evidence_rows: [{ a: 1 }] })), "table");
  assert.equal(defaultView(toViewModel(base)), "table");
});

test("chartOf는 서버 값을 바꾸지 않는다(원본 숫자는 그대로, 길이만 비율)", () => {
  const raw = [[1, 215528], [2, 107764], [3, 0]];
  const cells = raw.map((r) => r.map((v) => ({ text: String(v), numeric: true })));
  const c = chartOf(["h", "u"], raw, cells);
  assert.deepEqual(c.bars.map((b) => b.share), [1, 0.5, 0]);
});

const ex = (lane, question) => ({ lane, question });
test("이어서 묻기: 이미 한 질문은 빼고 다른 갈래를 먼저 고른다", () => {
  const all = [ex("데이터", "d1"), ex("데이터", "d2"), ex("역사", "h1"), ex("소식", "n1"), ex("기관 정보", "o1")];
  const picked = followUps(all, ["h1"], "history");
  assert.equal(picked.length, 3);
  assert.deepEqual(picked.map((p) => p.question), ["d1", "n1", "o1"]);
  assert.ok(!picked.some((p) => p.question === "h1"));
  assert.deepEqual(followUps(all, all.map((e) => e.question), null), []);
  assert.deepEqual(followUps([ex("데이터", "d1"), ex("데이터", "d2")], [], "data").map((p) => p.question), ["d1", "d2"]); // 같은 갈래뿐이면 채워 넣는다
});

test("긴 답 줄이기는 근거 표가 따로 있을 때만", () => {
  const long = "가".repeat(LONG_ANSWER + 1);
  assert.equal(isLongAnswer(toViewModel({ ...base, answer: long, evidence_rows: [{ a: 1 }] })), true);
  assert.equal(isLongAnswer(toViewModel({ ...base, answer: long })), false); // 근거 표가 없으면 답이 전부이므로 줄이지 않는다
  assert.equal(isLongAnswer(toViewModel({ ...base, answer: "짧아요", evidence_rows: [{ a: 1 }] })), false);
  assert.equal(isLongAnswer(toViewModel({ ...base, unsupported_numbers: ["9"], evidence_rows: [{ a: 1 }] })), false); // 답을 숨긴 경우
});

test("제목 속 <br> 태그는 구분 글자로 바꾸고, 다른 태그는 글자 그대로 둔다", () => {
  assert.equal(tidyTitle("회사설립(자본금: 6억원)<br /> 스포츠교실 운영<br/>"), "회사설립(자본금: 6억원) · 스포츠교실 운영");
  assert.equal(tidyTitle("<BR>첫줄<br>둘째"), "첫줄 · 둘째");
  assert.equal(tidyTitle("<script>alert(1)</script>"), "<script>alert(1)</script>"); // 걸러내지 않는다(그리는 쪽이 textContent)
  assert.equal(tidyTitle("  여러   공백  "), "여러 공백");
  const vm = toViewModel({ ...base, documents: [{ date: "1990-07", title: "a<br />b", url: "", source: "s" }] });
  assert.equal(vm.documents[0].title, "a · b");
});

test("다시 시도는 잠깐의 문제에만 권한다(차단·길이·한도는 같은 질문을 다시 보내도 같다)", () => {
  for (const kind of ["timeout", "network", "busy", "server"]) assert.equal(failureViewModel(kind).retryable, true, kind);
  for (const kind of ["blocked", "invalid", "rate", "offline"]) assert.equal(failureViewModel(kind).retryable, false, kind);
  assert.equal(toViewModel(base).retryable, false); // 정상 답에는 단추가 없다
});

test("한도 안내는 서버가 준 문장을 쓴다(분당 제한과 하루 한도의 안내가 다르다)", () => {
  assert.equal(failureViewModel("rate", "오늘 받을 수 있는 질문을 모두 썼어요.").answer, "오늘 받을 수 있는 질문을 모두 썼어요.");
  assert.ok(failureViewModel("rate").answer.includes("예시 질문")); // 서버 문장이 없으면 기본 문구
});

test("안내(info) 카드는 답변 라벨 대신 안내 라벨을 쓰고 출처 없이도 정상이다", () => {
  const vm = toViewModel({ status: "info", answer: "안녕하세요", sources: [], documents: [], evidence_rows: [] });
  assert.equal(vm.label, "안내");
  assert.equal(vm.tone, "ok");
  assert.equal(vm.sources.length + vm.documents.length, 0);
});

test("AI가 쓴 답에만 AI 작성 표시가 켜진다", () => {
  assert.equal(toViewModel({ status: "answered", answer: "a", meta: { ai_written: true } }).aiWritten, true);
  assert.equal(toViewModel({ status: "answered", answer: "a", meta: { ai_written: false } }).aiWritten, false); // 숫자 대조 실패로 대체 문장
  assert.equal(toViewModel({ status: "answered", answer: "a" }).aiWritten, true); // 미리 계산한 예시 답(표시 정보 없음)은 AI가 쓴 것
  assert.equal(toViewModel({ status: "answered", answer: "a", badges: ["AI 없이 찾은 결과"] }).aiWritten, false);
  assert.equal(toViewModel({ status: "answered", answer: "a", unsupported_numbers: ["9"] }).aiWritten, false);
  for (const status of ["unknown", "info", "clarify", "planned", "blocked", "error"]) assert.equal(toViewModel({ status, answer: "a" }).aiWritten, false, status);
});

test("서버가 준 한글 열 이름이 표 머리말과 그래프 제목에 쓰이고, 모르는 열은 원래 이름", () => {
  const rows = [{ hour: 1, total_entries: 5 }, { hour: 2, total_entries: 9 }, { hour: 3, total_entries: 2 }];
  const vm = toViewModel({ status: "answered", answer: "a", evidence_rows: rows, column_labels: { hour: "시간대", total_entries: "입차 수 합계", evil: 5 } });
  assert.deepEqual(vm.table.headers, ["시간대", "입차 수 합계"]);
  assert.equal(vm.table.chart.labelColumn, "시간대");
  assert.equal(vm.table.chart.valueColumn, "입차 수 합계");
  assert.deepEqual(vm.table.columns, ["hour", "total_entries"]); // 값 서식에는 원래 열 이름을 쓴다
  const plain = toViewModel({ status: "answered", answer: "a", evidence_rows: rows, column_labels: "x" });
  assert.deepEqual(plain.table.headers, ["hour", "total_entries"]);
});

test("대화체의 긴 답은 근거 표가 있어도 줄이지 않는다(420자까지)", () => {
  const rows = [{ a: 1, b: 2 }];
  assert.equal(isLongAnswer(toViewModel({ status: "answered", answer: "가".repeat(300), evidence_rows: rows })), false);
  assert.equal(isLongAnswer(toViewModel({ status: "answered", answer: "가".repeat(430), evidence_rows: rows })), true);
});

test("주의 배지는 앞의 '주의' 글자를 떼고 모르는 답에만 권하는 질문이 붙는다", () => {
  const vm = toViewModel({ status: "answered", answer: "a", badges: ["2024년 7월 자료", "주의 · 1년 넘게 갱신 안 됨"] });
  assert.deepEqual(vm.badges.map((b) => [b.text, b.alert]), [["2024년 7월 자료", false], ["1년 넘게 갱신 안 됨", true]]);
  const unknown = toViewModel({ status: "unknown", answer: "모르겠어요", suggestions: ["질문 하나", "  ", 5, "질문 둘", "셋", "넷"] });
  assert.deepEqual(unknown.hints, ["질문 하나", "질문 둘", "셋"]);
  assert.deepEqual(toViewModel({ status: "answered", answer: "a", suggestions: ["x"] }).hints, []);
});

test("시각은 12시간 표기, 값 열의 한글 이름에서 단위를 짐작해 그래프 값 뒤에 붙인다", async () => {
  const { hourLabel, unitOf } = await import("../js/lib/format.js");
  assert.deepEqual([0, 1, 11, 12, 13, 23].map(hourLabel), ["오전 12시", "오전 1시", "오전 11시", "오후 12시", "오후 1시", "오후 11시"]);
  assert.deepEqual([-1, 24, 1.5, "3", null].map(hourLabel), [null, null, null, null, null]);
  assert.deepEqual(["입차 수 합계", "주차대수", "이용자 수", "건수", "평균 점수", ""].map(unitOf), ["대", "대", "명", "건", "", ""]);
  const rows = [{ hour: 0, total_entries: 316 }, { hour: 8, total_entries: 20762 }, { hour: 13, total_entries: 15988 }];
  const vm = toViewModel({ status: "answered", answer: "a", evidence_rows: rows, column_labels: { hour: "시간대", total_entries: "입차 수 합계" } });
  assert.deepEqual(vm.table.chart.bars.map((b) => [b.label, b.text]), [["오전 12시", "316대"], ["오전 8시", "20,762대"], ["오후 1시", "15,988대"]]);
});

test("parts: 나뉜 답은 결론, 풀이, 주의로 받고 복사 글에서도 줄이 나뉜다", async () => {
  const { partsOf, toViewModel, copyTextOf } = await import("../js/view-model.js");
  assert.equal(partsOf({ headline: "", points: ["a"], note: "" }), null);
  assert.equal(partsOf({ headline: "결론", points: [], note: "" }), null); // 나눌 것이 없으면 한 덩어리 답
  assert.equal(partsOf("x"), null);
  const parts = partsOf({ headline: "결론", points: ["하나", 3, "둘", "셋", "넷", "다섯"], note: "주의" });
  assert.deepEqual(parts.points, ["하나", "둘", "셋", "넷"]); // 문자열만, 최대 4개
  const vm = toViewModel({ status: "answered", answer: "결론 하나 주의", parts: { headline: "결론", points: ["하나"], note: "주의" } });
  assert.equal(vm.parts.headline, "결론");
  assert.equal(copyTextOf(vm), "결론\n- 하나\n주의");
  const hidden = toViewModel({ status: "answered", answer: "x", unsupported_numbers: ["9"], parts: { headline: "결론", points: ["a"], note: "" } });
  assert.equal(hidden.parts, null); // 숫자 미확인이면 나뉜 답도 숨긴다
});

test("how: 단계마다 AI와 코드를 구분하고, 숫자 대조에 걸리면 그렇게 밝힌다", async () => {
  const { howOf, toViewModel } = await import("../js/view-model.js");
  assert.equal(howOf(null), null);
  assert.equal(howOf({ datasets: [] }), null);
  const ok = howOf({ datasets: ["테니스장"], sql: "SELECT 1", found: 12, kind: "table", ai_wrote: true, numbers_ok: true });
  assert.deepEqual(ok.steps.map((s) => s.who), ["AI", "코드", "AI", "코드"]);
  assert.equal(ok.sql, "SELECT 1");
  const bad = howOf({ datasets: ["기사"], found: 3, kind: "documents", ai_wrote: false, numbers_ok: false });
  assert.equal(bad.steps[2].who, "코드");
  assert.equal(bad.sql, "");
  assert.match(bad.steps[3].text, /숫자를 뺐어요/);
  const vm = toViewModel({ status: "unknown", answer: "x", how: { datasets: ["a"], found: 1, kind: "table", ai_wrote: true, numbers_ok: true } });
  assert.equal(vm.how, null); // 모른다 카드에는 만든 과정을 붙이지 않는다
});

test("how: 예측 답은 코드가 통계 모델로 계산하고 AI는 설명만 했다고 보인다", async () => {
  const { howOf } = await import("../js/view-model.js");
  const h = howOf({ datasets: ["월별주차현황"], kind: "forecast", history_months: 36, mape_percent: 9, ai_wrote: true, numbers_ok: true, sql: "" });
  assert.deepEqual(h.steps.map((s) => s.who), ["코드", "코드", "AI", "코드"]);
  assert.match(h.steps[1].text, /평균 오차는 약 9%/);
  assert.equal(h.sql, "");
});

test("how: 실시간 값 답은 AI 없이 코드가 공개 API 값을 그대로 전한다고 보인다", async () => {
  const { howOf } = await import("../js/view-model.js");
  const h = howOf({ datasets: ["올림픽공원 실시간 주차현황"], kind: "live", found: 1 });
  assert.deepEqual(h.steps.map((s) => s.who), ["코드", "코드", "코드"]);
  assert.match(h.steps[2].text, /AI는 쓰지 않았어요/);
});

test("how: 평소 값 답은 예보가 아니라 지난 기록을 센 것이고 AI는 쓰지 않았다고 보인다", async () => {
  const { howOf } = await import("../js/view-model.js");
  const h = howOf({ datasets: ["올림픽공원 연계 데이터"], kind: "usual", found: 3 });
  assert.deepEqual(h.steps.map((s) => s.who), ["코드", "코드", "코드"]);
  assert.match(h.steps[0].text, /예보 자료는 연결돼 있지 않아요/);
  assert.match(h.steps[2].text, /AI는 쓰지 않았어요/);
});
