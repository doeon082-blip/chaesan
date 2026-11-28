// 첫 화면의 풍경 그림: 올림픽공원의 장소 5곳을 AI로 생성한 일러스트 중 접속할 때마다 하나를 고른다(서버나 외부 사진 없이). 화면에 AI 생성임을 밝힌다.
// 밝은 판과 어두운 판을 파일로 따로 둔다(서버 CSP가 SVG 안의 인라인 style을 막으므로 속성만 쓴 그림).

export const SCENES = Object.freeze([
  { id: 1, name: "88호수의 정자" },
  { id: 2, name: "세계평화의문" },
  { id: 3, name: "몽촌해자 음악분수" },
  { id: 4, name: "나홀로나무" },
  { id: 5, name: "장미광장" },
]);

/** rand는 0 이상 1 미만의 수를 돌려주는 함수(시험하려고 주입). 범위를 벗어나거나 이상한 값이어도 항상 장면 하나를 돌려준다. */
export function pickScene(rand = Math.random) {
  const r = Number(rand());
  const index = Number.isFinite(r) ? Math.min(SCENES.length - 1, Math.max(0, Math.floor(r * SCENES.length))) : 0;
  return SCENES[index];
}

export const pathOf = (scene, mode) => `img/hero-${scene.id}-${mode}.svg`;

/** 문서의 그림 요소에 고른 장면을 적용한다(경로는 정해진 모양의 내부 파일만). */
export function applyHero(doc, scene = pickScene()) {
  const source = doc.getElementById("hero-source");
  const img = doc.getElementById("hero-img");
  const caption = doc.getElementById("hero-caption");
  if (!source || !img) return scene;
  source.setAttribute("srcset", pathOf(scene, "dark"));
  img.setAttribute("src", pathOf(scene, "light"));
  img.setAttribute("alt", `AI로 생성한 올림픽공원 ${scene.name} 일러스트`);
  if (caption) caption.textContent = `오늘의 풍경: ${scene.name}. AI로 생성한 일러스트입니다.`;
  return scene;
}

/** 화면 모드에 맞게 어두운 판을 쓰는 조건을 바꾼다. 자동이면 기기의 어두운 화면 설정을 따른다. */
export function setHeroTheme(doc, theme) {
  const source = doc.getElementById("hero-source");
  if (!source) return;
  source.setAttribute("media", theme === "dark" ? "all" : theme === "light" ? "not all" : "(prefers-color-scheme: dark)");
}
