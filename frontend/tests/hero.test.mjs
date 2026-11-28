// 첫 화면 풍경 그림 고르기 시험: 어떤 난수가 와도 장면 하나, 경로는 정해진 모양.
import assert from "node:assert/strict";
import test from "node:test";
import { SCENES, pathOf, pickScene } from "../js/hero.js";

test("난수에 따라 5개 장면이 고르게 나뉘고 범위 밖 값도 안전", () => {
  assert.equal(pickScene(() => 0).id, 1);
  assert.equal(pickScene(() => 0.999999).id, 5);
  assert.deepEqual([0.0, 0.2, 0.4, 0.6, 0.8].map((r) => pickScene(() => r).id), [1, 2, 3, 4, 5]);
  for (const bad of [-1, 2, NaN, Infinity, "x", null, undefined]) assert.ok(SCENES.includes(pickScene(() => bad)), String(bad));
});

test("그림 경로는 img/ 아래 정해진 파일 모양이다", () => {
  for (const scene of SCENES) for (const mode of ["light", "dark"]) assert.match(pathOf(scene, mode), /^img\/hero-[1-5]-(light|dark)\.svg$/);
});

test("화면 모드에 맞게 어두운 판을 쓰는 조건을 바꾼다", async () => {
  const { setHeroTheme } = await import("../js/hero.js");
  const attrs = {};
  const doc = { getElementById: (id) => (id === "hero-source" ? { setAttribute: (k, v) => (attrs[k] = v) } : null) };
  setHeroTheme(doc, "dark");
  assert.equal(attrs.media, "all");
  setHeroTheme(doc, "light");
  assert.equal(attrs.media, "not all");
  setHeroTheme(doc, "auto");
  assert.equal(attrs.media, "(prefers-color-scheme: dark)");
  assert.doesNotThrow(() => setHeroTheme({ getElementById: () => null }, "dark"));
});
