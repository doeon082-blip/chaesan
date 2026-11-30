// 화면 조각: '값을 받아 DOM 요소를 돌려주는 함수'. 글자는 el()의 text/자식(= textContent)으로만 넣고, 링크는 view-model이 허용 목록을 통과시킨 href만 받는다.

import { el } from "../lib/dom.js";

/** 출처: 답 글 끝에 한 줄로 붙이는 표기(데이터 이름과 자료 기간, 글자만: 링크를 걸면 공공데이터포털로 나가 버려서 걸지 않는다). 문장 속에서 출처를 말하는 대신 여기에만 둔다. */
export function sourceLine(sources) {
  if (sources.length === 0) return null;
  const items = sources.map((s) => el("span", { class: "source-item" }, el("span", { class: "source-name", text: s.label }), s.period ? el("span", { class: "meta", text: ` (${s.period})` }) : null));
  return el("p", { class: "source-line" }, el("span", { class: "source-label", text: "출처 " }), ...items.flatMap((x, i) => (i === 0 ? [x] : [el("span", { class: "meta", text: ", " }), x])));
}
