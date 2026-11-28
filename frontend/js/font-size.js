// 글자 크기 조절: 문서 루트의 data-size 값(md, lg, xl)만 바꾼다. 크기는 CSS가 정한다(인라인 스타일 없음).
// 선택은 저장하지 않는다(브라우저 저장소를 쓰지 않는 규칙). 새로고침하면 기본 크기로 돌아간다.

export const SIZES = Object.freeze(["md", "lg", "xl"]);

/** 허용된 값이면 그대로, 아니면 기본(md). */
export const normalizeSize = (value) => (SIZES.includes(value) ? value : "md");

/** root: 문서 루트 요소, group: 버튼 묶음(data-size 속성을 가진 button들). */
export function createFontSize(root, group) {
  function apply(size) {
    const next = normalizeSize(size);
    if (next === "md") delete root.dataset.size;
    else root.dataset.size = next;
    for (const button of group.querySelectorAll("button[data-size]")) {
      button.setAttribute("aria-pressed", String(button.dataset.size === next));
    }
    return next;
  }
  group.addEventListener("click", (event) => {
    const button = event.target instanceof Element ? event.target.closest("button[data-size]") : null;
    if (button) apply(button.dataset.size);
  });
  return { apply };
}
