// 화면 조각: AI 작성 고지와 기관 확인 안내. 글자는 el()로만, 외부 링크는 허용 도메인(view-model 상수)만.

import { link } from "./link.js";
import { el } from "../lib/dom.js";
import { AI_NOTE, HELP_NOTE, HELP_URL } from "../view-model/constants.js";

/** AI가 쓴 답에는 고지와 기관 누리집 링크를, 모른다고 한 답에는 기관 확인 안내를 붙인다. 안내 카드와 오류에는 붙이지 않는다. */
export function aiNote(vm) {
  if (vm.aiWritten) {
    return el("p", { class: "ai-note" }, AI_NOTE, " ", el("a", { href: "terms.html", text: "이용 안내" }), " ", link(HELP_URL, "기관 누리집"));
  }
  if (vm.status === "unknown" || vm.status === "planned") {
    return el("p", { class: "ai-note" }, HELP_NOTE, " ", link(HELP_URL, "기관 누리집"));
  }
  return null;
}
