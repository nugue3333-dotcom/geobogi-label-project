"use strict";
document.addEventListener("DOMContentLoaded", () => {
  const filters = Array.from(document.querySelectorAll("[data-filter]"));
  const cards = Array.from(document.querySelectorAll(".product-card"));
  filters.forEach(button => button.addEventListener("click", () => {
    filters.forEach(item => item.setAttribute("aria-pressed", String(item === button)));
    cards.forEach(card => { card.hidden = button.dataset.filter !== "all" && card.dataset.brand !== button.dataset.filter; });
    const empty = document.querySelector(".empty");
    if (empty) empty.hidden = cards.some(card => !card.hidden);
  }));
  const target = document.getElementById("product-detail");
  if (!target) return;
  const id = new URLSearchParams(location.search).get("id");
  try {
    const products = window.CHAEUMLAB_PRODUCTS;
    if (!Array.isArray(products)) throw new Error("missing products");
    const product = products.find(item => item[0] === id);
    if (!product) { target.innerHTML = '<h1>모델을 찾을 수 없습니다.</h1><p>장비 목록에서 다시 선택해 주세요.</p><a class="button" href="printers.html">프린터 보기</a> <a class="button" href="scanners.html">스캐너 보기</a>'; return; }
    const [,kind,brand,name,image,subtitle,url] = product;
    const title = document.createElement("h1"); title.textContent = name;
    target.innerHTML = '<div class="detail-grid"><div class="product-image"><img alt=""></div><div class="detail-box"><span class="eyebrow"></span><div class="title-slot"></div><p class="subtitle"></p><div class="detail-note">공식 라인업 참고 모델입니다. 실제 취급·재고·구성품, 모델별 사양과 지원 조건은 확인 후 안내합니다.</div><p>사용 환경과 연결 방식, 라벨 또는 읽을 바코드를 확인해 주세요.</p><a class="button" href="consult.html">구매 상담 안내 ↗</a> <a class="official" target="_blank" rel="noopener noreferrer">제조사 자료 ↗</a></div></div>';
    target.querySelector('.title-slot').append(title);
    target.querySelector('.eyebrow').textContent = brand + ' · 공식 라인업 참고';
    target.querySelector('.subtitle').textContent = subtitle;
    const img=target.querySelector('img'); img.src='assets/'+image; img.alt=brand+' '+name+' 참고 이미지';
    target.querySelector('.official').href=url;
  } catch (_) { target.innerHTML='<h1>모델 정보를 불러오지 못했습니다.</h1><p>잠시 후 다시 시도하거나 목록에서 확인해 주세요.</p><a class="button" href="printers.html">프린터 보기</a> <a class="button" href="scanners.html">스캐너 보기</a>'; }
});
