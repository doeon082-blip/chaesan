// 화면 설정 저장: 이 기기의 브라우저 저장소(localStorage)에 설정 값만 저장한다. 질문과 답은 어디에도 저장하지 않는다.
// 이 파일이 저장소를 쓰는 유일한 화면 코드다(정적 검사가 다른 파일의 사용을 막는다). 저장소가 막혀 있어도(사생활 보호 모드 등) 오류 없이 기본값으로 동작한다.

import { DEFAULTS, normalize } from "./settings.js";

export const STORAGE_KEY = "chaesan.settings.v1";

function storageOrNull() {
  try {
    return globalThis.localStorage ?? null;
  } catch {
    return null; // 접근 자체가 막힌 경우
  }
}

/** 저장된 설정(없거나 깨졌으면 기본값). */
export function loadSettings(storage = storageOrNull()) {
  try {
    const raw = storage?.getItem(STORAGE_KEY);
    return normalize(raw ? JSON.parse(raw) : DEFAULTS);
  } catch {
    return normalize(DEFAULTS);
  }
}

/** 설정 저장. 기본값과 같으면 저장한 것을 지운다. 성공 여부를 돌려준다(실패해도 화면은 그대로 동작). */
export function saveSettings(settings, storage = storageOrNull()) {
  try {
    const s = normalize(settings);
    if (!storage) return false;
    if (JSON.stringify(s) === JSON.stringify(DEFAULTS)) storage.removeItem(STORAGE_KEY);
    else storage.setItem(STORAGE_KEY, JSON.stringify(s));
    return true;
  } catch {
    return false;
  }
}
