// 글자 크기 조절 시험: 허용 값만 받고, 기본이면 data-size를 지운다.
import assert from "node:assert/strict";
import test from "node:test";
import { SIZES, normalizeSize } from "../js/font-size.js";

test("허용된 크기만 받고 나머지는 기본(md)", () => {
  for (const s of SIZES) assert.equal(normalizeSize(s), s);
  for (const bad of ["", "huge", "LG", null, undefined, 5, "md ", "xl;"]) assert.equal(normalizeSize(bad), "md", String(bad));
});
