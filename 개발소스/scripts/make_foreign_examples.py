"""Build only artificial labels for the two Windows EXE acceptance passes."""
from pathlib import Path
import runpy
import sys

ROOT = Path(__file__).resolve().parents[1]


def generate(target: Path):
    target.mkdir(parents=True, exist_ok=True)
    docs = runpy.run_path(str(ROOT / "tests/test_bartender_document.py"))
    named = runpy.run_path(str(ROOT / "tests/test_dual_open.py"))
    artist = runpy.run_path(str(ROOT / "tests/test_label_artist.py"))
    pictures = runpy.run_path(str(ROOT / "tests/test_artist_picture.py"))
    examples = {
        "test.btw": docs["archive"](docs["body"]()),
        "named.btw": named["named_example"](),
        "test.lafx": artist["example"](),
        "auto.lafx": artist["symbol_example"](),
        "guide.lafx": artist["flagged_example"](1, excluded=True),
        "logo23.lafx": pictures["picture_example"](3),
        "text24.lafx": pictures["text24_example"](),
        "logo27.lafx": pictures["picture_example"](7),
    }
    pictures["make_bitmap"](target / "logo.bmp")
    for name, data in examples.items():
        (target / name).write_bytes(data)


if __name__ == "__main__":
    generate(Path(sys.argv[1]))
