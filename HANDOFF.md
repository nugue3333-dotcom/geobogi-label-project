# 채움LAB 공동 개발 기록 · Codex / 제미니카본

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
$(cd $T/bundles && sha256sum *.zip)
```
