// 화면 조각: '값을 받아 DOM 요소를 돌려주는 함수'. 글자는 el()의 text/자식(= textContent)으로만 넣고, 링크는 view-model이 허용 목록을 통과시킨 href만 받는다.

import { el } from "../lib/dom.js";

/** 배지 줄. 주의 배지가 있으면 색뿐 아니라 '주의' 글자도 줄 앞에 한 번만 붙인다(배지마다 반복하지 않는다). */
export function badges(list) {
  if (list.length === 0) return null;
  const normal = list.filter((b) => !b.alert);
  const alerts = list.filter((b) => b.alert);
  return el(
    "ul",
    { class: "badges", "aria-label": "자료 상태" },
    normal.map((b) => el("li", { class: "badge", text: b.text })),
    alerts.length > 0 ? el("li", { class: "badge-label", text: "주의" }) : null,
    alerts.map((b) => el("li", { class: "badge is-alert", text: b.text })),
  );
}
