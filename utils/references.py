"""Reference handling. The app NEVER lets the AI invent sources.

* The model is told not to output citations, URLs or DOIs of its own.
* This module appends references from a small curated catalog (matched by topic keywords)
  and page citations for uploaded documents (verified against the retrieved text).
* Any URL/DOI the model still emits that is not on the allow-list is removed.

The catalog is curated by the project maintainers from well-known course references. It is NOT a
live search; maintainers should confirm editions and add entries for their own curriculum.
"""
from __future__ import annotations

import re

CATALOG_NOTE = ("Curated reference list (not a live search and not independently verified by the AI). "
                "Confirm the edition and page numbers with your library or instructor.")

CATALOG: list[dict] = [
    {"authors": "Patterson, D. A., & Hennessy, J. L.", "year": "2020", "publisher": "Morgan Kaufmann",
     "title": "Computer Organization and Design RISC-V Edition: The Hardware/Software Interface (2nd ed.)",
     "tags": ["architecture", "cpu", "pipeline", "pipelining", "datapath", "hazard", "forwarding", "instruction set",
              "assembly", "cache", "memory hierarchy", "risc-v", "processor"]},
    {"authors": "Hennessy, J. L., & Patterson, D. A.", "year": "2017", "publisher": "Morgan Kaufmann",
     "title": "Computer Architecture: A Quantitative Approach (6th ed.)",
     "tags": ["architecture", "performance", "cache", "memory hierarchy", "pipeline", "parallelism"]},
    {"authors": "Mano, M. M., & Ciletti, M. D.", "year": "2018", "publisher": "Pearson",
     "title": "Digital Design: With an Introduction to the Verilog HDL, VHDL, and SystemVerilog (6th ed.)",
     "tags": ["logic", "boolean", "karnaugh", "k-map", "flip-flop", "latch", "counter", "register", "multiplexer",
              "combinational", "sequential", "verilog", "vhdl", "truth table", "logic gate"]},
    {"authors": "Floyd, T. L.", "year": "2015", "publisher": "Pearson", "title": "Digital Fundamentals (11th ed.)",
     "tags": ["logic gate", "binary", "number system", "boolean", "flip-flop", "counter", "digital"]},
    {"authors": "Horowitz, P., & Hill, W.", "year": "2015", "publisher": "Cambridge University Press",
     "title": "The Art of Electronics (3rd ed.)",
     "tags": ["electronics", "circuit", "resistor", "capacitor", "transistor", "diode", "op amp", "voltage", "current", "sensor"]},
    {"authors": "Kernighan, B. W., & Ritchie, D. M.", "year": "1988", "publisher": "Prentice Hall",
     "title": "The C Programming Language (2nd ed.)",
     "tags": ["c language", "pointer", "array", "for loop", "struct", " in c"]},
    {"authors": "Cormen, T. H., Leiserson, C. E., Rivest, R. L., & Stein, C.", "year": "2022", "publisher": "MIT Press",
     "title": "Introduction to Algorithms (4th ed.)",
     "tags": ["algorithm", "data structure", "sorting", "big-o", "complexity", "tree", "graph"]},
    {"authors": "Tanenbaum, A. S., & Bos, H.", "year": "2015", "publisher": "Pearson", "title": "Modern Operating Systems (4th ed.)",
     "tags": ["operating system", "process", "scheduling", "deadlock", "memory management", "thread"]},
    {"authors": "Kurose, J. F., & Ross, K. W.", "year": "2021", "publisher": "Pearson",
     "title": "Computer Networking: A Top-Down Approach (8th ed.)",
     "tags": ["network", "tcp", "ip address", "routing", "protocol", "http", "osi"]},
    {"authors": "Python Software Foundation", "title": "Python 3 documentation", "url": "https://docs.python.org/3/",
     "tags": ["python"]},
    {"authors": "Arduino", "title": "Arduino Language Reference", "url": "https://docs.arduino.cc/language-reference/",
     "tags": ["arduino", "sketch", "digitalwrite", "analogread", "pinmode"]},
    {"authors": "Espressif Systems", "title": "ESP-IDF Programming Guide", "url": "https://docs.espressif.com/projects/esp-idf/en/latest/",
     "tags": ["esp32", "esp-idf", "gpio", "wifi"]},
    {"authors": "cppreference.com", "title": "C++ reference", "url": "https://en.cppreference.com/", "tags": ["c++", "stl"]},
    {"authors": "MDN Web Docs", "title": "JavaScript", "url": "https://developer.mozilla.org/en-US/docs/Web/JavaScript",
     "tags": ["javascript"]},
    {"authors": "Oracle", "title": "The Java Tutorials", "url": "https://docs.oracle.com/javase/tutorial/", "tags": ["java", "oop"]},
]

URL_RE = re.compile(r"https?://[^\s)>\]\"']+")
DOI_RE = re.compile(r"\b10\.\d{4,9}/[^\s)>\]\"']+")
DOC_CITE_RE = re.compile(r"\[([^\[\]]+?),\s*p\.?\s*(\d+)\]")


def find_references(text: str, limit: int = 3) -> list[dict]:
    """Return up to `limit` catalog entries whose tags best match `text`."""
    low = f" {(text or '').lower()} "
    scored = []
    for ref in CATALOG:
        hits = sum(1 for tag in ref["tags"] if tag in low)
        if hits:
            scored.append((hits, ref))
    scored.sort(key=lambda pair: -pair[0])
    return [ref for _, ref in scored[:limit]]


def format_reference(ref: dict) -> str:
    parts = [ref["authors"]]
    if ref.get("year"):
        parts.append(f"({ref['year']}).")
    parts.append(f"*{ref['title']}*.")
    if ref.get("publisher"):
        parts.append(f"{ref['publisher']}.")
    if ref.get("url"):
        parts.append(ref["url"])
    return " ".join(parts)


def references_markdown(refs: list[dict], doc_pairs: list[tuple[str, int]] | None = None) -> str:
    """Build the 'References' block appended to answers. Empty string when there is nothing to cite."""
    lines = []
    if doc_pairs:
        lines.append("**From your uploaded material**")
        lines += [f"- {name}, page {page}" for name, page in sorted(set(doc_pairs))]
    if refs:
        lines.append("**Suggested references (curated catalog)**")
        lines += [f"- {format_reference(r)}" for r in refs]
        lines.append(f"\n_{CATALOG_NOTE}_")
    return "\n\n---\n#### References\n" + "\n".join(lines) if lines else ""


def allowed_urls() -> set[str]:
    return {r["url"] for r in CATALOG if r.get("url")}


def sanitize_links(text: str, extra_allowed: set[str] | None = None) -> tuple[str, int]:
    """Remove URLs/DOIs the model produced that are not on the allow-list. Returns (text, removed_count)."""
    allowed = allowed_urls() | (extra_allowed or set())
    removed = 0

    def _url(m: re.Match) -> str:
        nonlocal removed
        url = m.group(0).rstrip(".,;")
        if any(url.startswith(a.rstrip("/")) for a in allowed):
            return m.group(0)
        removed += 1
        return "[link removed: unverified]"

    def _doi(m: re.Match) -> str:
        nonlocal removed
        removed += 1
        return "[DOI removed: unverified]"

    text = URL_RE.sub(_url, text or "")
    text = DOI_RE.sub(_doi, text)
    return text, removed


def validate_doc_citations(text: str, chunks) -> tuple[str, list[tuple[str, int]], int]:
    """Keep only citations like [file.pdf, p. 3] that match a retrieved chunk. Returns (text, valid_pairs, removed)."""
    valid = {(c.filename, c.page) for c in chunks}
    kept: list[tuple[str, int]] = []
    removed = 0

    def _check(m: re.Match) -> str:
        nonlocal removed
        pair = (m.group(1).strip(), int(m.group(2)))
        if pair in valid:
            kept.append(pair)
            return m.group(0)
        removed += 1
        return "[citation removed: not found in the retrieved text]"

    return DOC_CITE_RE.sub(_check, text or ""), kept, removed
