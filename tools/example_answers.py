"""Writes docs/example_answers.md: the final-setup answers to the 3 example scenarios (s01-s03) from an eval report,
and checks every citation quote against the cited page of the source document.
usage: python tools/example_answers.py reports/eval_<label>_all.json"""
import json, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from planner.parsing import parse_document  # noqa: E402
from planner.textnorm import quote_in_text  # noqa: E402

rep = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
docs, out, bad, tot = {}, [], 0, 0
def page_text(doc, page):
    if doc not in docs:
        docs[doc] = {p.page: p.text for p in parse_document(ROOT / "data" / "documents" / doc)}
    return docs[doc].get(page, "")
def chk(c):
    global bad, tot
    tot += 1
    ok = quote_in_text(c["quote"], page_text(c["document"], c["page"]))
    bad += (not ok)
    return f"- {c['document']} p{c['page']}: \"{c['quote'][:160]}\" -> **{'verified on page' if ok else 'NOT FOUND ON PAGE'}**"
out += [f"# Answers to the 3 example scenarios (final setup)", "", f"Source: `{sys.argv[1]}`; model `{rep['models']}`; every quote is checked against the cited page.", ""]
for r in rep["results"]:
    if r["id"] not in ("s01", "s02", "s03"):
        continue
    a = r["answer"]
    out += [f"## {r['id']} ({r['category']})", "", f"**Scenario:** {r['scenario']}", ""]
    for key, title in (("plan", "Plan"), ("not_allowed", "Not allowed"), ("open_questions", "Open questions")):
        out += [f"### {title}", ""]
        for i, it in enumerate(a.get(key, []), 1):
            head = it.get("step") or it.get("what") or it.get("question") or json.dumps(it)[:200]
            out += [f"{i}. {head}"]
            out += ["   " + chk(c) for c in it.get("citations", [])]
        out += [""]
out += [f"**Quote check:** {tot - bad} of {tot} quotes found on the cited page."]
(ROOT / "docs" / "example_answers.md").write_text("\n".join(out), encoding="utf-8")
print(f"{tot - bad}/{tot} quotes verified")
