"""Check the draft's file links, fragments, pricing blanks and private-data boundary."""
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit
import json
import re

BASE = Path(__file__).resolve().parent / "dist"


class Document(HTMLParser):
    def __init__(self, path):
        super().__init__()
        self.path = path
        self.ids = set()
        self.links = []
        self.blank_text = []
        self.in_blank = 0
        self.errors = []
        self.feed(path.read_text(encoding="utf-8-sig"))

    def handle_starttag(self, tag, attrs):
        data = dict(attrs)
        if "id" in data:
            if data["id"] in self.ids:
                self.errors.append(f"duplicate id: {data['id']}")
            self.ids.add(data["id"])
        for key in ("href", "src"):
            if key in data:
                self.links.append(data[key])
        if "blank" in data.get("class", "").split():
            self.in_blank += 1

    def handle_data(self, data):
        if self.in_blank and data.strip():
            self.blank_text.append(data)

    def handle_endtag(self, tag):
        if tag == "td" and self.in_blank:
            self.in_blank -= 1


def main():
    docs = {p.name: Document(p) for p in BASE.glob("*.html")}
    failures = []
    checked = 0
    for doc in docs.values():
        failures += [f"{doc.path.name}: {e}" for e in doc.errors]
        if doc.blank_text:
            failures.append(f"{doc.path.name}: non-empty blank fields")
        for href in doc.links:
            parsed = urlsplit(href)
            if parsed.scheme or parsed.netloc:
                continue
            checked += 1
            target = (doc.path.parent / unquote(parsed.path)).resolve() if parsed.path else doc.path
            if not target.is_relative_to(BASE.resolve()) or not target.is_file():
                failures.append(f"{doc.path.name}: missing/invalid {href}")
            elif parsed.fragment:
                target_doc = docs.get(target.name)
                if not target_doc or unquote(parsed.fragment) not in target_doc.ids:
                    failures.append(f"{doc.path.name}: missing fragment {href}")
    for path in BASE.iterdir():
        if path.suffix in {".html", ".js", ".md", ".txt"}:
            content = path.read_text(encoding="utf-8-sig")
            if re.search(r"[A-Z]:[\\/](?:Users|Windows)|AppData|sk-proj-|ghp_", content):
                failures.append(f"{path.name}: private path/credential-like text")
            if re.search(r"\d[\d,]*\s*(?:원|만원)|₩\s*\d", content):
                failures.append(f"{path.name}: unexpected price")
    index = (BASE / "index.html").read_text(encoding="utf-8")
    if 'id="software"' not in index:
        failures.append("label designer section is missing")
    result = {"status": "passed" if not failures else "failed", "documents": len(docs), "local_links_checked": checked, "price_fields": "blank", "failures": failures}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    raise SystemExit(bool(failures))


if __name__ == "__main__":
    main()
