import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from planner.chunking import MAX_CHARS, chunk_document, chunk_page, is_toc_page  # noqa: E402
from planner.parsing import Page, parse_document  # noqa: E402
from planner.registry import Registry  # noqa: E402
from planner.textnorm import quote_in_text, squash  # noqa: E402

DOCS = Path(__file__).resolve().parent.parent / "data" / "documents"


def test_quote_matches_despite_hyphenation_and_whitespace():
    page = "The broker shall register each non-\nindividual algo   with the Exchange\nbefore launch."
    assert quote_in_text("register each non-individual algo with the exchange", page)


def test_quote_handles_ligatures_and_smart_quotes():
    page = "Tech‑savvy clients “shall” host the ﬂow of orders."
    assert quote_in_text('Tech-savvy clients "shall" host the flow of orders', page)


def test_quote_rejects_altered_text_and_short_quotes():
    page = "Brokers shall register each algo with the exchange before it is offered to clients."
    assert not quote_in_text("Brokers shall never register any algo with the exchange before offering", page)
    assert not quote_in_text("shall register", page)  # too short to be evidence


def test_squash_ignores_case_and_punctuation():
    assert squash("Algo-ID: 12/ab") == squash("algo id 12 AB")


def test_chunks_stay_on_one_page_and_have_stable_ids():
    page = Page("05_x.pdf", 7, "\n".join(f"3.{i} Clause number {i} " + "word " * 60 for i in range(1, 12)), "pdf")
    a = chunk_page(page, set())
    b = chunk_page(page, set())
    assert [c.chunk_id for c in a] == [c.chunk_id for c in b]
    assert all(c.page == 7 for c in a) and len(a) > 1
    assert all(len(c.text) <= MAX_CHARS * 1.6 for c in a)
    assert a[0].chunk_id == "05-p7-01"


def test_header_footer_lines_are_removed():
    pages = [Page("x.pdf", i, f"Non-Confidential\nPage {i} of 6\nBody text of page {i} " + "lorem " * 30, "pdf") for i in range(1, 7)]
    chunks, _ = chunk_document(pages)
    assert all("Non-Confidential" not in c.text for c in chunks)


def test_toc_page_is_detected():
    toc = "\n".join(f"{i}. Heading number {i} ............ {i + 3}" for i in range(12))
    assert is_toc_page(toc)
    assert not is_toc_page("Plain paragraph text.\n" * 12)


def test_all_registry_files_exist_and_parse():
    reg = Registry.load()
    on_disk = {p.name for p in DOCS.iterdir()}
    assert set(reg.docs) == on_disk and len(on_disk) == 16
    for name in on_disk:
        assert parse_document(DOCS / name), name


def test_registry_links_are_consistent():
    reg = Registry.load()
    for d in reg.docs.values():
        for ref in d.supersedes + d.superseded_by + d.amends + d.amended_by:
            assert ref in reg.docs, (d.file, ref)
        assert d.status in {"in_force", "superseded", "partial"}
    assert reg.get("10_NSE_2025-04-29_Trading-Software-Circular.pdf").status == "superseded"
    assert reg.get("14_SEBI_RA-Regulations_as-of-2026-10-10.pdf").status == "in_force"


def test_real_corpus_chunks_one_page_each_and_quotable():
    pages = parse_document(DOCS / "12_NSE_2026-11-20_Static-IP-Undertaking.pdf")
    chunks, stats = chunk_document(pages)
    assert stats["chunks"] == len(chunks) > 3
    by_page = {p.page: p.text for p in pages}
    for c in chunks:
        # every chunk's text must be findable in its own page text (so citations verify)
        assert quote_in_text(c.text[:200], by_page[c.page]), c.chunk_id
    assert any("Tech-savvy" in c.text or "Tech Savvy" in c.text for c in chunks if c.page == 2)
