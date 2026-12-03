"""PDF Learning Assistant. PDFs live only in this session's memory; nothing is stored unless the student saves a result."""
from __future__ import annotations

import streamlit as st

import config
from tools import pdf_analyzer
from utils.document_retrieval import DocumentStore, extract_document
from utils.guardrails import check_user_text
from utils.validators import ValidationError
from views._common import goto, keep, level_selector, record_activity, render_output, show_error


def _store() -> DocumentStore:
    return st.session_state.setdefault("doc_store", DocumentStore())


def _reset_uploader() -> None:
    _store().clear()
    st.session_state["pdf_uploader_n"] = st.session_state.get("pdf_uploader_n", 0) + 1
    st.session_state.pop("pdf_result", None)


def _sync(files) -> None:
    """Make the in-memory store mirror the uploader: parse new files, drop removed ones."""
    store, names = _store(), {f.name for f in files[: config.MAX_PDF_FILES]}
    for doc in list(store.documents):
        if doc.filename not in names:
            store.remove(doc.filename)
    if len(files) > config.MAX_PDF_FILES:
        st.warning(f"Only the first {config.MAX_PDF_FILES} files are used. Remove some files to choose others.")
    for f in files[: config.MAX_PDF_FILES]:
        if any(d.filename == f.name for d in store.documents):
            continue
        try:
            with st.spinner(f"Reading {f.name}…"):
                store.add(extract_document(f.name, f.getvalue()))
        except ValidationError as exc:
            st.error(str(exc))
        except Exception:
            st.error(f"'{f.name}' could not be processed. Please try another file.")


def _make(page: str, source_state: dict) -> None:
    goto(page, **source_state)


def render() -> None:
    keep("pdf_question")
    st.title("PDF Learning Assistant")
    st.info("🔒 Your PDFs are processed **temporarily** in this session and are **not saved**. Use Clear (or close the tab) to remove them. "
            "Scanned PDFs without selectable text need OCR first.")
    level = level_selector("pdf")
    n = st.session_state.get("pdf_uploader_n", 0)
    files = st.file_uploader(f"Upload lecture PDFs (up to {config.MAX_PDF_FILES} files, {config.MAX_PDF_MB} MB and {config.MAX_PDF_PAGES} pages each)",
                             type=["pdf"], accept_multiple_files=True, key=f"pdf_files_{n}")
    _sync(files or [])
    store = _store()
    if store.is_empty:
        st.caption("Upload a PDF to summarize it, extract definitions and formulas, or ask questions with page citations.")
        return
    for doc in store.documents:
        st.markdown(f"📄 **{doc.filename}** · {doc.page_count} pages · {len(doc.chunks)} searchable passages")
        for w in doc.warnings:
            st.warning(w)
    st.button("🗑️ Clear documents", on_click=_reset_uploader, key="pdf_clear")

    st.subheader("What would you like to do?")
    c1, c2, c3 = st.columns(3)
    task = next((t for t, label in (("summary", "Summarize"), ("definitions", "Key definitions"), ("formulas", "Formulas & principles"))
                 if {"summary": c1, "definitions": c2, "formulas": c3}[t].button(label, key=f"pdf_{t}")), None)
    question = st.text_input("Or ask a question about your documents", key="pdf_question", placeholder="e.g. What is the difference between forwarding and stalling?")
    ask = st.button("Ask", type="primary", key="pdf_ask")
    try:
        if task:
            with st.spinner("Reading your documents…"):
                st.session_state["pdf_result"] = pdf_analyzer.analyze_documents(store, task, level)
            record_activity("pdf_" + task, store.documents[0].filename)
        elif ask:
            guard = check_user_text(question, has_context=True)
            if not guard.allowed:
                raise ValidationError(guard.message)
            with st.spinner("Searching your documents…"):
                st.session_state["pdf_result"] = pdf_analyzer.answer_from_documents(store, question, level)
            record_activity("pdf_question", question[:100])
    except Exception as exc:
        show_error(exc)
    if out := st.session_state.get("pdf_result"):
        st.divider()
        render_output(out, "pdf")
        if out.data.get("cited"):
            st.caption("Citations are checked against the passages that were actually retrieved.")

    st.divider()
    st.subheader("Turn your documents into study tools")
    a, b = st.columns(2)
    a.button("📝 Quiz from these PDFs", on_click=_make, args=("Quiz and Practice", {"quiz_prefill": {"topic": f"Key ideas in {store.documents[0].filename}", "source": "documents"}}), key="pdf_quiz")
    b.button("📚 Reviewer from these PDFs", on_click=_make, args=("Study Reviewer", {"rev_prefill": {"topic": f"{store.documents[0].filename}", "source": "documents"}}), key="pdf_rev")
