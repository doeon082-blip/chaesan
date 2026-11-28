// 설정 창과 어두운 화면 단추: 사용자가 고른 값을 적용하고 저장한다. 글자는 모두 index.html에 있고 여기서는 값과 상태만 바꾼다.

import { applySettings, effectiveTheme, normalize, toggledTheme } from "./settings.js";
import { loadSettings, saveSettings } from "./settings-store.js";

const DARK_QUERY = "(prefers-color-scheme: dark)";

/**
 * refs: { root, dialog, form, openButton, closeButton, resetButton, toggleButton }
 * hooks: { onChange(settings, theme) } 설정이 바뀔 때마다 부른다(그림과 입력창 문구가 따라 바뀌게).
 */
export function initSettings(refs, hooks = {}) {
  const media = typeof matchMedia === "function" ? matchMedia(DARK_QUERY) : null;
  const prefersDark = () => Boolean(media?.matches);
  let settings = loadSettings();

  function syncForm() {
    for (const input of refs.form.querySelectorAll("input[type=radio]")) input.checked = settings[input.name] === input.value;
  }

  function syncToggle() {
    const dark = effectiveTheme(settings, prefersDark()) === "dark";
    refs.toggleButton.setAttribute("aria-label", dark ? "밝은 화면으로 바꾸기" : "어두운 화면으로 바꾸기");
    const icon = refs.toggleButton.querySelector(".icon");
    icon?.classList.toggle("icon-sun", dark);
    icon?.classList.toggle("icon-moon", !dark);
  }

  function commit(next, persist = true) {
    settings = applySettings(refs.root, normalize(next));
    if (persist) saveSettings(settings);
    syncForm();
    syncToggle();
    hooks.onChange?.(settings, effectiveTheme(settings, prefersDark()));
  }

  refs.openButton.addEventListener("click", () => refs.dialog.showModal?.());
  refs.closeButton.addEventListener("click", () => refs.dialog.close?.());
  refs.dialog.addEventListener("click", (event) => {
    if (event.target === refs.dialog) refs.dialog.close?.(); // 바깥(배경) 클릭으로 닫기
  });
  refs.form.addEventListener("change", (event) => {
    const input = event.target;
    if (input instanceof HTMLInputElement && input.type === "radio") commit({ ...settings, [input.name]: input.value });
  });
  refs.resetButton.addEventListener("click", () => commit({}));
  refs.toggleButton.addEventListener("click", () => commit({ ...settings, theme: toggledTheme(settings, prefersDark()) }));
  media?.addEventListener?.("change", () => {
    syncToggle();
    hooks.onChange?.(settings, effectiveTheme(settings, prefersDark()));
  });

  commit(settings, false); // 처음 화면에 저장된 설정을 적용하고 표시를 맞춘다
  return { get: () => settings };
}
