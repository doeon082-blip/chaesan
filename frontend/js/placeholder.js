// 입력창의 흐린 예시 문구: 사용자가 '이렇게 물어보면 되는구나' 하고 따라 하도록 예시 질문을 돌려 가며 보여 준다.
// 글자는 placeholder 속성(= 입력값이 아님)에만 넣으므로 전송되지 않고 저장되지 않는다.

/** 예시 질문을 못 읽었을 때 쓰는 기본 문구(안내 카드의 예시와 같은 종류). */
export const FALLBACK_HINTS = Object.freeze([
  "한체산은 언제 설립됐어?",
  "올림픽공원 주차 요금 알려줘",
  "올림픽공원 새 소식을 알려줘",
  "한체산 사전정보공표 자료는 모두 몇 건이야?",
]);

/** i번째 문구: 목록을 돌아가며 '예) …' 꼴로 만든다. 빈 목록이면 기본 문구를 쓴다. */
export function hintAt(questions, i) {
  const list = questions.filter((q) => typeof q === "string" && q.trim()).slice(0, 12);
  const pool = list.length ? list : FALLBACK_HINTS;
  return `예) ${pool[((i % pool.length) + pool.length) % pool.length]}`;
}

/**
 * 입력창이 비어 있고 포커스가 없을 때만 문구를 바꾼다(타자 치는 중에 시선을 빼앗지 않는다).
 * 돌려주는 값: { setQuestions(list), setRotating(on), stop() }
 */
export function startRotatingHint(input, intervalMs = 4000) {
  let questions = [];
  let i = 0;
  let rotating = true;
  const show = () => {
    input.placeholder = hintAt(questions, i);
  };
  show();
  const timer = setInterval(() => {
    if (rotating && input.value === "" && document.activeElement !== input) {
      i += 1;
      show();
    }
  }, intervalMs);
  return {
    setQuestions(list) {
      questions = list;
      show();
    },
    setRotating(on) {
      rotating = Boolean(on);
    },
    stop: () => clearInterval(timer),
  };
}
