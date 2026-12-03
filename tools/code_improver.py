"""Improve My Code: readability/structure/efficiency suggestions. The original code is never overwritten."""
from __future__ import annotations

import difflib

from tools.base import ToolOutput, clean_answer, code_block
from tools.code_analyzer import verification_note
from utils import gemini_client as ai
from utils.formatting import strip_code_fences
from utils.prompts import JSON_ONLY, system_prompt
from utils.validators import require_keys, validate_code


def improve_code(code: str, language: str, level: str, *, goal: str = "") -> ToolOutput:
    code = validate_code(code, language)
    prompt = f"""Task: suggest IMPROVEMENTS to this {language} code for a {level} student: readability, naming, unnecessary statements,
better structures, alternative approaches, inefficient algorithms, and time/space complexity only when justified.
{code_block(code, language)}
<student_question>{goal or 'general improvement'}</student_question>
{JSON_ONLY}
Schema: {{"overview":str,"improvements":[{{"title":str,"category":str,"why":str,"before":str,"after":str}}],
"improved_code":str,"complexity_notes":str,"alternatives":[str]}}
Rules: behaviour must stay the same unless you say otherwise; explain WHY each change is better; do not claim speedups you cannot justify;
"improved_code" is the complete improved program; you did not compile or run anything."""
    data = ai.generate_json(prompt, system=system_prompt(level))
    require_keys(data, ["overview", "improvements"], "improvement report")
    lang = language.lower().split()[0]
    improvements = [i for i in data["improvements"] if isinstance(i, dict) and str(i.get("title", "")).strip()]
    improved = strip_code_fences(str(data.get("improved_code") or ""))
    out = [verification_note(language), "", f"## Overview\n{str(data['overview']).strip()}", ""]
    for n, imp in enumerate(improvements, 1):
        out.append(f"### {n}. {imp['title']} _({imp.get('category', 'general')})_")
        out.append(f"**Why it's better:** {imp.get('why', '')}")
        if str(imp.get("before", "")).strip():
            out += ["**Before:**", f"```{lang}\n{str(imp['before']).strip()}\n```"]
        if str(imp.get("after", "")).strip():
            out += ["**After:**", f"```{lang}\n{str(imp['after']).strip()}\n```"]
        out.append("")
    if str(data.get("complexity_notes", "")).strip():
        out += ["## Complexity notes", str(data["complexity_notes"]).strip(), ""]
    alts = [str(a).strip() for a in data.get("alternatives", []) if str(a).strip()]
    if alts:
        out += ["## Alternative approaches"] + [f"- {a}" for a in alts] + [""]
    diff = ""
    if improved:
        diff = "\n".join(difflib.unified_diff(code.splitlines(), improved.splitlines(), "your original", "suggested", lineterm=""))
        out += ["## Suggested improved version", "_Shown separately; your original code was not changed._", f"```{lang}\n{improved}\n```"]
        if diff:
            out += ["### What changed", f"```diff\n{diff}\n```"]
    text, _, warnings = clean_answer("\n".join(out), "", with_refs=False)
    return ToolOutput("improve_code", f"Improvements ({language})", text, "Code Improvement",
                      {"mode": "improve", "corrected_code": improved, "original_code": code, "language": language}, warnings)
