// 개방 수요 요약 화면. 서버 응답의 글자는 el()(textContent)로만 넣고, 접근 키는 입력창에서 한 번 읽어 요청 헤더에만 쓴다(저장하지 않는다).

import { el } from "./lib/dom.js";

export const API = "api/chaesan/demand";
export const REASONS = Object.freeze({
  no_data: "데이터가 없어서 답하지 못함",
  no_evidence: "자료는 있으나 근거를 찾지 못함",
  planned_api: "연결 예정 오픈API",
});

const asEntries = (obj) => (obj && typeof obj === "object" && !Array.isArray(obj) ? Object.entries(obj) : []);

/** 서버 요약을 표로 만들 값으로 바꾼다. 모양이 틀리면 빈 표. [{title, head, rows: [[이름, 건수]]}] */
export function sections(summary) {
  const s = summary && typeof summary === "object" ? summary : {};
  const numeric = (list) => list.filter(([, n]) => Number.isFinite(n)).map(([k, n]) => [String(k), n]);
  return [
    { title: "월별", head: "월", rows: numeric(asEntries(s.by_month)).sort(([a], [b]) => a.localeCompare(b)) },
    { title: "사유별", head: "사유", rows: numeric(asEntries(s.by_reason)).map(([k, n]) => [REASONS[k] ?? k, n]) },
    { title: "주제 묶음별", head: "묶음", rows: numeric(asEntries(s.by_group)).sort((a, b) => b[1] - a[1]) },
    { title: "관련 자료별", head: "자료", rows: numeric(asEntries(s.by_card)) },
    { title: "자주 나온 낱말", head: "낱말", rows: (Array.isArray(s.top_terms) ? s.top_terms : []).filter((t) => Array.isArray(t) && Number.isFinite(t[1])).map((t) => [String(t[0]), t[1]]) },
  ];
}

function table(section) {
  if (section.rows.length === 0) return el("p", { class: "note", text: `${section.title}: 기록이 없어요.` });
  return el(
    "div",
    { class: "table-wrap" },
    el("table", {}, el("caption", { text: section.title }), el("thead", {}, el("tr", {}, el("th", { scope: "col", text: section.head }), el("th", { scope: "col", text: "건수" }))), el("tbody", {}, section.rows.map(([k, n]) => el("tr", {}, el("td", { text: k }), el("td", { text: String(n) }))))),
  );
}

async function load(key, status, result) {
  status.textContent = "불러오는 중...";
  result.replaceChildren();
  try {
    const res = await fetch(API, { headers: { "x-admin-key": key }, cache: "no-store", credentials: "omit" });
    if (res.status === 404) status.textContent = "이 화면은 서버에서 닫혀 있어요(접근 키가 설정되지 않았어요).";
    else if (res.status === 401) status.textContent = "접근 키가 맞지 않아요.";
    else if (res.status === 429) status.textContent = "시도가 너무 많아요. 잠시 후 다시 해 주세요.";
    else if (!res.ok) status.textContent = "불러오지 못했어요.";
    else {
      const data = await res.json();
      status.textContent = `전체 ${Number.isFinite(data.total) ? data.total : 0}건`;
      result.append(...sections(data).map(table));
    }
  } catch {
    status.textContent = "서버에 연결하지 못했어요.";
  }
}

if (typeof document !== "undefined") {
  const form = document.getElementById("demand-form");
  if (form) {
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      const input = document.getElementById("admin-key");
      const key = input.value;
      input.value = ""; // 키는 화면에 남기지 않는다
      if (key) load(key, document.getElementById("demand-status"), document.getElementById("demand-result"));
    });
  }
}
