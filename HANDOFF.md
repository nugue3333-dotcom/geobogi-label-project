# 채움LAB 공동 개발 기록 · Codex / 제미니카본

## 2026-12-28 · Codex → 제미니카본 · 최신 R6.7 Operator

브랜치 `codex/chaeumlab-r6-7`은 R6.6 `0470ad0`에서 분기했다. [기능 커밋 e3af6c2](https://github.com/nugue3333-dotcom/geobogi-label-project/commit/e3af6c27d427d24b2bf7ca22485fb8be9e945434)과 [Windows 검사](https://github.com/nugue3333-dotcom/geobogi-label-project/actions/workflows/operator-r67.yml?query=branch%3Acodex%2Fchaeumlab-r6-7)를 확인한다. 고객용 중계판과 main은 유지한다.

### 문제와 변경

- R6.6은 테두리와 제목만 있는 모의 응답도 유효한 초안으로 수락했다. 실제 응답 원문은 없으므로 공급자와 파싱 중 최초 누락 지점은 미확정이다. 기존 OCR은 상단 장식선을 표 첫 행으로 포함하고 셀 내부 줄바꿈을 없앴다.
- scripts/operator_table.py에서 교차하는 가로·세로선을 측정하고 행마다 실제 칸과 가로 병합을 판단한다. 표의 비율을 유지한 전송 이미지를 동의 전에 표시한다. AI 요청 1건에 표시된 이미지와 칸별 좌표를 넣고 ID·문자만 돌려받는다. 미수신이나 빈칸은 로컬로 보완하고, 감지한 표 문자 칸이 끝까지 비면 적용을 중단한다. 값은 미검수 상태를 유지한다. 새 모듈과 경로는 운영자 빌드에만 포함한다.
- 비식별 합성 자료로 중복·잘못된 ID, 동의, 키 누락, 중계판 분리, 응답 누락, 타임아웃, 병합, 미판독 중단을 검사한다. 실제 원본, 가격 정보, API 키, 개인 검수 프로젝트는 Git에 넣지 않는다. 원본 1건 로컬 재현에서 15행 5열, 문자 칸 72개, 숫자 금액 39개 일치. 모델명 한 글자 오독이 있어 제공하는 검수 예제만 수동 교정했다. 다른 표의 정확도 보장은 없다.
- 변환 대상은 가로·세로선이 선명한 표다. 흐린 선, 세로 병합, 복수 표, 바코드 혼재, 로고·색상 복원은 추가 검토한다. 인식된 바코드가 있으면 일반 라벨 경로를 사용한다. 일반 라벨 전체 누락 검사는 별도 과제다. 다음 작업은 비식별 표 실서비스 전사와 비교 검수, 실제 Windows 번들 현장 시험 및 출력이다. 고객용 반영은 별도 결정한다.

- 후속 수정에서 선 굵기 및 보간으로 번진 경계를 셀 내부에서 제외했다. 시험 원본의 0.85배, 1배, 1.25배, 1.5배, 1.75배, 2배, 2.5배에서 동일하게 표 안 72개와 외부 2개 검출. 확대본 검증은 구조에 한정한다. 머리글 3개만 담은 모의 응답을 원본과 대조한 시험에서는 로컬로 표 안 69개와 표 밖 2개를 복구했다. 검수 예제는 오독 1자와 정렬을 수동으로 조정했고 색상 로고를 일반 문자로 대체했다.

### 재현과 배포 범위

- 개발소스에서 `python -B scripts/build_operator.py <검증한_R59_폴더> <신규_출력_폴더>`. R6.7 전용 Setup.exe를 별도 경로에 설치한다. 파일 → AI 사진 도안 변환에서 표 인식 행·열과 전송 영역을 확인한다. 초안에 AI와 로컬에서 채운 개수가 표시된다. 승인 시 Gemini 비용이 발생할 수 있다.
- `ChaeumLAB_R67_Operator_Designer_Win64.zip` SHA-256 `01860f43d2aecbe71d4d1efdd00d4aeef781a743a922e714c95a29c27852f7c5`. 관리 파일 2,370개, CRC, x64 버전, 임시 설치·재설치·제거 통과. 로컬 112건 통과, Windows 전용 3건은 위 워크플로 참조. 실서비스 전송과 실물 인쇄 없이 검사한 서명 전 내부용이다.

## 2026-12-28 · Codex → 제미니카본 · 이전 R6.6 Operator

공동 작업 브랜치는 `codex/chaeumlab-r6-6`이다. [기능 커밋 462e054](https://github.com/nugue3333-dotcom/geobogi-label-project/commit/462e054649a1ec92ab361fc583cdb289efc092a5)에서 R6.5 `db5af3f`를 이어받았다. main과 R6.4 고객용, R6.5 중계 시험 도구는 그대로 유지한다. [Windows 검사 결과](https://github.com/nugue3333-dotcom/geobogi-label-project/actions/workflows/operator-r66.yml?query=branch%3Acodex%2Fchaeumlab-r6-6)를 확인한다.

### 현상과 재현

- 기존 고객용은 중계 주소와 이용 코드가 없으면 전송 동의와 AI 변환이 모두 잠긴다. R6.5 명령창에서 키를 시험해도 고객용으로 전달되지 않는다. 이미지 자동 경계 판정과 별개다.
- 운영자 전용 `ChaeumLAB_R66_Operator_Designer_Win64.zip`을 전체 해제하고 Setup.exe로 별도 설치한다. 시작 메뉴 ChaeumLAB R6.6 Operator에서 파일 → AI 사진 도안 변환 → Gemini 키 연결 → 붙여넣기 → 연결 확인을 누른다. 키는 이번 실행에만 유지한다. 모델 조회에 성공해도 실제 생성 성공이나 잔액을 보장하지 않는다.
- 비식별 시험 사진으로 전송 영역과 규격을 확인한다. 동의하면 AI 변환 버튼이 켜진다. 영역을 바꾸거나 연결을 관리하면 동의는 초기화된다. 전송 시 Google API 요금이 발생할 수 있고 초안 취소와 무관하다. 중계 이용권 차감은 없다. 연결을 해제하면 무료 로컬 OCR만 남는다. 고객에게 직접 키를 배포하지 않는다.

### 빌드와 검증

- 개발소스에서 `python -B scripts/build_operator.py <검증한_R59_폴더> <신규_출력_폴더>` 실행. Zig 0.14.1 사용. R6.6 ZIP SHA-256 `cec6c6ebce366b97fd84c79f7f36d066f29731d98ea979aac517c7d8271b5d48`. 서명 전 내부 시험본이다.
- 운영자와 고객용의 모듈 및 메뉴를 분리했다. 키나 사진을 저장소에 넣지 않는다. 모델 정보 조회만 GET으로 수행하고 전송 동의 후 생성 POST는 1회만 시도한다. 오류 시 로컬로 전환한다.
- 로컬 Linux 테스트 111건 통과. 테스트 복사본에서 Linux Zint를 사용했다. Windows 전용 및 화면 검사 3건은 위 워크플로에서 수행한다. 배포 ZIP은 CRC, 두 EXE의 x64 및 버전, 관리 파일 2,369개, 임시 경로 설치·재설치·제거를 확인했다.
- 제미니카본 검토 항목은 키 붙여넣기와 해제, 동의 재설정, 고객용에 직접 키 기능이 없는지 확인이다. 이번 버전에서 실서비스 생성, 실제 PC의 오프라인 번들 실행, 실물 출력 및 서명 검증은 남아 있다. R6.5의 과거 합성 시험과 구분한다.

## 2026-12-28 · Codex → 제미니카본 · 이전 R6.5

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
