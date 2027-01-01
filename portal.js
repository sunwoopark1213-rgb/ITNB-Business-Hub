const $ = (s) => document.querySelector(s);
const editor = $("#editor"),
  form = $("#editor form");
function edit(row = {}) {
  form.reset();
  for (const key of ["id", "version", "previous"])
    form.elements.namedItem(key).value = "";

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
  if ($("#discount")) $("#discount").dataset.base = row["판매가"] || "";
  if ($("#margin")) form.elements["수량"].dispatchEvent(new Event("input",{bubbles:true}));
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
      (b.onclick = () =>
        confirm(
          b.value === "입금 취소"
            ? "이 입금을 취소하고 잔액에 다시 더할까요? 같은 번호는 다시 사용할 수 없습니다."
            : b.value === "취소"
              ? "납품과 청구 기록을 함께 취소할까요?"
              : "선택한 내역을 목록과 집계에서 제외할까요?",
        )),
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
    const discount = $("#discount"),
      cost = Number(f["매입가"].value) + Number($("#extra").value),
      rate = $("#margin");
    if (e.target === f["판매가"]) {
      rate.value = "";
      discount.value = "";
      discount.dataset.base = e.target.value;
    }
    if (rate.value && !cost) {
      discount.dataset.base = "";
      f["판매가"].value = "";
    }
    if (rate.value && rate.validity.valid && cost)
      discount.dataset.base = Math.ceil(
        (cost * 1000) / (1000 - Math.round(rate.value * 10)),
      );
    if (discount.dataset.base && discount.validity.valid)
      f["판매가"].value = Math.round(
        (Number(discount.dataset.base) *
          (1000 - Math.round(discount.value * 10))) /
          1000,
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
document.querySelectorAll(".duplicate").forEach(
  (b) =>
    (b.onclick = () => {
      let row = JSON.parse(b.dataset.row);
      row.previous = row.id;
      delete row.id;
      if (row.계약명) {
        row.상태 = "유효";
        row.개시일 = "";
        row.종료일 = "";
      } else {
        row.시리얼 = "";
        row.설치일 = "";
      }
      edit(row);
    }),
);
document
  .querySelectorAll(".post")
  .forEach(
    (f) =>
      (f.onsubmit = () =>
        confirm(
          "전체 견적 품목을 실제 " + f.elements.side.value + "으로 등록할까요?",
        )),
  );
const tips = {
  "문서 작업실":"Excel 견적서를 올려 금액을 확인하고 서류 초안을 만드세요.",
  "거래 관리":"프로젝트, 거래처, 계약을 한곳에서 관리합니다.",
  "대금 관리":"미청구, 미수금과 거래 원장을 확인합니다.",
  "단가 비교":"같은 모델의 공급사별 가격과 기준일을 확인합니다.",
  설정:"비밀번호와 권한에 따른 운영 메뉴를 확인합니다.",
  "거래 원장":
    "증빙을 확인한 매입, 매출과 비용을 부가세 제외 금액으로 등록합니다.",
  "운영 관리": "백업 상태와 로그인·변경 내역을 확인합니다.",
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
  if ($("#quick")) $("#quick").hidden = n >= 0;
  $("#prev").hidden = n <= 0;
  if (!guide.open) guide.show();
  const a = links[n];
  if (a) {
    a.classList.add("focus");
    a.scrollIntoView({ block: "nearest", inline: "center" });
  }
  $("#guide h2").textContent = a
    ? n + 1 + " / " + links.length + "　" + a.textContent
    : $("#quick")
      ? "서버 두 대를 판매해 볼까요?"
      : "처음 오셨나요?";
  $("#guide p").textContent = a
    ? tips[a.textContent]
    : $("#quick")
      ? "연습용 견적이 준비돼 있어요. 아래 실습을 누르면 납품, 청구, 입금 순서로 안내합니다. 실제 고객에게 발송되는 문서는 없습니다."
      : "처음엔 홈의 업무 안내를 따라 한 건을 처리해 보세요. 메뉴마다 어떤 일을 하는지 살펴보려면 아래 ‘사용법 둘러보기’를 누르세요.";
  $("#next").textContent =
    n === links.length - 1 ? "완료" : a ? "다음" : "사용법 둘러보기";
  (n < 0 && $("#quick") ? $("#quick button") : $("#next")).focus({
    preventScroll: true,
  });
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
$("#prev").onclick = () => show(Math.max(0, i - 1));
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && guide.open) stop();
});
if ($("#quick")) $("#quick").onsubmit = stop;
if (document.currentScript.dataset.home === "yes") {
  try {
    if (!localStorage.getItem(key)) show(-1);
  } catch {}
}
if (location.hash === "#new" && editor && $("#add")) {
  stop();
  edit();
  history.replaceState(null, "", location.pathname + location.search);
}
document.querySelectorAll(".lead").forEach(
  (b) =>
    (b.onclick = () =>
      edit({
        사업: b.dataset.pid,
        제안명: b.dataset.title,
        다음활동: b.dataset.reason,
        상태: "검토",
      })),
);
const batch = $("#batch");
if (batch) {
  const report = $("#report"),
    review = $("#review"),
    commit = $("#commit");
  function clearPreview() {
    commit.hidden = true;
    review.replaceChildren();
    report.textContent = "";
    commit.elements.namedItem("confirm").value = "";
  }
  batch.onchange = clearPreview;
  batch.onsubmit = async (e) => {
    e.preventDefault();
    clearPreview();
    const body = new FormData(batch);
    batch.querySelector("button").disabled = true;
    batch.querySelector("input").disabled = true;
    report.textContent = "행별 필수값과 중복을 확인하고 있어요.";
    try {
      const response = await fetch(batch.action, { method: "POST", body });
      if (response.redirected) throw Error("로그인 상태를 확인하세요.");
      const d = await response.json();
      if (!response.ok) throw Error(d.error || "파일을 확인하세요.");
      const table = document.createElement("table");
      [d.keys, ...d.preview].forEach((row, i) => {
        const tr = table.insertRow();
        row.forEach((value) => {
          const cell = document.createElement(i ? "td" : "th");
          cell.textContent = value;
          tr.append(cell);
        });
      });
      review.append(table);
      commit.elements.namedItem("confirm").value = d.token;
      commit.hidden = false;
      report.textContent =
        d.preview.length +
        "건을 확인했습니다. 아래 저장을 누르면 반영됩니다. (10분 이내)";
    } catch (err) {
      report.textContent =
        err instanceof SyntaxError
          ? "파일 크기와 연결을 확인해 주세요."
          : err.message;
    } finally {
      batch.querySelector("input").disabled = false;
      batch.querySelector("button").disabled = false;
    }
  };
  commit.onsubmit = () => {
    commit.querySelector("button").disabled = true;
  };
}

// Keep the active form in memory on contention. Never replay a payment automatically.
document.addEventListener("submit", async (event) => {
  const target = event.target;
  if (event.defaultPrevented || !target.matches("#settle form, #editor form, form.post")) return;
  event.preventDefault();
  if (target.dataset.busy) return;
  const fields = new FormData(target, event.submitter);
  target.dataset.busy = "1";
  let message = target.querySelector("[data-status]");
  if (!message) {
    message = document.createElement("p");
    message.dataset.status = "1";
    message.setAttribute("role", "alert");
    target.append(message);
  }
  message.textContent = "저장 중입니다…";
  try {
    const result = await fetch(target.getAttribute("action") || location.href, {
      headers: {"X-Hub-Form": "1"}, method: "POST", body: fields
    });
    if (result.status === 503) {
      message.textContent = "저장소가 응답하지 않습니다. 입력값을 유지했어요. 처리 내역을 확인한 뒤 다시 시도하세요.";
      return;
    }
    if (result.headers.get("Content-Type")?.includes("application/json")) {
      const next = new URL((await result.json()).next, location.origin);
      if (next.origin === location.origin) {
        location.assign(next.href);
        return;
      }
    }
    const html = await result.text();
    const error = new DOMParser().parseFromString(html, "text/html").querySelector(".error,main h2");
    message.textContent = error?.textContent || "권한과 입력 내용을 확인하세요.";
  } catch {
    message.textContent = "연결이 끊겼습니다. 중복 등록을 피하려면 처리 내역을 먼저 확인하세요.";
  } finally {
    delete target.dataset.busy;
  }
});

// Keep the navigation still. Animate only the first visible groups on a new menu.
function revealMenu() {
  const active = document.querySelector("nav [aria-current]");
  if (active) active.scrollIntoView({ block: "nearest", inline: "nearest", behavior: "instant" });
  if (matchMedia("(prefers-reduced-motion: reduce)").matches ||
      !Element.prototype.animate || location.hash ||
      performance.getEntriesByType("navigation")[0]?.type !== "navigate") return;
  const from = document.referrer && new URL(document.referrer);
  if (from && from.origin === location.origin && from.pathname === location.pathname &&
      from.searchParams.get("page") === new URLSearchParams(location.search).get("page")) return;
  const groups = document.querySelectorAll(
    "main > :is(h1,section,.tools,.practice,.hint), main > :is(.cards,.split) > *"
  );
  let index = 0;
  for (const group of groups) {
    if (index === 7 || group.getBoundingClientRect().top >= innerHeight) break;
    if (!group.offsetHeight) continue;
    group.animate([
      {opacity: 0.3, transform: "translateY(9px)"},
      {opacity: 1, transform: "translateY(0)"}
    ], {duration: 220, delay: index++ * 24, easing: "cubic-bezier(.22,.8,.28,1)", fill: "backwards"});
  }
}
revealMenu();

const deliveryPreview = $("#delivery-preview");
if (deliveryPreview) {
  const delivery = deliveryPreview.closest("form");
  const prior = Number(deliveryPreview.dataset.prior);
  const vat = net => Math.floor((net + 5) / 10);
  function previewDelivery() {
    const quantities = [...delivery.querySelectorAll("[data-price]")];
    if (quantities.some(q => !q.validity.valid)) {
      deliveryPreview.textContent = "잔여 수량 범위 안에서 정수로 입력하세요.";
      return;
    }
    const net = quantities.reduce((sum,q) => sum + Number(q.dataset.price) * q.valueAsNumber, 0);
    const tax = vat(prior + net) - vat(prior);
    const won = n => n.toLocaleString("ko-KR") + "원";
    deliveryPreview.textContent = net
      ? `이번 납품 · 공급가액 ${won(net)} + 부가세 ${won(tax)} = ${won(net+tax)}`
      : "납품 수량을 한 개 이상 입력하세요.";
  }
  delivery.addEventListener("input", previewDelivery);
  previewDelivery();
}

const allMenu = $("#all-menu");
function expandMenu(open) {
  allMenu.setAttribute("aria-expanded", String(open));
  allMenu.textContent = open ? "메뉴 닫기 −" : "전체 메뉴 ＋";
  if (!open) {
    const nav = $("#menu"), active = nav.querySelector("[aria-current]");
    if (active) nav.scrollLeft = active.offsetLeft - nav.offsetLeft - 10;
  }
}
allMenu.onclick = () => expandMenu(allMenu.getAttribute("aria-expanded") !== "true");
$("#tour").addEventListener("click", () => expandMenu(false));
document.addEventListener("keydown", event => {
  if (event.key === "Escape" && allMenu.getAttribute("aria-expanded") === "true") {
    expandMenu(false);
    allMenu.focus();
  }
});

const dropquote = $("#dropquote");
if (dropquote) {
  dropquote.ondragover = event => {
    event.preventDefault();
    dropquote.classList.add("dragging");
  };
  dropquote.ondragleave = () => dropquote.classList.remove("dragging");
  dropquote.ondrop = event => {
    event.preventDefault();
    dropquote.ondragleave();
    const input = dropquote.querySelector("input");
    input.files = event.dataTransfer.files;
    input.setCustomValidity(input.files.length === 1 ? "" : "견적서 하나만 선택하세요.");
    input.reportValidity();
  };
  dropquote.querySelector("input").onchange = event => event.target.setCustomValidity("");
}
if ($("#approve")) {
  const calculate = () => {
    let total = 0, loss = false, complete = true;
    for (const input of document.querySelectorAll("[data-sale]")) {
      const out = input.nextElementSibling;
      const diff = (Number(input.dataset.sale) - input.valueAsNumber) * Number(input.dataset.count);
      if (!input.validity.valid) {
        complete = false;
        out.textContent = "매입 단가를 확인하세요.";
        continue;
      }
      total += diff;
      loss ||= diff < 0;
      out.dataset.negative = String(diff < 0);
      out.textContent = (diff < 0 ? "역마진 " : "차액 ") + diff.toLocaleString("ko-KR") + "원";
    }
    $("#gross-margin").textContent = complete ? "판매액 − 매입액 (부가세·비용 제외)  " + total.toLocaleString("ko-KR") + "원" : "매입가 입력 후 차액을 계산합니다.";
    $("#loss").hidden = !loss;
    $("#loss input").required = loss;
  };
  $("#approve").addEventListener("input", e => {
    if (e.target.hasAttribute("data-sale")) {
      $("#loss input").checked = false;
      $("#approve [name=accept]").checked = false;
    }
    calculate();
  });
  calculate();
}
