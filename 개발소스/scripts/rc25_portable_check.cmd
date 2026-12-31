@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
echo [1/4] RC2.5 프로그램과 OCR 파일 검사
if not exist "ChaeumLAB-RC2.5.txt" goto ERR
powershell.exe -NoProfile -NonInteractive -Command "$ErrorActionPreference='Stop'; $m=Get-Content -LiteralPath 'release_manifest.json' -Raw -Encoding UTF8 | ConvertFrom-Json; $models=0; foreach ($f in $m.files) { if ($f.path -like '*.traineddata') { $models++ }; if ($f.path -match '^(tools/|assets/fonts/|[^/]+[.]exe$|checks/)') { if ((Get-FileHash -Algorithm SHA256 -LiteralPath $f.path).Hash -ne $f.sha256) { Write-Host $f.path; exit 1 } } }; if ($models -ne 161) { exit 1 }"
if errorlevel 1 goto ERR
echo [2/4] OCR 엔진과 언어 목록 검사
"tools\ocr\tesseract.exe" --list-langs --tessdata-dir "tools\ocr\tessdata" >nul
if errorlevel 1 goto ERR
echo [3/4] 예제 도안 읽기
for %%F in (checks\sample.btw checks\sample.lafx checks\sample.cllabel) do (
    start "" /wait "라벨디자이너.exe" --smoke-test "%%F"
    if errorlevel 1 goto ERR
)
echo [4/4] 디자이너와 프린터 설정 창 열기
start "" /wait "라벨디자이너.exe" --ui-smoke-test "checks\sample.btw"
if errorlevel 1 goto ERR
echo RC2.5 기본 점검 통과. 실제 인쇄와 스캔은 별도 확인이 필요합니다.
pause
exit /b 0
:ERR
echo 점검 실패. 원본 ZIP 전체를 쓰기 가능한 새 폴더에 풀었는지 확인하세요.
pause
exit /b 1
