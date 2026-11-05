# 채움랩 스마트스토어 개점 준비 · 판매 페이지 검토 시안

2026-10-30 Asia/Seoul. 실제 네이버 상품 등록이 아닌 비공개 검토용 사이트.

## 실행 및 확인

정적 HTML/CSS/JS로 별도 의존성이나 프로덕션 번들 빌드 없음.

```powershell
python -m http.server 8765 --bind 127.0.0.1 --directory dist
node --check dist/app.js
```

`dist/index.html`: 판매 상세페이지 및 구성 선택. `dist/report.html`: 개점 준비 보고서.
매입가와 판매가는 입력하지 않는다. 소프트웨어/하드웨어 릴리스 파일을 변경하지 않는다.

## 장비 판매 중심 시안 (2026-11-05)

메인과 프린터·스캐너·소모품·상품 상세·고객지원·구매 상담 화면으로 재구성했다.
메인에는 실제 고객 매뉴얼 화면을 이용한 라벨 디자이너 선택 패키지 소개를 포함한다.
`products.json`과 `products.js`는 공식 라인업 참고용이며 확정 재고가 아니다.
실제 상담 채널·스마트스토어 주문·결제는 연결되지 않았고, 모델별 사용 가능 여부와
제조사 사진의 상업 이용 권한은 판매 전 확인해야 한다.

검증: `python verify_static.py`, `python verify_equipment.py`, `node --check dist/equipment.js`.

2026-11-05 시안은 큰 타이포와 색상 도형, 메뉴와 스크롤 진입 효과를 추가했다.
`dist/redesign.css`와 `dist/redesign-motion.js`가 담당한다. 키보드 Escape로 메뉴를
닫을 수 있으며, 모션 축소 설정에서는 도형을 즉시 표시한다. 기능 검증에는
`python verify_static.py`와 `node --check dist/redesign-motion.js`를 사용한다.

메인 뒤의 상품 구성, 프로그램, 구매 안내와 FAQ도 같은 디자인으로 통일했다.
상세 구간 스타일은 `dist/redesign-detail.css`, 보고서 웹 화면은 `dist/report.css`에 둔다.

## 검토 조건

- 사업자·계좌·개인정보 원본을 저장하거나 사이트로 전송하지 않음.
- 주문/결제/톡톡 문의 접수/상품 공개 연결 없음.
- 사진은 BIXOLON XD3-40 구성 참고. 로컬 기존 자산으로 원본 상업사용권 미확인. 공개 판매 전 공급사 이미지 허용 확인 필요.
- 기존 매뉴얼 도구 화면은 화면 예시이며 최종 릴리스 전체 화면과 동일하다는 주장 없음.
- 제조사 표기는 상담 후보이며 승인된 SKU나 전 모델 호환 약속이 아님.
- 상품명·가격·배송·라이선스·지원·교환/반품·필수고시 확정 후 판매자센터에서 실제 등록.

## 출처

- 로고: 기존 프로젝트 `개발소스/assets/brand/chaeumlab_logo_header_2x.png`
- 프로그램 화면: 고객배포 `20261028_01/docs/고객용_매뉴얼/_generated/designer-toolbar-focus.png`
- 참고 프린터: 기존 `sales-page/assets/catalog/official/bixolon-xd3-40.png`. 제품 존재 확인: https://www.bixolon.com/product_view.php?idx=193
- 기능 문구: 고객배포 `설치_및_사용_메뉴얼.txt`.
- 공식 행정/네이버 출처는 보고서 각 항목에 수록.
