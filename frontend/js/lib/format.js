// 표시 도우미: 값을 고치거나 계산하지 않고 '보기 좋게만' 한다(숫자 대조는 서버가 이미 끝냈다).

// 큰 정수에만 쉼표를 넣는다. 연도(2024)·시각·번호는 쉼표가 붙으면 틀려 보이므로 열 이름으로 제외한다.
const NO_COMMA_COLUMN = /(^|_)(id|no|code|year|month|day|hour|date|zip)(_|$)|번호|코드|연도|년도|시각|일자/i;
const COMMA_FROM = 10000;

/** 0~23시를 사람이 읽는 12시간 표기로(0시 오전 12시, 12시 오후 12시). 범위 밖이면 null. */
export function hourLabel(hour) {
  if (!Number.isInteger(hour) || hour < 0 || hour > 23) return null;
  if (hour === 0) return "오전 12시";
  if (hour === 12) return "오후 12시";
  return hour < 12 ? `오전 ${hour}시` : `오후 ${hour - 12}시`;
}

const HOUR_COLUMN = /(^|_)hour(_|$)/i;

/** 값 열의 한글 이름에서 단위(대, 명, 건)를 짐작한다. 모르면 빈 글자. 값은 바꾸지 않고 뒤에 붙여 읽기 쉽게만 한다. */
export function unitOf(label) {
  const text = String(label ?? "");
  if (/(대수|입차|출차|차량|주차)/.test(text)) return "대";
  if (/(이용자|인원|회원|방문|참가)/.test(text)) return "명";
  if (/(건수|건$)/.test(text)) return "건";
  return "";
}

/** 표의 한 칸을 글자로. null은 '-', 큰 정수는 쉼표, 나머지는 서버 값 그대로. */
export function formatCell(column, value) {
  if (value === null || value === undefined) return "-";
  if (HOUR_COLUMN.test(String(column)) && hourLabel(value) !== null) return hourLabel(value);
  if (typeof value === "number") {
    if (Number.isInteger(value) && Math.abs(value) >= COMMA_FROM && !NO_COMMA_COLUMN.test(String(column))) {
      return value.toLocaleString("en-US");
    }
    return String(value);
  }
  if (typeof value === "boolean") return value ? "예" : "아니요";
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}

/** 오른쪽 정렬할 칸인가(숫자). */
export function isNumeric(value) {
  return typeof value === "number" && Number.isFinite(value);
}

/** 서버가 준 '2026-11-30T10:00:00+09:00' 같은 시각에서 날짜(앞 10자)만. 모양이 다르면 null. */
export function dayOf(iso) {
  return typeof iso === "string" && /^\d{4}-\d{2}-\d{2}/.test(iso) ? iso.slice(0, 10) : null;
}
