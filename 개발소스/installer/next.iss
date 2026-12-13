[Setup]
AppId=ChaeumLAB.LabelDesigner.Next
AppName=채움랩 라벨디자이너 Next
AppVersion=v1.00
VersionInfoVersion=2026.12.14.1
ChangesAssociations=yes
VersionInfoProductVersion=1.0.0.0
VersionInfoProductTextVersion=v1.00
DefaultDirName={autopf}\ChaeumLAB\LabelDesigner Next
DefaultGroupName=채움랩 라벨디자이너 Next
OutputDir=output
OutputBaseFilename=Setup
WizardStyle=modern
Compression=lzma2
[Files]
Source: "..\barcode_db.xlsx"; DestDir: "{app}"; Flags: onlyifdoesntexist
Source: "..\print_queue.xlsx"; DestDir: "{app}"; Flags: onlyifdoesntexist
Source: "..\labels.xlsx"; DestDir: "{app}"; Flags: onlyifdoesntexist
Source: "..\docs\고객용_매뉴얼\*.pdf"; DestDir: "{app}\docs\고객용_매뉴얼"

Source: "..\assets\*"; DestDir: "{app}\assets"; Flags: recursesubdirs
Source: "..\templates\*"; DestDir: "{app}\templates"; Flags: recursesubdirs
Source: "..\config.example.ini"; DestDir: "{app}"; DestName: "config.ini"; Flags: onlyifdoesntexist
Source: "..\한눈에_사용안내.pdf"; DestDir: "{app}"
Source: "..\tools\ocr\*"; DestDir: "{app}\tools\ocr"; Excludes: "_probe\*,_download\*,*.traineddata"; Flags: recursesubdirs
Source: "..\tools\ocr\tessdata\kor.traineddata"; DestDir: "{app}\tools\ocr\tessdata"
Source: "..\tools\ocr\tessdata\eng.traineddata"; DestDir: "{app}\tools\ocr\tessdata"
Source: "..\tools\ocr\tessdata\rus.traineddata"; DestDir: "{app}\tools\ocr\tessdata"
Source: "..\tools\ocr\tessdata\jpn.traineddata"; DestDir: "{app}\tools\ocr\tessdata"
Source: "..\tools\ocr\tessdata\chi_sim.traineddata"; DestDir: "{app}\tools\ocr\tessdata"
Source: "..\tools\ocr\tessdata\chi_tra.traineddata"; DestDir: "{app}\tools\ocr\tessdata"
Source: "payload\*"; DestDir: "{app}"; Excludes: "config.ini,barcode_db.xlsx,print_queue.xlsx,labels.xlsx"; Flags: recursesubdirs
[Registry]
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.btw\shell\ChaeumLAB.Next.Edit"; ValueType: string; ValueName: ""; ValueData: "채움랩으로 편집"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.btw\shell\ChaeumLAB.Next.Edit"; ValueType: string; ValueName: "Icon"; ValueData: """{app}\라벨디자이너.exe"",0"
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.btw\shell\ChaeumLAB.Next.Edit"; ValueType: string; ValueName: "MultiSelectModel"; ValueData: "Single"
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.btw\shell\ChaeumLAB.Next.Edit\command"; ValueType: string; ValueName: ""; ValueData: """{app}\라벨디자이너.exe"" ""%1"""
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.lafx\shell\ChaeumLAB.Next.Edit"; ValueType: string; ValueName: ""; ValueData: "채움랩으로 편집"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.lafx\shell\ChaeumLAB.Next.Edit"; ValueType: string; ValueName: "Icon"; ValueData: """{app}\라벨디자이너.exe"",0"
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.lafx\shell\ChaeumLAB.Next.Edit"; ValueType: string; ValueName: "MultiSelectModel"; ValueData: "Single"
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.lafx\shell\ChaeumLAB.Next.Edit\command"; ValueType: string; ValueName: ""; ValueData: """{app}\라벨디자이너.exe"" ""%1"""

[Icons]
Name: "{group}\사용설명서"; Filename: "{app}\docs\Next_고객_사용설명서.pdf"
Name: "{group}\라벨디자이너"; Filename: "{app}\라벨디자이너.exe"
Name: "{group}\출력 관리"; Filename: "{app}\라벨출력관리.exe"

[InstallDelete]
Type: files; Name: "{app}\assets\fonts\MONEYGRAPHY-ROUNDED.TTF"
Type: files; Name: "{group}\프린터 설정.lnk"
