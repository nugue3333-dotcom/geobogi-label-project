#!/bin/bash
set -eu
cd "$(dirname "$0")"
pkg=kr.chaeumlab.mobilelabel.preview
adb install -r Mobile.apk
adb shell am start -W -n "$pkg/com.geoboki.labeldesigner.MainActivity"
sleep 3
adb exec-out screencap -p >screen.png
adb shell uiautomator dump /sdcard/view.xml
adb exec-out cat /sdcard/view.xml >view.xml
grep -q "$pkg" view.xml
grep -q '객체 추가' view.xml
adb install -r Mobile.apk
