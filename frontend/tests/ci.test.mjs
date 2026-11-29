// 기관 로고 슬롯 시험: 파일이 있으면 보이고 없으면 숨겨 두며, 허용된 파일 이름만 쓴다.
import assert from "node:assert/strict";
import test from "node:test";
import { CANDIDATES, isCiPath, showCi } from "../js/ci.js";

const fakeDoc = () => {
  const slot = { hidden: true };
  const attrs = {};
  const img = { setAttribute: (k, v) => (attrs[k] = v) };
  return { slot, attrs, doc: { getElementById: (id) => (id === "ci-slot" ? slot : id === "ci-img" ? img : null) } };
};

test("첫 번째 후보가 있으면 그것을 보인다", async () => {
  const { slot, attrs, doc } = fakeDoc();
  assert.equal(await showCi(doc, async (src) => src === CANDIDATES[0]), CANDIDATES[0]);
  assert.equal(slot.hidden, false);
  assert.equal(attrs.src, CANDIDATES[0]);
});

test("svg가 없고 png만 있으면 png, 둘 다 없으면 숨겨 둔다", async () => {
  const a = fakeDoc();
  assert.equal(await showCi(a.doc, async (src) => src.endsWith(".png")), "img/kspo-ci.png");
  const b = fakeDoc();
  assert.equal(await showCi(b.doc, async () => false), null);
  assert.equal(b.slot.hidden, true);
  assert.deepEqual(b.attrs, {});
  assert.equal(await showCi({ getElementById: () => null }, async () => true), null); // 요소가 없어도 오류 없음
});

test("허용된 로고 파일 이름만 쓴다", () => {
  assert.equal(isCiPath("img/kspo-ci.svg"), true);
  for (const bad of ["img/x.svg", "../kspo-ci.svg", "https://evil.example/kspo-ci.svg", "img/kspo-ci.svg?x=1", "", null]) assert.equal(isCiPath(bad), false);
});
