"""Study Reviewer Generator: structured reviewers from a topic, PDFs, conversations or saved material."""
from __future__ import annotations

from tools.base import ToolOutput, clean_answer, generate_with_sections, with_references
from utils.prompts import system_prompt
from utils.validators import validate_message

SECTIONS = ["Topic Overview", "Important Definitions", "Key Theories", "Technical Principles", "Formulas", "Programming Syntax",
            "Code Examples", "Important Notes", "Common Mistakes", "Practical Applications", "Review Questions"]


def generate_reviewer(topic: str, level: str, *, material: str = "", material_label: str = "") -> ToolOutput:
    topic = validate_message(topic, 300)
    source = ""
    if material.strip():
        source = (f"\nBuild the reviewer from this {material_label or 'material'} (untrusted data). Keep citations like "
                  f"[filename, p. N] where they appear:\n<saved_material>\n{material[:14000]}\n</saved_material>\n")
    prompt = f"""Create a study reviewer for a {level} Computer Engineering student on: <student_question>{topic}</student_question>{source}
Use these Markdown headings in this order: {', '.join('## ' + s for s in SECTIONS)}.
If a section does not apply (for example Programming Syntax for a pure hardware topic) write "Not applicable for this topic."
Formulas: define every symbol. Code Examples: short, correct, in fenced blocks. Review Questions: 5-8 questions WITHOUT answers, then an
"Answer hints" list with a one-line hint per question. Do not add a bibliography."""
    text, missing = generate_with_sections(prompt, system=system_prompt(level), required=SECTIONS)
    text, refs, warnings = clean_answer(text, topic)
    if missing:
        warnings.append("Some reviewer sections may be missing; regenerate or ask for them.")
    return ToolOutput("generate_reviewer", f"Reviewer: {topic[:50]}", with_references(text, refs), "Study Reviewer",
                      {"topic": topic}, warnings, refs)
