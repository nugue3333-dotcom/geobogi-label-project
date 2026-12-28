# 채움LAB R7.0 로컬 OCR 인수인계

2026-12-28 · Windows x64 내부 시험판. 원본 R6.9 유지. 외부 분석·연결 키·과금 메뉴 없음.

## 시험 방법

- 별도 폴더에 전체 압축을 풀고 Setup.exe 또는 ChaeumLAB_Designer.exe를 실행한다. 제목 표시줄에서 R7.0 확인.
- 파일 → OCR 도안 인식 → 이미지 선택 후 인식 → 인식 시작. 표 검사 입력란은 비워도 된다. 예시 2/10/0은 2열 첫 후보에서 길이 10과 시작 문자 0을 검사한다. 2/10은 길이만 확인한다. 머리글 포함, 빈칸·병합 별도 확인. 한 번의 가져오기에만 적용하며 저장하지 않는다.
- A 기본, B 확대 판독. 다른 모양 대조 후보가 있으면 C 버튼에 값이 나온다. 모양 판독값이 A/B 중 하나와 일치하면 해당 후보를 표시한다. C와 B가 모두 제시되지 않으면 재촬영·직접 수정한다. 적용 후 문자 검수와 배치 검수는 별도 진행한다.
- 단일 행에 영문 대문자·숫자와 일부 기호를 렌더링하여 픽셀 유사도와 문자 간격으로 후보를 찾고, 전체 후보를 다시 그려 오차가 크면 버린다. 대조 글꼴은 Liberation Sans 보통·굵게, Liberation Serif 보통, DejaVu Sans 보통. 한글과 여러 줄은 이전 판독 경로 유지. 저품질·기울기·다른 글꼴에서는 실패할 수 있다. 원본을 자동 변경하거나 승인하지 않는다.

## 재빌드

보관된 R6.9 ZIP과 같은 이름의 원본 글꼴, 라이선스 파일이 필요하다. 개발소스 폴더의 developer/winbuild를 사용한다. Python 3.12, Zig 0.14.1. 입력 ZIP SHA-256은 빌더에서 확인한다. 새 출력 폴더로 빌드한다. 부속 글꼴 두 개는 LiberationSans-Regular.ttf와 같은 폴더에 둔다.

~~~sh
python3 -B scripts/ocr70/build.py ChaeumLAB_R69_Local_OCR.zip ChaeumLAB_R70_Local_OCR /usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf /usr/share/doc/fonts-liberation/copyright /usr/share/fonts/truetype/dejavu/DejaVuSans.ttf /usr/share/doc/fonts-dejavu-core/copyright
export PYTHONPATH="$PWD/ChaeumLAB_R70_Local_OCR/app"
export PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 OMP_THREAD_LIMIT=1
python3 -B scripts/ocr70/test.py
for set in old new hold independent; do python3 -B scripts/ocr70/measure.py ChaeumLAB_R70_Local_OCR "$set"; done
~~~

Linux의 Windows 레지스트리 호출은 시험 대역으로 분리하고 GEBOGI_TESSERACT_EXE를 Linux Tesseract 5.5.0 경로로 설정했다. 번들 한영 데이터, Pillow, NumPy, OpenCV, zxing-cpp 등 앱 의존성이 필요하다. 실제 Windows 설치와 대화창 조작 및 프린터 출력은 별도 시험이 필요하다.

## 시험 결과

각 표는 8행 4열이며 임의 모델명, 0으로 시작하는 일련번호, 정수, 한글을 포함한다. A는 최초 문자열 완전 일치, AB와 ABC는 각 후보 중 하나라도 정답과 같은 경우다. 사람이 정답을 고르는 데 필요한 시간과 정확도는 측정하지 않았다.

|합성 표본|A|AB|ABC|
|---|---:|---:|---:|
|기존 96칸|69|74|96|
|추가 64칸|45|45|64|
|글꼴 보완에 사용한 64칸|46|46|62|
|최종 독립 64칸|40|43|52|
|전체 288칸|200|208|274|

독립 표 중 굵은 글꼴은 32/32, 등록되지 않은 고정폭 글꼴은 20/32였다. 이 결과는 모든 인쇄물의 자동 인식률을 나타내지 않는다. 자동 검사 15개 통과. Windows 설치, 실제 UI 검수, 서식별 미사용 실물 30종, 203/300 dpi 출력·재스캔은 미확인이다. 다음 개발은 외부 폰트 등록과 미등록 글꼴별 검증, 길이·접두어 규칙의 최종값 재검증, 검수 소요시간 측정이다. 검증용 고객 이미지와 설치본은 저장소에 넣지 않는다.
