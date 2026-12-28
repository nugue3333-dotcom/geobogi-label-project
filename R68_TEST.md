# R6.8 Operator 테스트

R6.7 운영자 ZIP을 풀고 app 폴더가 보이는 위치에서 git apply -C1 R68_operator.patch 실행. app/customer_setup.py의 inventory(ROOT, source=True)를 JSON으로 R68_files.json에 기록하고 기존 R67_files.json은 제외한다. 배포 소스 반영 시 생성 단계에서 operator_table과 ai_ui, 설치 경로 변경도 이식한다.

무료 로컬 OCR의 표 경로에서 한국어 기본 또는 영어 선택 시 확대 후보를 비교한다. A가 기본이며 B는 명시적으로 선택한다. 일반 라벨 처리 유지. Linux에서 로컬 표 경로 확인. Windows 설치, 비교창 선택 및 취소, 저장 후 재열기, 인쇄 검증 필요. 고객용 배포 금지.
