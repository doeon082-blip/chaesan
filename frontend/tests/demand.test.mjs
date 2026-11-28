// 개방 수요 요약 화면의 값 정리 시험: 모양이 이상해도 오류 없이 빈 표, 사유는 한글로.
import assert from "node:assert/strict";
import test from "node:test";
import { REASONS, sections } from "../js/demand.js";

test("서버 요약을 표 값으로 바꾼다", () => {
  const out = sections({
    total: 3,
    by_month: { "2026-12": 1, "2026-11": 2 },
    by_reason: { no_data: 2, planned_api: 1, other_code: 1 },
    by_group: { facility_usage: 1, history_press: 3 },
    by_card: { "15133891 테니스장": 2 },
    top_terms: [["수영", 3], ["주차", 1]],
  });
  assert.deepEqual(out[0].rows, [["2026-11", 2], ["2026-12", 1]]);
  assert.deepEqual(out[1].rows, [[REASONS.no_data, 2], [REASONS.planned_api, 1], ["other_code", 1]]);
  assert.deepEqual(out[2].rows, [["history_press", 3], ["facility_usage", 1]]);
  assert.deepEqual(out[4].rows, [["수영", 3], ["주차", 1]]);
});

test("이상한 모양이어도 빈 표를 돌려준다", () => {
  for (const bad of [null, undefined, 5, "x", [], { by_month: "x", by_reason: [], top_terms: "y", by_group: { a: "z" } }]) {
    for (const s of sections(bad)) assert.deepEqual(s.rows, [], String(bad));
  }
});
