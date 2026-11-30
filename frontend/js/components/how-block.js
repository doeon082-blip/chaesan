// 화면 조각: 이 답을 AI와 코드가 각각 어디까지 했는지 보여 주는 접이식 설명. 글자는 el()로만 넣는다(SQL도 textContent).

import { el } from "../lib/dom.js";

/** '이 답은 이렇게 만들었어요': 단계별로 AI인지 코드인지 표시하고, 조회문(SQL)은 펼쳐서 볼 수 있게 한다. */
export function howBlock(vm) {
  if (!vm.how) return null;
  const items = vm.how.steps.map((s) => el("li", {}, el("span", { class: `who who-${s.who === "AI" ? "ai" : "code"}`, text: s.who }), el("span", { text: s.text })));
  return el(
    "details",
    { class: "how" },
    el("summary", { text: "이 답은 이렇게 만들었어요" }),
    el("ol", { class: "how-steps" }, items),
    vm.how.sql ? el("pre", { class: "how-sql", text: vm.how.sql }) : null,
    el("p", { class: "how-foot", text: "AI는 질문을 이해하고 설명하는 일을, 코드는 안전 검사와 숫자 확인을 맡아요. 그래서 AI가 지어낸 숫자는 걸러져요." }),
  );
}
