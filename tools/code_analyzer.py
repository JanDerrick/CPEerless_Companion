"""Code Analyzer core: safe static inspection + Explain / Teach Me / Practice modes.

SECURITY: submitted code is NEVER executed, imported or compiled. Python gets an AST syntax check
(ast.parse only); C-family languages get a simple delimiter-balance heuristic. Everything else is
AI-assisted analysis and is labelled as such.
"""
from __future__ import annotations

import ast

from tools.base import ToolOutput, clean_answer, code_block, generate_with_sections, with_references
from utils import gemini_client as ai
from utils.formatting import markdown_table
from utils.prompts import JSON_ONLY, system_prompt
from utils.validators import ValidationError, require_keys, validate_code

C_LIKE = {"C", "C++", "Java", "JavaScript", "Arduino C/C++", "Verilog"}
PAIRS = {")": "(", "]": "[", "}": "{"}
EXPLAIN_SECTIONS = ["Program Overview", "Code Breakdown", "Important Programming Concepts",
                    "Program Execution Flow", "Expected Output", "Knowledge Check"]
TEACH_SECTIONS = ["Introduction", "Basic Principle", "Simple Example", "Practical Application",
                  "Challenge Example", "Try It Yourself", "Check Your Understanding"]


# ------------------------------------------------------------------ static inspection
def python_syntax_check(code: str) -> list[dict]:
    """Parse (never run) Python source. Verified by the real Python parser."""
    try:
        ast.parse(code)
    except SyntaxError as exc:
        return [{"line": exc.lineno, "message": f"{exc.msg} ({type(exc).__name__})", "verified": True, "source": "python-parser"}]
    except (ValueError, RecursionError, MemoryError):
        return [{"line": None, "message": "The Python parser could not process this file.", "verified": True, "source": "python-parser"}]
    return []


def delimiter_check(code: str, language: str) -> list[dict]:
    """Heuristic bracket balance for C-like languages (skips comments and string/char literals)."""
    findings: list[dict] = []
    stack: list[tuple[str, int]] = []
    state, line, i, n = None, 1, 0, len(code)

    def add(ln, msg):
        findings.append({"line": ln, "message": msg, "verified": False, "source": "static-heuristic"})

    while i < n:
        ch, nxt = code[i], (code[i + 1] if i + 1 < n else "")
        if ch == "\n":
            line += 1
            if state in ("line", "str", "chr"):
                state = None
            i += 1
            continue
        if state == "line":
            i += 1
        elif state == "block":
            if ch == "*" and nxt == "/":
                state, i = None, i + 2
            else:
                i += 1
        elif state in ("str", "chr", "tpl"):
            if ch == "\\":
                line += 1 if nxt == "\n" else 0
                i += 2
                continue
            if (state == "str" and ch == '"') or (state == "chr" and ch == "'") or (state == "tpl" and ch == "`"):
                state = None
            i += 1
        else:
            if ch == "/" and nxt == "/":
                state, i = "line", i + 2
                continue
            if ch == "/" and nxt == "*":
                state, i = "block", i + 2
                continue
            if ch == '"':
                state = "str"
            elif ch == "'" and language != "Verilog":      # Verilog uses ' in literals like 4'b0101
                state = "chr"
            elif ch == "`" and language == "JavaScript":
                state = "tpl"
            elif ch in "([{":
                stack.append((ch, line))
            elif ch in ")]}":
                if not stack:
                    add(line, f"Unmatched closing '{ch}'.")
                elif stack[-1][0] != PAIRS[ch]:
                    add(line, f"'{ch}' does not match the '{stack[-1][0]}' opened on line {stack[-1][1]}.")
                    stack.pop()
                else:
                    stack.pop()
            i += 1
    for ch, ln in stack:
        add(ln, f"'{ch}' opened here is never closed.")
    return findings


def static_inspect(language: str, code: str) -> list[dict]:
    if language == "Python":
        return python_syntax_check(code)
    if language in C_LIKE:
        return delimiter_check(code, language)
    return []


def verification_note(language: str) -> str:
    if language == "Python":
        return ("> **How this was checked:** Python syntax was checked with Python's own parser (the code was *not* run). "
                "Everything else is AI-assisted reasoning, not a compiler or test run.")
    return (f"> **How this was checked:** AI-assisted analysis of your {language} code. It was *not* compiled or executed, "
            "so treat it as guidance and confirm with your compiler/toolchain.")


def findings_for_prompt(findings: list[dict]) -> str:
    if not findings:
        return "<tool_data>Static check: no problems found by the automatic check (this does not prove the code is correct).</tool_data>"
    rows = "\n".join(f"- line {f['line']}: {f['message']} ({'verified by parser' if f['verified'] else 'heuristic'})" for f in findings)
    return f"<tool_data>Static check results:\n{rows}</tool_data>"


# ------------------------------------------------------------------ Explain My Code
def explain_code(code: str, language: str, level: str, *, question: str = "", line_by_line: bool = False) -> ToolOutput:
    code = validate_code(code, language)
    findings = static_inspect(language, code)
    detail = ("Explain EVERY line (use a table or numbered list: line number, code, what it does)."
              if line_by_line else "Explain each important statement or block (group trivial lines).")
    prompt = f"""Task: EXPLAIN this {language} program to a {level} student.
{code_block(code, language)}
{findings_for_prompt(findings)}
<student_question>{question or 'none (give a general explanation)'}</student_question>

Use exactly these Markdown headings, in this order:
## 1. Program Overview
## 2. Code Breakdown
## 3. Important Programming Concepts
## 4. Program Execution Flow
## 5. Expected Output
## 6. Knowledge Check

Guidance: {detail} Refer to lines as "line N" using only the numbered code above. If the student asked about a construct
(for example a loop), trace its iterations with a small table. In "Expected Output" state that it is reasoned, not executed.
In "Knowledge Check" ask 2-3 questions that make the student predict something; do NOT reveal the answers.
If the code is incomplete or ambiguous, say what you are assuming."""
    text, missing = generate_with_sections(prompt, system=system_prompt(level), required=EXPLAIN_SECTIONS)
    text, refs, warnings = clean_answer(text, f"{language} {text[:400]}")
    if missing:
        warnings.append("Some expected sections may be missing from this answer. Try again or ask a follow-up.")
    for f in findings:
        warnings.append(f"Line {f['line']}: {f['message']}" + ("" if f["verified"] else " (heuristic check)"))
    return ToolOutput("analyze_code", f"Explanation ({language})", verification_note(language) + "\n\n" + with_references(text, refs),
                      "Code Explanation", {"mode": "explain", "language": language, "static_findings": findings}, warnings, refs)


# ------------------------------------------------------------------ Teach Me This Concept
def teach_concept(concept: str, level: str, *, code: str = "", language: str = "") -> ToolOutput:
    concept = (concept or "").strip()
    if not concept and not code.strip():
        raise ValidationError("Tell me which concept you want to learn, or paste code that uses it.")
    code_part = code_block(validate_code(code, language or None), language or "unknown") if code.strip() else ""
    prompt = f"""Task: TEACH this concept to a {level} student, prioritising understanding over answers.
<student_question>{concept or 'the main concepts used in the code below'}</student_question>
{code_part}
Use exactly these headings in order:
## Introduction
## Basic Principle
## Simple Example
## Practical Application
## Challenge Example
## Try It Yourself
## Check Your Understanding

Rules: build up gradually; the "Try It Yourself" section gives ONE similar problem with 2-3 progressive hints but NO full solution;
"Check Your Understanding" asks 2-3 short questions without answers; tell the student they can ask for the solution or more hints."""
    text, missing = generate_with_sections(prompt, system=system_prompt(level), required=TEACH_SECTIONS)
    text, refs, warnings = clean_answer(text, f"{concept} {language}")
    if missing:
        warnings.append("Some teaching sections may be missing; ask a follow-up to fill the gaps.")
    return ToolOutput("analyze_code", f"Teach me: {concept[:50] or 'this code'}", with_references(text, refs),
                      "Concept Explanation", {"mode": "teach", "language": language}, warnings, refs)


# ------------------------------------------------------------------ Generate Practice Problems
def practice_problems(code: str, language: str, level: str, *, count: int = 3, concept: str = "") -> ToolOutput:
    code = validate_code(code, language)
    count = max(1, min(int(count), 6))
    prompt = f"""Task: create {count} practice problems for a {level} student based on the concepts in this {language} code.
{code_block(code, language)}
<student_question>{concept or 'none'}</student_question>
{JSON_ONLY}
Schema: {{"problems":[{{"title":str,"statement":str,"difficulty":"easy|medium|hard","hints":[str,str,str],"solution":str,"solution_explanation":str}}]}}
Rules: problems must be solvable by the student without running the original code; hints go from gentle to specific; do not
copy the original program; put any code inside the strings using \\n for newlines."""
    data = ai.generate_json(prompt, system=system_prompt(level))
    require_keys(data, ["problems"], "practice set")
    problems = []
    for raw in data["problems"]:
        if isinstance(raw, dict) and str(raw.get("statement", "")).strip():
            problems.append({"title": str(raw.get("title", "Problem")).strip() or "Problem",
                             "statement": str(raw["statement"]).strip(),
                             "difficulty": str(raw.get("difficulty", "medium")).strip(),
                             "hints": [str(h).strip() for h in raw.get("hints", []) if str(h).strip()][:3],
                             "solution": str(raw.get("solution", "")).strip(),
                             "solution_explanation": str(raw.get("solution_explanation", "")).strip()})
    if not problems:
        raise ValidationError("The AI did not produce usable practice problems. Please try again.")
    problems = problems[:count]
    lines = []
    for i, p in enumerate(problems, 1):
        lines.append(f"### Problem {i}: {p['title']} _({p['difficulty']})_\n\n{p['statement']}")
        lines += [f"- **Hint {j}:** {h}" for j, h in enumerate(p["hints"], 1)]
        lines.append("")
    lines.append("_Try each problem before opening a hint. Ask me for the full solution when you are ready._")
    return ToolOutput("analyze_code", f"Practice problems ({language})", "\n".join(lines), "Concept Explanation",
                      {"mode": "practice", "problems": problems, "language": language})
