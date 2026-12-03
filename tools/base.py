"""Shared pieces for all tools: the ToolOutput container and prompt/validation helpers."""
from __future__ import annotations

from dataclasses import dataclass, field

from utils import gemini_client as ai
from utils.formatting import number_lines
from utils.references import find_references, references_markdown, sanitize_links
from utils.validators import missing_sections


@dataclass
class ToolOutput:
    """What every tool returns. `content` is Markdown for students; `data` holds structured extras."""
    tool: str
    title: str
    content: str
    output_type: str = "Other Learning Materials"   # one of utils.helpers.OUTPUT_TYPES
    data: dict = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    references: list[dict] = field(default_factory=list)


def code_block(code: str, language: str) -> str:
    """Wrap code (with real line numbers) as untrusted data for the prompt."""
    return f'<student_code language="{language}">\n{number_lines(code)}\n</student_code>'


def clean_answer(text: str, topic_hint: str, *, extra_allowed: set[str] | None = None,
                 with_refs: bool = True) -> tuple[str, list[dict], list[str]]:
    """Remove unverified links/DOIs and pick curated references. Returns (text, refs, warnings)."""
    text, removed = sanitize_links(text, extra_allowed)
    warnings = [f"{removed} unverified link(s)/DOI(s) were removed from the AI's answer."] if removed else []
    return text, (find_references(topic_hint) if with_refs else []), warnings


def with_references(text: str, refs: list[dict], doc_pairs=None) -> str:
    return text + references_markdown(refs, doc_pairs)


def generate_with_sections(prompt: str, *, system: str, required: list[str], history=None, images=None,
                           temperature: float = 0.4) -> tuple[str, list[str]]:
    """Generate text that must contain `required` section titles. Retries once. Returns (text, still_missing)."""
    text = ai.generate_text(prompt, system=system, history=history, images=images, temperature=temperature)
    missing = missing_sections(text, required)
    if not missing:
        return text, []
    retry = (prompt + "\n\nIMPORTANT: your answer MUST contain all of these section headings: "
             + ", ".join(required) + f". These were missing from your previous attempt: {', '.join(missing)}.")
    text = ai.generate_text(retry, system=system, history=history, images=images, temperature=temperature)
    return text, missing_sections(text, required)
