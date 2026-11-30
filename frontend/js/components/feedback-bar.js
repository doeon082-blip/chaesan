// 화면 조각: 답 평가 단추. 글자는 el()로만 넣는다. 질문·답 글자는 서버로 보내지 않는다(평가, 갈래, 이유 코드만).

import { el } from "../lib/dom.js";

export const REASONS = [
  { code: "wrong_number", label: "숫자가 이상해요" },
  { code: "unclear", label: "이해하기 어려워요" },
  { code: "off_topic", label: "묻는 것과 달라요" },
];

/** 답이 도움이 됐는지 묻는다. 아쉬웠다면 이유를 한 번 더 고르게 한다. 예시 답(미리 계산)과 안내 카드에는 붙이지 않는다. */
export function feedbackBar(message, handlers) {
  const { vm } = message;
  if (vm.status !== "answered" && vm.status !== "unknown") return null;
  if (message.source?.kind === "example") return null;
  if (message.feedback === "done") return el("p", { class: "feedback-done", text: "의견 고마워요. 더 나은 답을 만드는 데 쓸게요." });
  if (message.feedback === "asking") {
    const chips = REASONS.map((r) => {
      const b = el("button", { type: "button", class: "follow-chip lane-other", text: r.label });
      b.addEventListener("click", () => handlers.onFeedback(message.id, "down", r.code));
      return b;
    });
    return el("div", { class: "feedback" }, el("span", { class: "feedback-q", text: "어떤 점이 아쉬웠나요?" }), el("div", { class: "feedback-reasons" }, chips));
  }
  const up = el("button", { type: "button", class: "follow-chip lane-other", text: "도움이 됐어요" });
  const down = el("button", { type: "button", class: "follow-chip lane-other", text: "아쉬워요" });
  up.addEventListener("click", () => handlers.onFeedback(message.id, "up", null));
  down.addEventListener("click", () => handlers.onFeedback(message.id, "down", null));
  return el("div", { class: "feedback" }, el("span", { class: "feedback-q", text: "이 답이 도움이 됐나요?" }), el("div", { class: "feedback-reasons" }, up, down));
}
