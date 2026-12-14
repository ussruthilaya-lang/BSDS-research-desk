"""Build the experiments report PDF (at most 5 pages) from experiments-report.md.

    python docs/final-report/build.py        writes docs/final-report/Research-Desk-Experiments-Report.pdf

Needs the `markdown` package and Google Chrome (set CHROME to override the path).
Run make_figure.py first if the frozen CSVs changed.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOURCE = HERE / "experiments-report.md"
PDF = HERE / "Research-Desk-Experiments-Report.pdf"
MAX_PAGES = 5
CHROME = os.environ.get("CHROME", r"C:\Program Files\Google\Chrome\Application\chrome.exe")

CSS = """
@page { size: Letter; margin: 0.65in 0.75in; }
body { font-family: 'Segoe UI', Arial, sans-serif; font-size: 10.4pt; line-height: 1.4; color: #1a1a1a; }
h2 { font-size: 11.5pt; margin: 0.8em 0 0.25em; border-bottom: 1px solid #444; padding-bottom: 1px; page-break-after: avoid; }
p { margin: 0.35em 0; text-align: justify; }
table { border-collapse: collapse; width: 100%; margin: 0.4em 0; font-size: 9.2pt; page-break-inside: avoid; }
th, td { border: 1px solid #999; padding: 1.5px 4px; text-align: left; vertical-align: top; }
th { background: #eee; }
code { font-family: Consolas, monospace; font-size: 7.6pt; background: #f2f2f2; padding: 0 1px; }
img { width: 100%; display: block; margin: 0.3em auto 0; }
.title { font-size: 18pt; font-weight: 700; margin: 0 0 0.1em; text-align: left; }
.meta { font-size: 9pt; color: #333; margin: 0.05em 0; text-align: left; }
em { color: #333; }
pre.arch { font-family: Consolas, monospace; font-size: 6.6pt; line-height: 1.25; background: #f6f6f6; border: 1px solid #ccc; padding: 4px 6px; margin: 0.4em 0; }
.row { break-inside: avoid; display: flex; gap: 8px; align-items: stretch; margin: 0.3em 0; }
.row > div { flex: 1.5; }
.row > pre.arch { flex: 1; margin: 0; font-size: 8pt; display: flex; align-items: center; }
pre.arch.wide { font-size: 7.4pt; }
ul { margin: 0.2em 0 0.2em 1.1em; padding: 0; }
li { margin: 0.1em 0; }
"""


def pages(pdf: Path) -> int:
    data = pdf.read_bytes()
    return len(re.findall(rb"/Type\s*/Page[^s]", data))


def main() -> int:
    import markdown

    body = markdown.markdown(SOURCE.read_text(encoding="utf-8"), extensions=["tables", "sane_lists", "md_in_html"])
    html = (f"<!doctype html><html><head><meta charset='utf-8'><base href='{HERE.as_uri()}/'>"
            f"<title>Research Desk: experiments report</title><style>{CSS}</style></head><body>{body}</body></html>")
    with tempfile.TemporaryDirectory() as tmp:
        page = Path(tmp) / "report.html"
        page.write_text(html, encoding="utf-8")
        subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--no-pdf-header-footer",
                        f"--print-to-pdf={PDF}", page.as_uri()], check=True, capture_output=True, timeout=180)
    n = pages(PDF)
    print(f"wrote {PDF.name}: {n} pages (limit {MAX_PAGES})")
    return 0 if n <= MAX_PAGES else 1


if __name__ == "__main__":
    sys.exit(main())
