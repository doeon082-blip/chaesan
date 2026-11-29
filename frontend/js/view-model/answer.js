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
