"use strict";
const el = (id) => document.getElementById(id);
const parser = document.documentElement.dataset.parser === "on";
if (parser)
  el("guide").textContent =
    "고객사 폴더가 모인 상위 폴더를 선택하세요. 이 PC의 Python에서 XLSX·DOCX·PDF를 읽고 브라우저에서 TXT·CSV를 읽습니다.";
if (parser && location.protocol==="https:") {
 el("guide").textContent="선택한 폴더의 XLSX·DOCX·PDF 파일이 사내 서버로 전송됩니다. 공유가 허용된 폴더만 선택하세요. TXT·CSV는 브라우저에서 읽습니다.";
}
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
function record(path, body, note = "") {
  const parts = path.split("/");
  const name = parts.pop();
  const project = parts.slice(0, 2).join(" / ") || "최상위 폴더";
  const kind =
    ["견적", "발주", "검수", "납품", "계약", "제안"].find((k) =>
      name.includes(k),
    ) || "기타";
  return {
    note,
    name,
    path,
    project,
    kind,
    body,
    index: norm(path + " " + body),
  };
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
      node(
        "p",
        d.path + " · " + (d.note || (d.body ? "본문 검색" : "경로 검색")),
      ),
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
    let body = "",
      note = "";
    const ext = f.name.split(".").pop().toLowerCase();
    el("status").textContent =
      "자료 확인 중 " + (rows.length + 1) + " / " + files.length;
    if (["xlsx", "docx", "pdf"].includes(ext)) {
      if (!parser) note = "본문 검색은 start.bat으로 실행하세요";
      else if (f.size > 12 * 1024 * 1024) note = "12 MiB 초과";
      else if (remaining <= 0) note = "본문 검색 용량 초과";
      else
        try {
          const res = await fetch("/read/" + ext, {
            method: "POST",
            body: f,
            signal: AbortSignal.timeout(30000),
          });
          if (!res.ok) throw Error();
          const result = await res.json();
          body = result.body.slice(0, Math.floor(remaining / 2));
          remaining -= body.length * 2;
          if (!result.body) note = "읽을 수 있는 텍스트 없음";
          else if (result.partial || body.length < result.body.length)
            note = "일부 본문 검색";
        } catch {
          failed++;
          note = "본문 읽기 실패 · 암호, 파일 상태 또는 서버를 확인하세요";
        }
    } else if (
      /\.(txt|csv)$/i.test(path) &&
      f.size <= Math.min(remaining, 524288)
    ) {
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
    rows.push(record(path, body, note));
  }
  load(
    rows,
    "내 폴더 · " + files[0].webkitRelativePath.split("/")[0],
    "본문 검색 가능 " +
      rows.filter((r) => r.body).length +
      "건 · " +
      (failed ? "읽기 실패 " + failed + "건 · " : ""),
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
