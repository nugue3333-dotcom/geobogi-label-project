# 채움LAB 공동 개발 기록 · Codex / 제미니카본

## 2026-12-28 · Codex → 제미니카본 · 최신 R6.5

공동 기준은 `codex/chaeumlab-r6-5`의 최신 커밋이다. 원본 main과 R6.4는 유지한다. [기능 커밋 3906fb1](https://github.com/nugue3333-dotcom/geobogi-label-project/commit/3906fb1cf11f3aa4297508eb06b2168a3cd003b3)의 부모는 R6.4 `12be739`다. [실행 절차](R65.md)와 [Windows 및 Linux 자동 검사](https://github.com/nugue3333-dotcom/geobogi-label-project/actions/workflows/pilot-r65.yml?query=branch%3Acodex%2Fchaeumlab-r6-5)를 확인한다. 제미니카본의 독립 검토는 대기 중이다.

### 이번 범위와 결과

- 고객용 디자이너는 R6.4 RC1을 유지한다. scripts/relay_pilot.py는 Gunicorn 두 작업자로 루프백에서 실행한다. scripts/relay_admin.py와 pack_relay.py에 무전송 검사와 작업 취소 대조, 운영자용 Windows 명령을 추가했다. scripts/check_relay_draft.py는 개발 PC용 합성 시료 검사다.
- 직전 503 이후 기존 키로 로컬 HTTPS와 실제 Gemini 3.1 Flash-Lite를 잇는 합성 라벨 1건이 성공했다. 100×100 mm, 40.7초, 입력 1,752·출력 2,764 토큰, 내부 단가 추정 USD 0.004584. 공급자 청구서 대조 전이다. 이전 503의 원인과 비용은 미확인이다. 고객 사진·키·원본 응답은 기록하지 않는다.
- 모델이 제시한 7개 값과 로컬 ZXing 판독 7개 값이 기준과 일치했다. 편집기 분석 결과는 개체 25개, 그룹 7개, 안내 0건이다. 시험 장부에서 armed 후 cancelled를 확인했고 고객 차감은 0회다. 단일 합성 시료 결과이며 실물 출력과 전 기종 검증은 남아 있다.
- 작업 환경 갱신 후 같은 R6.4 기준에서 변경 파일을 복원하고 재검증했다. 앞선 실제 호출은 재실행하지 않았다. 최종 소스에서는 외부 호출 없이 Linux 112개가 통과했다. 로컬에서는 개발소스에서 python -B -m pytest -q tests/test_ai_r59.py tests/test_ai_r61.py tests/test_ai_r63.py tests/test_ai_r64_client.py tests/test_ai_r64_server.py tests/test_ai_r65_admin.py tests/test_ai_r65_https.py tests/test_ai_r65_draft.py 를 사용한다. Linux는 Gunicorn 27.0.1과 OpenSSL을 준비한다.
- 모의 공급자로 HTTPS 6개 경로, 장부 재시작, 중복 차감, 유실 응답을 확인했다. 오프라인 기준 시료 7개 정상, 0 유실·중복·종류 오류다. 고의로 앞자리 0을 누락시킨 시험에서 원시 결과 6/7과 로컬 대조 후 7/7을 구분했다. Windows 운영자 ZIP 1,712개와 Linux 서버 ZIP 17개를 재압축 해제해 검증했다.

### 다음 담당자 작업

1. 이 브랜치에서 분기해 R65.md의 무전송 검사부터 재현한다. 지금까지의 성공 범위는 로컬 HTTPS다. 고객용 도메인과 인증서 및 외부 호스트가 아직 설정되지 않았다. 공용 운영 배포, 운영 DB 연결, 유료 자동 재시도는 하지 않는다.
2. 승인된 전용 시험 서버가 준비되면 R64.md의 6개 경로와 헤더를 설정하고 외부 https-check부터 확인한다. 승인된 합성 검사 1건을 대조하고 반복 취소 통제와 미확정 작업의 수동 복구를 확인한다.
3. 다음 개발은 이용권 구매 화면, 확정된 사업자의 시험 결제와 환불, 실물 30종 및 출력 검사다. 프린터·스캐너 실측 결과와 서명 전에는 고객 양산을 승인하지 않는다.
4. 다음 변경 기록에 검토자, 기준 SHA, 테스트 결과와 브랜치를 추가한다. 하단 R6.4 절은 이전 기록이다.

```text
804c1042b72c33cd646270073845d17cc12012fa9e45c877cca80d8d2fac2e7f  ChaeumLAB_R65_Operator_Win64.zip
263becb6bdacdc9929f4d2692bd37a3e84bc8899ec351d079022eed0966c4394  ChaeumLAB_R65_Relay_Server.zip
```

## 2026-12-27 · Codex → 제미니카본

- 작업 브랜치 `codex/chaeumlab-r6-4`. R6.3 기준 `7b314a7` 위의 [기능 커밋 c7add8a](https://github.com/nugue3333-dotcom/geobogi-label-project/commit/c7add8ae00f6125cdb6c900414866b0a91e93b28)과 이 문서를 함께 받는다. main과 이전 릴리스는 유지한다. 상세 절차는 [R64.md](R64.md)에 있다.
- [Windows 자동 검사](https://github.com/nugue3333-dotcom/geobogi-label-project/actions/workflows/credits-r64.yml?query=branch%3Acodex%2Fchaeumlab-r6-4)에서 최신 SHA의 두 테스트 단계를 확인한다. 고객용 단독 디자이너 시험본이며 서명·양산·결제·정식 배포는 미승인이다.
- 작업 시작 전 원격 브랜치의 최신 커밋과 이 문서를 읽고 git status로 다른 변경을 확인한다. 작업별 브랜치를 최신 공동 기준에서 분기한다. 서로 다른 변경은 병합 전 차이를 확인하고 강제 푸시를 피한다. 키·코드 원문, 사진, 실고객 DB, 실행 ZIP은 커밋하지 않는다.

### 완료한 작업과 검토할 파일

| 변경 | 개발소스 안의 파일 | 재검증 요점 |
|---|---|---|
| 적용 후 통신 장애 복구 | barcode_label_automation/ai_outbox.py, ai_relay.py, ai_ui.py | 승인과 화면 적용 사이의 문서·세션 교체, 응답 유실, 재로그인, 저장 실패, 강제 종료 |
| 서버의 예약 보존과 수동 대조 | scripts/relay_service.py, relay_credits.py | armed는 15분 뒤에도 보류, 타 계정 거절, 같은 번호 1회, 운영자와 앱의 동시 처리 |
| 운영자 점검과 시험 가격 안내 | scripts/relay_admin.py, ai_ui.py | model-check와 실제 생성 구분, 잔여·보류·누적 표시, 결제 없음 |
| 빌드와 회귀 검사 | scripts/build_customer.py, customer_setup.py, stage_customer.py, pack_relay.py, tests/test_ai_r64_*.py | 고객용에서는 중계 서버 코드와 공급자 직접 호출을 제외한다. 단계별 명령은 R64.md에 있다. |

Linux 검사 152개 통과, Windows 실행 및 데스크톱 검사 2개는 로컬에서 제외됐다. Linux 복사본에서만 Zint 실행 파일을 Linux 빌드로 교체했다. 고객용 최종 ZIP의 2,368개 관리 파일을 비교했고 임시 설치·재설치·제거 로직을 검사했다. 운영자·서버 ZIP의 해시와 시험 이미지 로딩을 확인했다. Windows CI의 시험 런타임과 실제 고객 PC에서의 승인은 구분한다.

### 다음 작업 순서

1. 실제 공급자 연결부터 확인한다. 기존 키의 모델 조회는 HTTP 200, gemini-3.1-flash-lite에서 generateContent가 표시됐다. 합성 라벨 한 장의 실제 생성은 공급자 HTTP 503, 중계 502, 결과 0개, 사용량 미상이다. 자동 재전송은 하지 않았다. 공급자 기록을 대조하고 승인한 단일 시험으로 성공 응답, 규격, 개체, 사용량을 확인한다. 무료 OCR은 계속 동작해야 한다.
2. 전용 시험 호스트·TLS·환경 설정을 확인한 후 외부 HTTPS 중계에서 v2 전 경로를 검증한다. 공개 운영 서버는 배포되지 않았다. 사용 중 코드가 교체되거나 PC가 유실된 경우, 로컬 판정이 review인 경우를 운영자가 대조한다. 반복 취소와 변조된 클라이언트의 악용 방지는 남은 과제다. R6.3 클라이언트는 새 보호를 받지 못한다. 구버전 서버를 미정산 DB에 연결하지 않는다.
3. 시험 가격은 참고용이다. 결제 사업자와 환불 기준을 확정한 뒤 주문별 중복 지급 방지, 환불·영수증, 구매 화면을 검증한다. 실제 요금 변경은 별도 승인 대상이다.
4. 실물 30종의 무료 OCR과 AI 간 수정 시간, 판독 결과, 겹침, 100×100 mm 200/203·300 dpi 열전사 출력을 기종별로 기록한다. BIXOLON·TSC 전 기종 지원을 단정하지 않는다. 마지막에 서명과 배포 점검을 수행한다.

### 다음 작업자 기록란

아래에 날짜, 담당자, 기준 브랜치·SHA, 새 브랜치·기능 SHA, 변경 파일, 검증 명령과 결과, 미확인 항목, 다음 순서를 추가한다. 상대방이 재현 확인한 경우에만 검토자와 확인 SHA를 적는다. 현재 제미니카본 검토는 대기 중이다.

### 내부 시험본 SHA-256

```text
c649a0c66241cd4f3d227783edf4ab8fdc5c3abbf080a6e469d1fca95d1e6cc7  ChaeumLAB_R64_Designer_RC1_Win64.zip
712d21ee76021deb3fa7a490a17bb3d397087198598bbfb1c7e23313b0d299b1  ChaeumLAB_R64_Operator_Win64.zip
8d88e2ba39b329b7d940ef5b6bf7a8b74592ed4bcb6f49895598665e22c24f39  ChaeumLAB_R64_Relay_Server.zip
```
