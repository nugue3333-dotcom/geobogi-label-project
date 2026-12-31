[Setup]
AppId=ChaeumLAB.LabelDesigner.Next.RC2.7
AppName=채움랩 라벨디자이너 Next RC2.7
AppVersion=1.00 RC2.7
VersionInfoVersion=2026.12.31.7
ChangesAssociations=yes
VersionInfoProductVersion=1.0.0.0
VersionInfoProductTextVersion=v1.00 RC2.7
DefaultDirName={autopf}\ChaeumLAB\LabelDesigner Next RC2.7
DefaultGroupName=채움랩 라벨디자이너 Next RC2.7
OutputDir=output
OutputBaseFilename=Setup
WizardStyle=modern
Compression=lzma2
[Files]
Source: "..\barcode_db.xlsx"; DestDir: "{app}"; Flags: onlyifdoesntexist
Source: "..\print_queue.xlsx"; DestDir: "{app}"; Flags: onlyifdoesntexist
Source: "..\labels.xlsx"; DestDir: "{app}"; Flags: onlyifdoesntexist

Source: "..\assets\*"; DestDir: "{app}\assets"; Flags: recursesubdirs
Source: "..\templates\*"; DestDir: "{app}\templates"; Flags: recursesubdirs
Source: "..\config.example.ini"; DestDir: "{app}"; DestName: "config.ini"; Flags: onlyifdoesntexist
; prepare_next_payload.py includes the entire verified tools/ocr tree exactly once.
Source: "payload\*"; DestDir: "{app}"; Excludes: "config.ini,barcode_db.xlsx,print_queue.xlsx,labels.xlsx"; Flags: recursesubdirs
[Registry]
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.btw\shell\ChaeumLAB.Next.RC2.7.Edit"; ValueType: string; ValueName: ""; ValueData: "채움랩 RC2.7으로 편집"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.btw\shell\ChaeumLAB.Next.RC2.7.Edit"; ValueType: string; ValueName: "Icon"; ValueData: """{app}\라벨디자이너.exe"",0"
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.btw\shell\ChaeumLAB.Next.RC2.7.Edit"; ValueType: string; ValueName: "MultiSelectModel"; ValueData: "Single"
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.btw\shell\ChaeumLAB.Next.RC2.7.Edit\command"; ValueType: string; ValueName: ""; ValueData: """{app}\라벨디자이너.exe"" ""%1"""
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.lafx\shell\ChaeumLAB.Next.RC2.7.Edit"; ValueType: string; ValueName: ""; ValueData: "채움랩 RC2.7으로 편집"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.lafx\shell\ChaeumLAB.Next.RC2.7.Edit"; ValueType: string; ValueName: "Icon"; ValueData: """{app}\라벨디자이너.exe"",0"
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.lafx\shell\ChaeumLAB.Next.RC2.7.Edit"; ValueType: string; ValueName: "MultiSelectModel"; ValueData: "Single"
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.lafx\shell\ChaeumLAB.Next.RC2.7.Edit\command"; ValueType: string; ValueName: ""; ValueData: """{app}\라벨디자이너.exe"" ""%1"""

[Icons]
Name: "{group}\사용설명서"; Filename: "{app}\docs\Next_고객_사용설명서.pdf"
Name: "{group}\라벨디자이너"; Filename: "{app}\라벨디자이너.exe"
Name: "{group}\출력 관리"; Filename: "{app}\라벨출력관리.exe"

[InstallDelete]
Type: files; Name: "{app}\assets\fonts\MONEYGRAPHY-ROUNDED.TTF"
Type: files; Name: "{group}\프린터 설정.lnk"

