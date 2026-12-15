"""Fetch pinned Tesseract trained data at build time, never on the customer's phone."""
from pathlib import Path
import hashlib
import sys
from urllib.request import urlopen

target = Path(sys.argv[1])
target.mkdir(parents=True, exist_ok=True)
for lang, expected in {"rus":"b146cb2263acbc6383f8e92ea0ce759537687bb8","eng":"bbef4675053b5b468cdb477053e28b1c698ba08e"}.items():
    name = lang + ".traineddata"
    with urlopen("https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/4.1.0/" + name, timeout=60) as response:
        data = response.read(10_000_000)
    if hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest() != expected:
        raise ValueError("Unexpected OCR data: " + lang)
    (target / name).write_bytes(data)
