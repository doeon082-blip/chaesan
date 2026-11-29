// 화면 조각: '값을 받아 DOM 요소를 돌려주는 함수'. 글자는 el()의 text/자식(= textContent)으로만 넣고, 링크는 view-model이 허용 목록을 통과시킨 href만 받는다.

import { el } from "../lib/dom.js";
import { isLongAnswer } from "../view-model.js";

/** 나뉜 답: 결론(굵게) + 풀이 목록 + 주의(옅게). 긴 글이 한 덩어리로 보이지 않게 한다. */
function structured(parts) {
  const nodes = [el("p", { class: "answer answer-lead", text: parts.headline })];
  if (parts.points.length > 0) nodes.push(el("ul", { class: "answer-points" }, ...parts.points.map((t) => el("li", { text: t }))));
  if (parts.note) nodes.push(el("p", { class: "answer-note", text: parts.note }));
  return el("div", { class: "answer-block answer-parts" }, ...nodes);
}

/** 답 본문. 서버가 나눠 준 답이 있으면 구분해서, 없으면 한 문단. 근거 표가 따로 있는데 한 덩어리 답이 길면 3줄까지만 보이고 '전체 보기'로 펼친다. */
export function answerBlock(message, handlers) {
  const { vm } = message;
  if (vm.answer === null) return null;
  if (vm.parts) return structured(vm.parts);
  const clamp = isLongAnswer(vm) && !message.answerOpen;
  const paragraph = el("p", { class: clamp ? "answer is-clamped" : "answer", text: vm.answer });
  if (!isLongAnswer(vm)) return paragraph;
  const toggle = el("button", { type: "button", class: "btn-link", "aria-expanded": clamp ? "false" : "true", text: clamp ? "답 전체 보기" : "답 줄이기" });
  toggle.addEventListener("click", () => handlers.onToggleAnswer(message.id));
  return el("div", { class: "answer-block" }, paragraph, toggle);
}
