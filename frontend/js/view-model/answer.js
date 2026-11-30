// 서버 응답 → 화면 값(답변 카드 하나). 모양이 틀리면 일반 오류 카드.

import { ALERT_BADGE, LONG_ANSWER, NO_AI_BADGE, NUMBER_NOTICE, STATUS } from "./constants.js";
import { documentsOf } from "./documents.js";
import { emptyViewModel, failureViewModel } from "./failure.js";
import { isObject, text } from "./guards.js";
import { sourcesOf } from "./sources.js";
import { tableOf } from "./table.js";
import { laneKeyOf } from "../lib/lane.js";

/** 서버가 나눠 준 답(결론·풀이·주의). 모양이 틀리거나 결론 외에 나눌 것이 없으면 null(옛 한 덩어리 답으로 보인다). */
export function partsOf(raw) {
  if (!isObject(raw) || typeof raw.headline !== "string" || raw.headline.length === 0) return null;
  const points = (Array.isArray(raw.points) ? raw.points : []).filter((x) => typeof x === "string" && x.length > 0).slice(0, 4);
  const note = typeof raw.note === "string" ? raw.note : "";
  return points.length > 0 || note.length > 0 ? { headline: raw.headline, points, note } : null;
}

/** 예측 답의 만든 과정: 예측 숫자는 코드가 통계 모델로 계산하고 AI는 설명만 한다. */
function forecastHow(raw, names) {
  const months = Number.isFinite(raw.history_months) ? raw.history_months : 0;
  const mape = Number.isFinite(raw.mape_percent) ? raw.mape_percent : null;
  const check = mape === null ? "" : `, 지난 12개월을 가려 놓고 맞혀 보니 평균 오차는 약 ${mape}%였어요`;
  return {
    steps: [
      { who: "코드", text: `묻는 기간이 기록이 끝난 뒤라서 ${names.join(", ")}의 지난 ${months}개월 기록으로 예측하기로 했어요` },
      { who: "코드", text: `계절, 추세를 쓰는 통계 모델 3개의 평균(앙상블)으로 계산했어요${check}` },
      raw.ai_wrote ? { who: "AI", text: "코드가 계산한 예측값을 쉬운 말로 풀어서 설명했어요" } : { who: "코드", text: "AI가 쓴 문장을 쓰지 않고, 코드가 계산한 예측만 보여 드려요" },
      { who: "코드", text: raw.numbers_ok ? "답 속 숫자가 계산값과 맞는지 하나하나 대조해 통과했어요" : "답 속 숫자가 계산값과 맞지 않아 숫자를 뺐어요" },
    ],
    sql: "",
  };
}

/** 평소 값 답의 만든 과정: 예보가 아니라 지난 기록에서 같은 요일, 시간대의 값을 코드가 센다. */
function usualHow(names) {
  return {
    steps: [
      { who: "코드", text: "아직 오지 않은 날을 '예상'해 달라는 질문이라고 판단했어요(예보 자료는 연결돼 있지 않아요)" },
      { who: "코드", text: `${names.join(", ")}의 같은 요일, 같은 시간대 기록에서 중앙값과 사분위 범위를 셌어요` },
      { who: "코드", text: "하나 빼고 맞혀 본 오차를 함께 알리고, 행사와 날씨는 반영하지 못한다고 밝혔어요. AI는 쓰지 않았어요" },
    ],
    sql: "",
  };
}

/** 실시간 값 답의 만든 과정: AI 없이 코드가 공개 API 값을 그대로 전한다. */
function liveHow(names) {
  return {
    steps: [
      { who: "코드", text: "지금 값을 묻는 질문이라고 판단했어요(과거나 미래를 묻는 말이 없음)" },
      { who: "코드", text: `${names.join(", ")} 공개 API를 불러 방금 값을 받았어요(저장하지 않아요)` },
      { who: "코드", text: "받은 값을 바꾸지 않고 그대로 보여 드려요. AI는 쓰지 않았어요" },
    ],
    sql: "",
  };
}

/** '이 답은 이렇게 만들었어요': 단계마다 누가(AI·코드) 했는지. 서버가 준 값만 문장으로 옮기고 모양이 틀리면 null. */
export function howOf(raw) {
  if (!isObject(raw) || !Array.isArray(raw.datasets)) return null;
  const names = raw.datasets.filter((x) => typeof x === "string" && x.length > 0).slice(0, 3);
  if (names.length === 0) return null;
  if (raw.kind === "forecast") return forecastHow(raw, names);
  if (raw.kind === "live") return liveHow(names);
  if (raw.kind === "usual") return usualHow(names);
  const found = Number.isFinite(raw.found) ? raw.found : 0;
  const isTable = raw.kind === "table";
  const steps = [
    { who: "AI", text: `질문을 읽고 어떤 자료를 볼지 골랐어요: ${names.join(", ")}${isTable ? ". 자료를 조회할 SQL(조회문)도 AI가 썼어요" : ""}` },
    { who: "코드", text: isTable ? `조회문이 안전한지 검사하고, 읽기만 가능한 상태로 실행했어요(결과 ${found}행)` : `기록에서 질문과 맞는 문서를 찾았어요(${found}건)` },
    raw.ai_wrote ? { who: "AI", text: "찾은 결과만 보고 대화하듯 풀어서 설명했어요" } : { who: "코드", text: "AI가 쓴 문장을 쓰지 않고, 찾은 근거만 보여 드려요" },
    { who: "코드", text: raw.numbers_ok ? "답 속 숫자가 근거와 맞는지 하나하나 대조해 통과했어요" : "답 속 숫자가 근거와 맞지 않아 숫자를 뺐어요" },
  ];
  return { steps, sql: isTable && typeof raw.sql === "string" ? raw.sql.slice(0, 800) : "" };
}

/** 서버 응답 → 화면 값. 모양이 틀리면 일반 오류 카드. */
export function toViewModel(data) {
  if (!isObject(data) || typeof data.answer !== "string") return failureViewModel("server");
  const status = Object.hasOwn(STATUS, data.status) ? data.status : "error";
  const unsupported = Array.isArray(data.unsupported_numbers) && data.unsupported_numbers.length > 0;
  const badgeTexts = (Array.isArray(data.badges) ? data.badges : []).filter((b) => typeof b === "string");
  const meta = isObject(data.meta) ? data.meta : {};
  // AI가 쓴 문장인가: 서버가 알려 주면 그 값, 모르면(미리 계산한 예시 답) 정상 답이고 AI 없이 찾은 결과가 아닐 때
  const aiWritten = (status === "answered" || status === "chat") && !unsupported && !badgeTexts.includes(NO_AI_BADGE) && (typeof meta.ai_written === "boolean" ? meta.ai_written : true);
  return emptyViewModel({
    aiWritten,
    status,
    label: STATUS[status].label,
    tone: STATUS[status].tone,
    lane: isObject(data.meta) ? laneKeyOf(data.meta.intent) : null, // 서버가 계획 단계에서 정한 질문 갈래
    // 서버가 이미 숫자를 뺐더라도, 확인 못 한 숫자가 있다고 표시되면 화면에서도 한 줄 답을 보이지 않는다.
    answer: unsupported ? null : data.answer,
    parts: unsupported ? null : partsOf(data.parts),
    how: status === "answered" ? howOf(data.how) : null,
    numberNotice: unsupported ? NUMBER_NOTICE : null,
    badges: (Array.isArray(data.badges) ? data.badges : [])
      .filter((b) => typeof b === "string" && b.length > 0)
      .map((b) => ({ text: b.replace(/^주의\s*[·:]\s*/, ""), alert: ALERT_BADGE.test(b) })), // '주의' 글자는 배지 줄 앞에 한 번만 보인다
    hints: (status === "unknown" || status === "chat") && Array.isArray(data.suggestions) ? data.suggestions.filter((q) => typeof q === "string" && q.trim().length > 0).map((q) => q.trim().slice(0, 80)).slice(0, 3) : [],
    corrections: (Array.isArray(data.corrections) ? data.corrections : []).filter((c) => typeof c === "string"),
    table: tableOf(data.evidence_rows, isObject(data.column_labels) ? data.column_labels : {}),
    documents: documentsOf(data.documents),
    sources: sourcesOf(data.sources),
    notice: text(data.notice),
  });
}

/** 근거 표·그래프가 따로 있는데 한 줄 답이 숫자 나열처럼 길면 처음에는 줄여 보인다('전체 보기'로 펼침). */
export const isLongAnswer = (vm) => vm.answer !== null && vm.table !== null && vm.answer.length > LONG_ANSWER;

/** 처음 보여 줄 근거 보기: 그래프를 그릴 수 있으면 그래프, 아니면 표. */
export const defaultView = (vm) => (vm.table?.chart ? "chart" : "table");

/** 복사할 글: 나뉜 답은 줄을 나눠 붙여 넣어도 구분이 남게 한다. */
export const copyTextOf = (vm) => (vm.parts ? [vm.parts.headline, ...vm.parts.points.map((x) => `- ${x}`), vm.parts.note].filter(Boolean).join("\n") : vm.answer);
