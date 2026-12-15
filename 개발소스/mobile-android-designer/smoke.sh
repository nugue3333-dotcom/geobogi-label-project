#!/bin/bash
set -eu
cd "$(dirname "$0")"
pkg=kr.chaeumlab.mobilelabel.preview
sudo apt-get update -qq
sudo apt-get install -y python3-tk python3-pytest
/usr/bin/python3 -m pytest -q ../tests/test_mobile_android_designer.py ../tests/test_mobile_apps.py
src=app/src/main/java/com/geoboki/labeldesigner
javac -encoding UTF-8 -d /tmp/check "$src"/{CsvTable,XlsxTable}.java XlsxCheck.java
java -cp /tmp/check com.geoboki.labeldesigner.XlsxCheck
PYTHONPATH=app/src/main/python:../barcode_label_automation python3 - <<'PY'
import json, mobile_examples as e, mobile_reader as r
assert json.loads(e.sample(1))['elements'][1]['text'] == '0017'
assert json.loads(e.sample(2))['elements'][0]['text'] == '00123456'
assert json.loads(r.convert(e.symbol_example(7,0)))["elements"][0]["barcode_type"] == "code39"
for bad in [b'', e.archive(e.body())[:-2], e.example(), e.symbol_example(24, 4)]:
    try:
        r.convert(bad)
    except ValueError:
        continue
    raise AssertionError('Unsafe import')
print('FOREIGN_CHECK_OK')
PY
adb install -r Mobile.apk
adb shell am start -W -n "$pkg/com.geoboki.labeldesigner.MainActivity"
sleep 3
adb exec-out screencap -p >screen.png
adb shell uiautomator dump /sdcard/view.xml
adb exec-out cat /sdcard/view.xml >view.xml
grep -q "$pkg" view.xml
grep -q '객체 추가' view.xml
python3 smoke_ui.py
adb install -r Mobile.apk
