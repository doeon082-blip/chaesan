// 화면이 그려지기 전에 저장된 화면 설정(글자 크기, 어두운 화면 등)을 문서 루트에 적용한다(깜빡임 방지). 모든 페이지가 <head>에서 먼저 불러온다.
// 저장소 읽기만 한다. 값은 아래 허용 목록에 있는 것만 속성으로 적용하고, 저장소가 막혀 있거나 값이 이상하면 아무것도 하지 않는다.
// 허용 값은 settings.js의 OPTIONS와 같아야 한다(테스트가 비교).
(function () {
  try {
    var raw = localStorage.getItem("chaesan.settings.v1");
    if (!raw) return;
    var saved = JSON.parse(raw);
    var allowed = { size: ["lg", "xl"], theme: ["light", "dark"], contrast: ["high"], spacing: ["wide"], motion: ["reduce"] };
    var root = document.documentElement;
    for (var key in allowed) {
      if (Object.prototype.hasOwnProperty.call(saved, key) && allowed[key].indexOf(saved[key]) > -1) root.setAttribute("data-" + key, saved[key]);
    }
  } catch (e) {
    /* 저장소를 쓸 수 없으면 기본 설정으로 보인다 */
  }
})();
