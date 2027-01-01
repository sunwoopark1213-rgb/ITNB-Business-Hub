const $ = (s) => document.querySelector(s);
const editor = $("#editor"),
  form = $("#editor form");
function edit(row = {}) {
  form.reset();
  for (const key of ["id", "version"]) form.elements.namedItem(key).value = "";

  for (const [key, value] of Object.entries(row)) {
    const field = form.elements.namedItem(key);
    if (field) field.value = value;
  }
  for (const key of ["회사명", "구분"]) {
    const field = form.elements.namedItem(key);
    if (field && row.id && key === "회사명") field.readOnly = true;
    else if (field) field.readOnly = false;
  }
  if ($("#margin")) $("#estimate").textContent = "";
  editor.showModal();
}
$("#add")?.addEventListener("click", () => edit());
$("#cancel")?.addEventListener("click", () => editor.close());
document
  .querySelectorAll(".edit")
  .forEach((b) => (b.onclick = () => edit(JSON.parse(b.dataset.row))));
document
  .querySelectorAll(".remove")
  .forEach(
    (b) =>
      (b.onclick = () => confirm("선택한 내역을 목록과 집계에서 제외할까요?")),
  );
if ($("#margin")) {
  const f = form.elements;
  $("#price").onchange = (e) => {
    const choice = e.target.selectedOptions[0];
    if (!choice.value) return;
    f["모델·규격"].value = choice.dataset.model;
    f["매입가"].value = choice.dataset.cost;
    f["매입가"].dispatchEvent(new Event("input", { bubbles: true }));
  };
  form.oninput = (e) => {
    const cost = Number(f["매입가"].value),
      rate = $("#margin");
    if (e.target === f["판매가"]) rate.value = "";
    if (rate.value && rate.validity.valid && cost)
      f["판매가"].value = Math.ceil(
        (cost * 1000) / (1000 - Math.round(rate.value * 10)),
      );
    const price = Number(f["판매가"].value);
    $("#estimate").textContent = price
      ? "예상 이익 " +
        ((price - cost) * Number(f["수량"].value)).toLocaleString() +
        "원 · 이익률 " +
        (((price - cost) / price) * 100).toFixed(1) +
        "%"
      : "";
  };
}
const tips = {
  홈: "갱신할 계약과 진행 중인 프로젝트를 확인하세요.",
  거래처:
    "고객사와 공급사를 먼저 등록합니다. 직원은 등록된 목록을 조회할 수 있습니다.",
  프로젝트:
    "고객사와 담당 계정을 선택하세요. 사업명을 누르면 관련 자료를 한 곳에서 볼 수 있습니다.",
  장비: "프로젝트와 시리얼 번호로 설치 장비를 관리하세요.",
  계약: "유효 계약은 종료 90일 전부터 홈에 표시됩니다.",
  "영업 기회": "다음 활동과 예정일을 기록하세요.",
  "자료 검색": "PC의 고객사 폴더에서 견적과 검수 자료를 찾습니다.",
  "매입 단가": "동일 규격의 공급사 가격과 기준일을 비교합니다.",
  견적: "품목을 등록하고 고객용 Excel을 내려받아 금액을 확인하세요.",
  "경영 현황": "프로젝트별 예상 매출과 이익을 확인합니다.",
  "NAS 검색": "설정한 공용 폴더의 색인을 검색합니다.",
  계정: "직급과 별도로 업무 권한을 지정합니다.",
};
const guide = $("#guide"),
  links = [...document.querySelectorAll("nav a")],
  key = "hub.guide." + document.currentScript.dataset.user;
let i = -1;
function show(n) {
  links.forEach((a) => a.classList.remove("focus"));
  i = n;
  if (!guide.open) guide.show();
  const a = links[n];
  if (a) {
    a.classList.add("focus");
    a.scrollIntoView({ block: "nearest", inline: "center" });
  }
  $("#guide h2").textContent = a
    ? n + 1 + " / " + links.length + "　" + a.textContent
    : "처음 오셨나요?";
  $("#guide p").textContent = a
    ? tips[a.textContent]
    : "업무 메뉴를 순서대로 살펴보세요. 언제든 사용법 둘러보기로 다시 시작할 수 있습니다.";
  $("#next").textContent =
    n === links.length - 1 ? "완료" : a ? "다음" : "사용법 둘러보기";
  $("#next").focus({ preventScroll: true });
}
function stop() {
  links.forEach((a) => a.classList.remove("focus"));
  guide.close();
  try {
    localStorage.setItem(key, "1");
  } catch {}
}
$("#tour").onclick = () => {
  window.scrollTo(0, 0);
  show(0);
};
$("#next").onclick = () => (i === links.length - 1 ? stop() : show(i + 1));
$("#stop").onclick = stop;
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && guide.open) stop();
});
if (document.currentScript.dataset.home === "yes") {
  try {
    if (!localStorage.getItem(key)) show(-1);
  } catch {}
}
