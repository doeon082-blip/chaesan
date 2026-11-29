// 자료 제공 기관(한국체육산업개발) 로고 표시: frontend/img/kspo-ci.svg 또는 kspo-ci.png 파일이 있을 때만 상단에 "자료 제공"과 함께 보인다.
// 파일은 기관이 공개한 로고를 사용 허락을 확인한 뒤 사용자가 직접 넣는다(채산이 만들거나 흉내 내지 않는다). 없으면 아무것도 보이지 않는다.

export const CANDIDATES = Object.freeze(["img/kspo-ci.svg", "img/kspo-ci.png"]);

/** 이 경로가 허용된 로고 파일 이름인가(img/ 아래 정해진 이름만). */
export const isCiPath = (path) => CANDIDATES.includes(path);

/** 후보 파일을 차례로 불러 보고 처음 성공한 것을 보인다. 모두 실패하면 슬롯은 숨겨진 채로 둔다. */
export function showCi(doc, loadImage = (src) => new Promise((resolve) => { const probe = new Image(); probe.onload = () => resolve(true); probe.onerror = () => resolve(false); probe.src = src; })) {
  const slot = doc.getElementById("ci-slot");
  const img = doc.getElementById("ci-img");
  if (!slot || !img) return Promise.resolve(null);
  const next = async (i) => {
    if (i >= CANDIDATES.length) return null;
    if (await loadImage(CANDIDATES[i])) {
      img.setAttribute("src", CANDIDATES[i]);
      slot.hidden = false;
      return CANDIDATES[i];
    }
    return next(i + 1);
  };
  return next(0);
}
