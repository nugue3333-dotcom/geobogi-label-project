"""Build a one-file setup on Windows using a validated v1.00 staging folder.

Run with the same Python and PyInstaller version as the six application builds:
python scripts/build_offline_setup.py PATH_TO_STAGED_RELEASE
No external archive is read at install time.
"""
from __future__ import annotations

import hashlib
import json
import lzma
import marshal
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import zlib

FONT = "assets/fonts/NotoSansCJKkr-Regular.otf"


def digest(path):
    with path.open("rb") as data:
        return hashlib.file_digest(data, "sha256").hexdigest()


def check(condition, message):
    if not condition:
        raise ValueError(message)


def sections(data):
    """Split trusted PyInstaller 6 outputs at member boundaries for lossless deduplication."""
    magic, size, offset, length = struct.unpack_from("!8sIII", data, len(data)-88)
    check(magic == b"MEI\014\013\012\013\016" and 88 < size <= len(data), "Expected unsigned onefile PE")
    start = len(data)-size
    yield "", data[:start]
    pos = start+offset
    end = pos+length
    cursor = start
    while pos < end:
        record, at, count, _, compressed, kind = struct.unpack_from("!iIIIBc", data, pos)
        check(18 <= record <= end-pos and start+at == cursor, "Unexpected archive layout")
        name = data[pos+18:pos+record].strip(b"\0").decode().replace("\\", "/")
        blob = data[cursor:cursor+count]
        pos += record
        cursor += count
        if kind == b"z" and not compressed:
            pointer = struct.unpack_from("!i", blob, 8)[0]
            previous = 0
            for _, begin, length in dict(marshal.loads(blob[pointer:])).values():
                if not length:
                    continue
                check(previous <= begin < begin+length <= pointer, "Invalid PYZ range")
                if previous < begin:
                    yield "", blob[previous:begin]
                yield "", blob[begin:begin+length]
                previous = begin+length
            yield "", blob[previous:]
        elif count:
            yield name, blob
    check(cursor == start+offset, "Unexpected archive size")
    yield "", data[cursor:]


def prepare(base, out):
    manifest = base/"release_manifest.json"
    files = {}
    for row in json.loads(manifest.read_text("utf-8-sig"))["files"]:
        name = row["path"]
        path = base/name
        check(path.resolve().is_relative_to(base.resolve()) and name not in files, name)
        check(path.stat().st_size == row["size"] and digest(path) == row["sha256"], name)
        files[name] = [row["size"], row["sha256"]]
    files[manifest.name] = [manifest.stat().st_size, digest(manifest)]
    apps = sorted(n for n in files if "/" not in n and n.endswith(".exe"))
    ocr = sorted(n for n in files if n.startswith("tools/ocr/"))
    check(len(apps) == 6 and sum(n.endswith(".traineddata") for n in ocr) == 161, "Incomplete package")
    others = sorted(set(files)-set(apps)-set(ocr)-{FONT})
    index = dict(files=files, apps={}, others=others, ocr=ocr)
    table = {}
    with (out/"program.bin").open("wb") as store:
        for name in apps:
            parts = []
            for key, blob in sections((base/name).read_bytes()):
                h = hashlib.sha256(blob).digest()
                if h not in table:
                    table[h] = [store.tell(), len(blob)]
                    store.write(blob)
                parts.append(table[h])
                if key == FONT:
                    check(hashlib.sha256(zlib.decompress(blob)).hexdigest() == files[FONT][1], FONT)
                    index["font"] = table[h]
            check(sum(length for _, length in parts) == files[name][0], name)
            index["apps"][name] = parts
    check("font" in index, FONT)
    for stream, names, preset in [("other.xz", others, 3), ("ocr.xz", ocr, 5)]:
        with lzma.open(out/stream, "wb", preset=preset) as target:
            for name in names:
                with (base/name).open("rb") as f:
                    shutil.copyfileobj(f, target, 1024*1024)
    raw = json.dumps(index, separators=(",", ":")).encode()
    (out/"setup_index.json").write_bytes(raw)
    source = Path(__file__).with_name("offline_setup.py").read_text("utf-8")
    check(source.count("@@INDEX_SHA@@") == 1, "Missing index placeholder")
    (out/"install.py").write_text(source.replace("@@INDEX_SHA@@", hashlib.sha256(raw).hexdigest()), "utf-8")


def main():
    if len(sys.argv) != 2 or sys.platform != "win32":
        raise SystemExit("Run on Windows with one clean release staging directory")
    with tempfile.TemporaryDirectory() as td:
        work = Path(td)
        prepare(Path(sys.argv[1]).resolve(), work)
        cmd = [sys.executable, "-m", "PyInstaller", "--clean", "--noconfirm", "--onefile",
               "--windowed", "--noupx", "--name", "ChaeumLAB_100_Offline_Setup",
               "--distpath", str(Path.cwd()/"dist")]
        for name in ("setup_index.json", "program.bin", "other.xz", "ocr.xz"):
            cmd.extend(["--add-data", name + ";."])
        subprocess.run(cmd + ["install.py"], cwd=work, check=True)


if __name__ == "__main__":
    main()
