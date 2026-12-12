"""Find which document pages match a regex (used to label gold citations by hand).

usage: python tools/grep_pages.py "static IP" [doc-prefix ...] [--ctx 120]
"""
import re
import sys
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from planner.parsing import parse_document  # noqa: E402


def main() -> None:
    args = sys.argv[1:]
    ctx = 120
    if "--ctx" in args:
        i = args.index("--ctx")
        ctx = int(args[i + 1])
        del args[i:i + 2]
    pattern = re.compile(args[0], re.I)
    prefixes = args[1:]
    for path in sorted((ROOT / "data" / "documents").iterdir()):
        if prefixes and not any(path.name.startswith(p) for p in prefixes):
            continue
        for pg in parse_document(path):
            flat = " ".join(pg.text.split())
            m = pattern.search(flat)
            if m:
                s, e = max(0, m.start() - ctx), min(len(flat), m.end() + ctx)
                print(f"{path.name[:2]} p{pg.page:<4} ...{flat[s:e]}...")


if __name__ == "__main__":
    main()
