// 입력창 예시 문구: 돌려 쓰기, 빈 목록 처리, 이상한 값 걸러내기.
import assert from "node:assert/strict";
import test from "node:test";
import { FALLBACK_HINTS, hintAt } from "../js/placeholder.js";

test("예) 꼴로 목록을 돌아간다", () => {
  const qs = ["가", "나", "다"];
  assert.equal(hintAt(qs, 0), "예) 가");
  assert.equal(hintAt(qs, 4), "예) 나");
  assert.equal(hintAt(qs, -1), "예) 다");
});

test("빈 목록이나 문자열이 아닌 값은 기본 문구를 쓴다", () => {
  assert.equal(hintAt([], 0), `예) ${FALLBACK_HINTS[0]}`);
  assert.equal(hintAt([null, 3, "  "], 1), `예) ${FALLBACK_HINTS[1]}`);
});
