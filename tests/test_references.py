from utils import references as ref


def test_catalog_matching_and_formatting():
    found = ref.find_references("How does pipelining and forwarding handle hazards in the CPU datapath?")
    assert found and "Computer Organization and Design" in found[0]["title"]
    assert ref.find_references("zzzz") == []
    assert "Python Software Foundation" in ref.format_reference(ref.find_references("python list comprehension")[0])


def test_unverified_links_and_dois_are_removed_but_catalog_urls_kept():
    text = "See https://docs.python.org/3/library/ast.html and https://totally-made-up.org/paper and doi 10.1234/fake.5678."
    out, removed = ref.sanitize_links(text)
    assert "docs.python.org/3/library/ast.html" in out and "totally-made-up" not in out and "10.1234" not in out and removed == 2


def test_references_block_distinguishes_uploaded_from_catalog():
    md = ref.references_markdown(ref.find_references("arduino"), [("notes.pdf", 4), ("notes.pdf", 4), ("notes.pdf", 2)])
    assert md.count("notes.pdf, page 4") == 1 and "page 2" in md and "Curated reference list" in md and "not a live search" in md
    assert ref.references_markdown([], None) == ""
