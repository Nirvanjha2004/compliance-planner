"""Phase 0: audit every document. Writes reports/doc_audit.csv and prints a summary."""
import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from planner.parsing import parse_document  # noqa: E402

DOCS = ROOT / "data" / "documents"
OUT = ROOT / "reports" / "doc_audit.csv"


def main() -> None:
    rows = []
    total_pages = 0
    for path in sorted(DOCS.iterdir()):
        pages = parse_document(path)
        chars = [len(p.text.strip()) for p in pages]
        low = [p.page for p, c in zip(pages, chars) if c < 50]
        total_pages += len(pages)
        rows.append({
            "file": path.name,
            "pages": len(pages),
            "basis": pages[0].basis if pages else "",
            "total_chars": sum(chars),
            "avg_chars_per_page": int(sum(chars) / max(len(chars), 1)),
            "pages_under_50_chars": len(low),
            "low_text_pages": " ".join(map(str, low[:20])),
        })
    OUT.parent.mkdir(exist_ok=True)
    with OUT.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    for r in rows:
        print(f"{r['file'][:52]:52} pages={r['pages']:4} basis={r['basis']:10} "
              f"avg={r['avg_chars_per_page']:5} low={r['pages_under_50_chars']} {r['low_text_pages']}")
    low_total = sum(r["pages_under_50_chars"] for r in rows)
    print(f"\nTOTAL pages={total_pages} low-text pages={low_total} ({100*low_total/total_pages:.1f}%)")


if __name__ == "__main__":
    main()
