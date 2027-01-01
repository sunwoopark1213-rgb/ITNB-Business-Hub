"use strict";
const el = (id) => document.getElementById(id);
const samples = [
  ["한솔금융/서버 증설/장비 견적서.csv", "Dell PowerEdge R760,10대,5000000"],
  ["한솔금융/서버 증설/검수확인서.txt", "서버 R760 10대 설치 및 검수 완료"],
  ["다온보험/스토리지 교체/발주서.csv", "ME5024,2대"],
  ["다온보험/스토리지 교체/납품 내역.txt", "스토리지 1대 납품, 잔여 1대"],
  ["한솔금융/지점망 개선/구성안.txt", "스위치 C9300 8대"],
];
let docs = [],
  limit = 30,
  generation = 0,
  notice = "";
const norm = (s) => s.normalize("NFC").toLowerCase();
function record(path, body) {
  const parts = path.split("/");
  const name = parts.pop();
  const project = parts.slice(0, 2).join(" / ") || "최상위 폴더";
  const kind =
    ["견적", "발주", "검수", "납품", "계약", "제안"].find((k) =>
      name.includes(k),
    ) || "기타";
  return { name, path, project, kind, body, index: norm(path + " " + body) };
}
function load(rows, label, message = "") {
  docs = rows;
  notice = message;
  el("source").textContent = label;
  el("examples").hidden = label !== "가상 예제 자료";
  for (const field of ["project", "kind"]) {
    const options = [...new Set(rows.map((r) => r[field]))].sort();
    el(field).replaceChildren(
      new Option(field === "project" ? "전체 프로젝트" : "전체 종류", ""),
    );
    for (const v of options) el(field).add(new Option(v, v));
  }
  clearFilters();
}
function clearFilters() {
  for (const id of ["query", "project", "kind"]) el(id).value = "";
  render();
}
function node(tag, text) {
  const n = document.createElement(tag);
  n.textContent = text;
  return n;
}
function render(extend = false) {
  if (!extend) limit = 30;
  const terms = norm(el("query").value).trim().split(/\s+/);
  const matches = docs.filter(
    (d) =>
      ["project", "kind"].every((k) => !el(k).value || el(k).value === d[k]) &&
      terms.every((t) => d.index.includes(t)),
  );
  el("status").textContent =
    notice + "전체 " + docs.length + "건 중 " + matches.length + "건";
  const list = el("results");
  list.replaceChildren();
  if (!matches.length)
    list.append(
      node(
        "p",
        "일치하는 자료가 없습니다. 검색 조건이나 선택한 폴더를 확인하세요.",
      ),
    );
  for (const d of matches.slice(0, limit)) {
    const box = node("details", "");
    const title = node("summary", "");
    title.append(node("span", d.kind), d.name, node("small", d.project));
    const pos = Math.max(0, ...terms.map((t) => norm(d.body).indexOf(t)));
    box.append(
      title,
      node("p", d.path),
      node(
        "div",
        d.body
          ? d.body.slice(Math.max(0, pos - 60), pos + 240)
          : "파일명과 폴더 경로만 검색 가능합니다.",
      ),
    );
    list.append(box);
  }
  el("more").hidden = matches.length <= limit;
}
function demo() {
  generation++;
  load(
    samples.map(([path, body]) => record(path, body)),
    "가상 예제 자료",
  );
}
el("choose").onclick = () => el("folder").click();
el("folder").onchange = async (e) => {
  const files = Array.from(e.target.files);
  e.target.value = "";
  if (!files.length) return;
  const token = ++generation;
  const rows = [];
  let remaining = 8 * 1024 * 1024,
    failed = 0;
  load([], "폴더 읽는 중…");
  for (const f of files) {
    const path = f.webkitRelativePath.split("/").slice(1).join("/");
    if (path.split("/").some((p) => /^(\.|~\$|@eaDir|#recycle)/i.test(p)))
      continue;
    let body = "";
    if (/\.(txt|csv)$/i.test(path) && f.size <= Math.min(remaining, 524288)) {
      remaining -= f.size;
      try {
        const bytes = await f.arrayBuffer();
        try {
          body = new TextDecoder("utf-8", { fatal: true }).decode(bytes);
        } catch {
          body = new TextDecoder("euc-kr").decode(bytes);
        }
      } catch {
        failed++;
      }
    }
    if (token !== generation) return;
    rows.push(record(path, body));
  }
  load(
    rows,
    "내 폴더 · " + files[0].webkitRelativePath.split("/")[0],
    failed ? "본문 읽기 실패 " + failed + "건 · " : "",
  );
};
el("query").oninput = () => render();
el("kind").onchange = el("project").onchange = () => render();
el("more").onclick = () => {
  limit += 30;
  render(true);
};
el("reset").onclick = demo;
el("clear").onclick = clearFilters;
el("examples").onclick = (e) => {
  if (e.target.tagName === "BUTTON") {
    clearFilters();
    el("query").value = e.target.textContent;
    render();
  }
};
demo();
