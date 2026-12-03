"""General Computer Engineering tutor (AI Learning Buddy). Also used for digital-logic/architecture questions."""
from __future__ import annotations

from tools.base import ToolOutput, clean_answer, with_references
from utils import gemini_client as ai
from utils.formatting import split_follow_ups
from utils.prompts import system_prompt
from utils.validators import validate_message

DOMAIN_EXTRA = {
    "general": "",
    "digital_logic": ("Domain: digital logic. Show every step of Boolean algebra, conversions and truth tables, and double-check that "
                      "each result is consistent with the expression before you state it."),
    "architecture": ("Domain: computer organisation and architecture. Relate ideas to hardware (datapath, memory hierarchy, "
                     "pipeline, instruction set) and to what software sees."),
}


def answer_question(question: str, level: str, *, history: list[dict] | None = None, domain: str = "general") -> ToolOutput:
    question = validate_message(question)
    prompt = f"""<student_question>{question}</student_question>
Answer as a tutor following the progressive structure when it fits (concept, basic principle, simple example, practical
application, a slightly harder example, then a quick check). Keep simple questions short. Do not add a bibliography.
Finish with exactly one last line: FOLLOW_UPS: <question 1> | <question 2> | <question 3>  (short questions the student might ask next)."""
    system = system_prompt(level, DOMAIN_EXTRA.get(domain, ""))
    raw = ai.generate_text(prompt, system=system, history=history)
    text, follow_ups = split_follow_ups(raw)
    text, refs, warnings = clean_answer(text, f"{domain} {question}")
    return ToolOutput("answer_cpe_question", "Answer", with_references(text, refs), "Concept Explanation",
                      {"follow_ups": follow_ups, "domain": domain}, warnings, refs)
