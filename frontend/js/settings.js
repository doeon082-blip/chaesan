// 화면 설정: 값의 목록과 정리, 문서 루트에 적용하는 순수 함수. 저장은 settings-store.js가 맡는다.
// 설정은 문서 루트(<html>)의 data-* 속성으로만 적용한다(인라인 스타일 없음, 모양은 CSS가 정한다).

export const OPTIONS = Object.freeze({
  size: Object.freeze(["md", "lg", "xl"]), // 글자 크기: 기본, 크게, 아주 크게
  theme: Object.freeze(["auto", "light", "dark"]), // 화면 모드: 기기 설정 따르기, 밝게, 어둡게
  contrast: Object.freeze(["normal", "high"]), // 글자와 테두리 대비
  spacing: Object.freeze(["normal", "wide"]), // 줄 간격
  motion: Object.freeze(["normal", "reduce"]), // 움직임
  hints: Object.freeze(["on", "off"]), // 입력창 예시 문구 돌려 보이기
});

export const DEFAULTS = Object.freeze({ size: "md", theme: "auto", contrast: "normal", spacing: "normal", motion: "normal", hints: "on" });

/** 어떤 값이 와도 허용된 값만 가진 완전한 설정을 돌려준다(없거나 이상한 값은 기본값). */
export function normalize(raw) {
  const source = raw !== null && typeof raw === "object" && !Array.isArray(raw) ? raw : {};
  const out = {};
  for (const key of Object.keys(OPTIONS)) {
    const value = Object.hasOwn(source, key) ? source[key] : undefined;
    out[key] = OPTIONS[key].includes(value) ? value : DEFAULTS[key];
  }
  return out;
}

/** 문서 루트에 설정을 적용한다. 기본값이면 속성을 지워 CSS 기본 모양(과 기기 설정)을 따르게 한다. hints는 화면 모양이 아니라 입력창 동작이라 속성이 없다. */
export function applySettings(root, settings) {
  const s = normalize(settings);
  for (const key of ["size", "theme", "contrast", "spacing", "motion"]) {
    if (s[key] === DEFAULTS[key]) root.removeAttribute(`data-${key}`);
    else root.setAttribute(`data-${key}`, s[key]);
  }
  return s;
}

/** 지금 실제로 보이는 화면 모드. 설정이 자동이면 기기의 어두운 화면 설정을 따른다. */
export const effectiveTheme = (settings, prefersDark) => (settings.theme === "auto" ? (prefersDark ? "dark" : "light") : settings.theme);

/** 상단 단추를 누르면 바뀔 화면 모드(지금 보이는 모드의 반대). */
export const toggledTheme = (settings, prefersDark) => (effectiveTheme(settings, prefersDark) === "dark" ? "light" : "dark");
