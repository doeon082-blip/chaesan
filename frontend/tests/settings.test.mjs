// 화면 설정 시험: 이상한 값 정리, 문서 루트 적용, 화면 모드 계산, 저장소 읽기와 쓰기, 부팅 스크립트와의 값 일치.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import vm from "node:vm";
import { DEFAULTS, OPTIONS, applySettings, effectiveTheme, normalize, toggledTheme } from "../js/settings.js";
import { STORAGE_KEY, loadSettings, saveSettings } from "../js/settings-store.js";

const fakeRoot = () => {
  const attrs = new Map();
  return { attrs, setAttribute: (k, v) => attrs.set(k, v), removeAttribute: (k) => attrs.delete(k) };
};
const fakeStorage = (initial = {}) => {
  const data = new Map(Object.entries(initial));
  return { data, getItem: (k) => data.get(k) ?? null, setItem: (k, v) => data.set(k, v), removeItem: (k) => data.delete(k) };
};

test("정리: 허용된 값만 남고 나머지는 기본값", () => {
  assert.deepEqual(normalize(undefined), DEFAULTS);
  assert.deepEqual(normalize(null), DEFAULTS);
  assert.deepEqual(normalize([]), DEFAULTS);
  assert.deepEqual(normalize({ size: "xl", theme: "dark", hints: "off" }), { ...DEFAULTS, size: "xl", theme: "dark", hints: "off" });
  assert.deepEqual(normalize({ size: "huge", theme: 5, contrast: null, __proto__: { motion: "reduce" } }), DEFAULTS); // 상속 값은 보지 않는다
  assert.equal(Object.keys(normalize({ evil: "x" })).length, Object.keys(OPTIONS).length); // 모르는 키는 버린다
});

test("적용: 기본값이면 속성을 지우고 아니면 data-* 속성으로", () => {
  const root = fakeRoot();
  applySettings(root, { size: "lg", theme: "dark", contrast: "high", spacing: "wide", motion: "reduce", hints: "off" });
  assert.deepEqual([...root.attrs], [["data-size", "lg"], ["data-theme", "dark"], ["data-contrast", "high"], ["data-spacing", "wide"], ["data-motion", "reduce"]]);
  applySettings(root, {});
  assert.equal(root.attrs.size, 0);
});

test("화면 모드: 자동이면 기기 설정을 따르고, 단추는 지금 보이는 모드의 반대로", () => {
  assert.equal(effectiveTheme({ theme: "auto" }, true), "dark");
  assert.equal(effectiveTheme({ theme: "auto" }, false), "light");
  assert.equal(effectiveTheme({ theme: "light" }, true), "light");
  assert.equal(toggledTheme({ theme: "auto" }, true), "light");
  assert.equal(toggledTheme({ theme: "auto" }, false), "dark");
  assert.equal(toggledTheme({ theme: "dark" }, false), "light");
});

test("저장소: 저장하고 읽고, 기본값이면 지우고, 깨진 값과 막힌 저장소에도 오류가 없다", () => {
  const storage = fakeStorage();
  assert.equal(saveSettings({ theme: "dark", size: "lg" }, storage), true);
  assert.deepEqual(JSON.parse(storage.data.get(STORAGE_KEY)), { ...DEFAULTS, theme: "dark", size: "lg" });
  assert.deepEqual(loadSettings(storage), { ...DEFAULTS, theme: "dark", size: "lg" });
  saveSettings({}, storage);
  assert.equal(storage.data.has(STORAGE_KEY), false);
  assert.deepEqual(loadSettings(fakeStorage({ [STORAGE_KEY]: "{깨진" })), DEFAULTS);
  assert.deepEqual(loadSettings(fakeStorage({ [STORAGE_KEY]: '{"size":"<script>","theme":"dark"}' })), { ...DEFAULTS, theme: "dark" });
  const blocked = { getItem: () => { throw new Error("blocked"); }, setItem: () => { throw new Error("blocked"); }, removeItem: () => {} };
  assert.deepEqual(loadSettings(blocked), DEFAULTS);
  assert.equal(saveSettings({ theme: "dark" }, blocked), false);
  assert.equal(saveSettings({ theme: "dark" }, null), false);
});

test("부팅 스크립트: settings.js와 같은 허용 값만 적용하고 이상한 값은 무시", () => {
  const code = readFileSync(new URL("../js/theme-boot.js", import.meta.url), "utf8");
  const run = (stored) => {
    const root = fakeRoot();
    const context = { localStorage: { getItem: () => stored }, document: { documentElement: root }, JSON, Object };
    vm.runInNewContext(code, context);
    return Object.fromEntries(root.attrs);
  };
  assert.deepEqual(run(JSON.stringify({ size: "xl", theme: "dark", contrast: "high", spacing: "wide", motion: "reduce", hints: "off" })), {
    "data-size": "xl", "data-theme": "dark", "data-contrast": "high", "data-spacing": "wide", "data-motion": "reduce",
  });
  assert.deepEqual(run(JSON.stringify({ size: "md", theme: "auto" })), {}); // 기본값은 속성을 만들지 않는다
  assert.deepEqual(run(JSON.stringify({ size: "<x>", theme: "evil" })), {});
  assert.deepEqual(run("{깨진"), {});
  assert.deepEqual(run(null), {});
  // 부팅 스크립트의 허용 값 = settings.js의 기본값이 아닌 선택지
  for (const key of ["size", "theme", "contrast", "spacing", "motion"]) {
    for (const value of OPTIONS[key].filter((v) => v !== DEFAULTS[key])) assert.equal(run(JSON.stringify({ [key]: value }))[`data-${key}`], value, `${key}=${value}`);
  }
});
