"use strict";
(() => {
  const configs = {
    label: { title: "프린터 + 라벨 프로그램", note: "프린터 모델, 라벨 규격, 소모품, 설치지원 범위를 확정한 뒤 등록합니다." },
    scan: { title: "프린터 + 프로그램 + 스캐너", note: "프린터·스캐너 모델과 입력 방식, 프로그램 연결 범위를 함께 확인한 뒤 등록합니다." },
    software: { title: "라벨 프로그램 단독", note: "기존 장비 호환과 사용 PC 수·기간을 확인하고, 네이버의 판매 방식·카테고리 확인 후 등록을 검토합니다." }
  };
  const options = Array.from(document.querySelectorAll('input[name="package"]'));
  const title = document.getElementById("selected-title");
  const note = document.getElementById("selected-note");
  const status = document.getElementById("status");
  let statusTimer;
  function updateSelection(value) {
    const config = configs[value];
    if (!config) return;
    options.forEach(option => { option.checked = option.value === value; });
    title.textContent = config.title;
    note.textContent = config.note;
  }
  options.forEach(option => option.addEventListener("change", () => updateSelection(option.value)));
  document.querySelectorAll("[data-select]").forEach(button => button.addEventListener("click", () => {
    updateSelection(button.dataset.select);
    document.getElementById("configuration").scrollIntoView({ behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth" });
    options.find(option => option.checked)?.focus({ preventScroll: true });
  }));
  document.getElementById("view-reference").addEventListener("click", event => {
    const panel = document.getElementById("reference-note");
    panel.hidden = !panel.hidden;
    event.currentTarget.setAttribute("aria-expanded", String(!panel.hidden));
  });
  document.getElementById("view-reference").setAttribute("aria-expanded", "false");
  document.getElementById("view-reference").setAttribute("aria-controls", "reference-note");
  document.getElementById("download-selection").addEventListener("click", () => {
    const selected = options.find(option => option.checked)?.value || "label";
    const config = configs[selected];
    const content = ["채움랩 구성 검토 메모", "작성 기준: 2026-10-30 (Asia/Seoul)", "", `선택 구성: ${config.title}`, config.note, "", "판매가:", "", "프린터 모델:", "스캐너 모델:", "라벨 규격(mm):", "PC 운영체제:", "연결 방식:", "설치지원 범위:", "프로그램 이용조건:", "", "이 문서는 구성 검토용이며 주문서가 아닙니다. 금액과 구매 조건은 미정입니다."].join("\r\n");
    const blob = new Blob(["\uFEFF", content], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = "채움랩_선택구성_검토메모.txt";
    anchor.click();
    setTimeout(() => URL.revokeObjectURL(url), 1500);
    status.textContent = "선택한 구성의 검토 메모를 다운로드했습니다.";
    status.classList.add("visible");
    clearTimeout(statusTimer);
    statusTimer = setTimeout(() => status.classList.remove("visible"), 3500);
  });
})();
