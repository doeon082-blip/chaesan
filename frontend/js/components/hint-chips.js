// 화면 조각: 모른다고 답할 때 서버가 권하는 질문을 눌러서 바로 물을 수 있는 칩으로 보여 준다. 글자는 el()(textContent)로만 넣는다.

import { el } from "../lib/dom.js";

/** hints: 질문 글자 목록(view-model이 정리함). 누르면 그 질문을 바로 묻는다(onPick에 { question }을 넘긴다). */
export function hintChips(hints, onPick) {
  if (!Array.isArray(hints) || hints.length === 0) return null;
  return el(
    "div",
    { class: "hint-chips", role: "group", "aria-label": "대신 물어볼 만한 질문" },
    hints.map((question) => {
      const chip = el("button", { type: "button", class: "follow-chip lane-other", text: question });
      chip.addEventListener("click", () => onPick({ question }));
      return chip;
    }),
  );
}
