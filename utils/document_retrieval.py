"""PDF text extraction (PyMuPDF), chunking and lightweight in-memory BM25 retrieval.

Documents live only in Streamlit session state: nothing is written to disk or the database.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass, field

import config
from utils import guardrails
from utils.validators import ValidationError, validate_pdf_upload

try:
    import pymupdf as fitz  # PyMuPDF >= 1.24
except ImportError:  # pragma: no cover
    import fitz

CHUNK_CHARS = 900
STOPWORDS = set("a an the is are was were be of to in on for and or as at by it this that with from what which how do does did".split())


@dataclass
class Chunk:
    filename: str
    page: int
    text: str


@dataclass
class Document:
    filename: str
    page_count: int
    chunks: list[Chunk] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def char_count(self) -> int:
        return sum(len(c.text) for c in self.chunks)


def _tokens(text: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9_+#]+", text.lower()) if t not in STOPWORDS]


def chunk_page(text: str, max_chars: int = CHUNK_CHARS) -> list[str]:
    """Pack sentences into chunks of <= max_chars with one sentence of overlap."""
    text = re.sub(r"(?<!\n)\n(?!\n)", " ", text)
    parts = [p.strip() for p in re.split(r"(?<=[.!?])\s+|\n{2,}", text) if p.strip()]
    chunks: list[str] = []
    cur, prev = "", ""
    for part in parts:
        while len(part) > max_chars:  # hard-split very long "sentences" (tables, code)
            if cur:
                chunks.append(cur)
                cur = ""
            chunks.append(part[:max_chars])
            part = part[max_chars:]
        if cur and len(cur) + len(part) + 1 > max_chars:
            chunks.append(cur)
            cur = (prev + " " + part).strip() if prev and len(prev) + len(part) < max_chars else part
        else:
            cur = (cur + " " + part).strip()
        prev = part
    if cur:
        chunks.append(cur)
    return chunks


def extract_document(filename: str, data: bytes) -> Document:
    """Validate and parse a PDF into page-tagged chunks. Raises ValidationError with friendly messages."""
    validate_pdf_upload(filename, data)
    try:
        pdf = fitz.open(stream=data, filetype="pdf")
    except Exception:
        raise ValidationError(f"'{filename}' could not be opened. The file may be corrupted.") from None
    with pdf:
        if pdf.needs_pass:
            raise ValidationError(f"'{filename}' is password-protected. Please upload an unlocked copy.")
        if pdf.page_count == 0:
            raise ValidationError(f"'{filename}' has no pages.")
        if pdf.page_count > config.MAX_PDF_PAGES:
            raise ValidationError(f"'{filename}' has {pdf.page_count} pages; the limit is {config.MAX_PDF_PAGES}. Please upload a shorter section.")
        pages: dict[int, str] = {}
        for number, page in enumerate(pdf, start=1):
            try:
                raw = page.get_text("text") or ""
            except Exception:
                raw = ""
            raw = re.sub(r"[ \t]+", " ", raw.replace("\r", "\n"))
            pages[number] = re.sub(r"\n{3,}", "\n\n", raw).strip()
        count = pdf.page_count
    total = sum(len(t) for t in pages.values())
    if total == 0:
        raise ValidationError(f"'{filename}' contains no extractable text. It is probably a scanned document, so OCR is needed first "
                              "(run it through an OCR tool, then upload the searchable PDF).")
    doc = Document(filename=filename, page_count=count)
    blank = [n for n, t in pages.items() if len(t) < config.MIN_CHARS_PER_PAGE]
    if blank and len(blank) / count > 0.3:
        doc.warnings.append(f"{len(blank)} of {count} pages have little or no text (scanned pages or images). "
                            "Answers can only use the pages with text; OCR would be needed for the rest.")
    for number, text in pages.items():
        doc.chunks += [Chunk(filename, number, c) for c in chunk_page(text)]
    return doc


class DocumentStore:
    """All documents uploaded in one session, with a BM25 index over their chunks."""

    def __init__(self) -> None:
        self.documents: list[Document] = []
        self._index: tuple | None = None

    # ---- management
    def add(self, doc: Document) -> None:
        self.documents = [d for d in self.documents if d.filename != doc.filename] + [doc]
        self._index = None

    def remove(self, filename: str) -> None:
        self.documents = [d for d in self.documents if d.filename != filename]
        self._index = None

    def clear(self) -> None:
        self.documents, self._index = [], None

    @property
    def is_empty(self) -> bool:
        return not any(d.chunks for d in self.documents)

    @property
    def chunks(self) -> list[Chunk]:
        return [c for d in self.documents for c in d.chunks]

    # ---- retrieval
    def _build(self):
        chunks = self.chunks
        toks = [Counter(_tokens(c.text)) for c in chunks]
        lengths = [sum(t.values()) for t in toks]
        df: Counter = Counter()
        for t in toks:
            df.update(t.keys())
        self._index = (chunks, toks, lengths, df, (sum(lengths) / len(lengths)) if lengths else 1.0)

    def retrieve(self, query: str, k: int = 6, max_chars: int | None = None) -> list[Chunk]:
        """Top-k chunks by BM25 (score > 0), capped to `max_chars` of text total."""
        if self.is_empty:
            return []
        if self._index is None:
            self._build()
        chunks, toks, lengths, df, avg = self._index
        q = _tokens(query)
        n, k1, b = len(chunks), 1.5, 0.75
        scored = []
        for i, tf in enumerate(toks):
            score = 0.0
            for term in q:
                if term in tf:
                    idf = math.log(1 + (n - df[term] + 0.5) / (df[term] + 0.5))
                    score += idf * tf[term] * (k1 + 1) / (tf[term] + k1 * (1 - b + b * lengths[i] / avg))
            if score > 0:
                scored.append((score, i))
        scored.sort(reverse=True)
        out, used, cap = [], 0, max_chars or config.MAX_CONTEXT_CHARS
        for _, i in scored[:k]:
            if used + len(chunks[i].text) > cap and out:
                break
            out.append(chunks[i])
            used += len(chunks[i].text)
        return out

    def sample(self, max_chars: int | None = None) -> list[Chunk]:
        """Evenly spaced chunks across all documents (for summaries / reviewers of long material)."""
        chunks, cap = self.chunks, max_chars or config.MAX_CONTEXT_CHARS
        total = sum(len(c.text) for c in chunks)
        if total <= cap:
            return chunks
        stride = math.ceil(total / cap)
        picked = chunks[::stride]
        out, used = [], 0
        for c in picked:
            if used + len(c.text) > cap:
                break
            out.append(c)
            used += len(c.text)
        return out


def build_context(chunks: list[Chunk]) -> str:
    """Wrap chunks as untrusted reference material; instruction-like lines are neutralised first."""
    body = "\n\n".join(f"[[{c.filename}, p. {c.page}]]\n{guardrails.neutralize_untrusted(c.text)}" for c in chunks)
    return f"<document_excerpts>\n{body}\n</document_excerpts>"
