"""Debug My Code: structured issue list with verified line numbers and a separately shown correction."""
from __future__ import annotations

import difflib

from tools.base import ToolOutput, clean_answer, code_block
from tools.code_analyzer import findings_for_prompt, static_inspect, verification_note
from utils import gemini_client as ai
from utils.formatting import strip_code_fences
from utils.prompts import JSON_ONLY, system_prompt
from utils.validators import require_keys, validate_code

SEVERITY_LABEL = {"confirmed": "Confirmed", "possible": "Possible issue"}


def locate_line(lines: list[str], line, snippet: str) -> tuple[int | None, bool]:
    """Never trust a model's line number blindly. Returns (line or None, verified_by_snippet)."""
    snippet = (snippet or "").strip()
    n = len(lines)
    if isinstance(line, int) and not isinstance(line, bool) and 1 <= line <= n:
        text = lines[line - 1]
        if not snippet or snippet in text or (text.strip() and text.strip() in snippet):
            return line, bool(snippet)
    if snippet:
        for i, text in enumerate(lines, 1):
            if snippet in text:
                return i, True
    if isinstance(line, int) and not isinstance(line, bool) and 1 <= line <= n and not snippet:
        return line, False
    return None, False


def normalize_debug(data, code: str, findings: list[dict]) -> dict:
    require_keys(data, ["summary", "issues"], "debug report")
    lines = code.splitlines()
    issues: list[dict] = []
    for raw in data["issues"] if isinstance(data["issues"], list) else []:
        if not isinstance(raw, dict) or not str(raw.get("description", "")).strip():
            continue
        severity = str(raw.get("severity", "possible")).lower()
        line, verified = locate_line(lines, raw.get("line"), str(raw.get("code_snippet", "")))
        issues.append({
            "severity": severity if severity in SEVERITY_LABEL else "possible",
            "category": str(raw.get("category", "Issue")).strip() or "Issue",
            "line": line, "line_verified": verified, "source": "ai",
            "snippet": str(raw.get("code_snippet", "")).strip(),
            "description": str(raw["description"]).strip(), "why": str(raw.get("why", "")).strip(),
            "effect": str(raw.get("effect", "")).strip(), "fix": str(raw.get("fix", "")).strip(),
            "fix_explanation": str(raw.get("fix_explanation", "")).strip(),
        })
    for f in findings:  # parser-verified problems are always reported, even if the AI missed them
        if f["verified"] and not any(i["line"] == f["line"] for i in issues):
            issues.insert(0, {"severity": "confirmed", "category": "Syntax error", "line": f["line"], "line_verified": True,
                              "source": f["source"], "snippet": (lines[f["line"] - 1].strip() if f["line"] else ""),
                              "description": f["message"], "why": "Reported by Python's parser.", "effect": "The program cannot run until this is fixed.",
                              "fix": "", "fix_explanation": ""})
    corrected = strip_code_fences(str(data.get("corrected_code") or ""))
    return {"summary": str(data["summary"]).strip(), "issues": issues, "corrected_code": corrected,
            "notes": [str(n).strip() for n in data.get("notes", []) if str(n).strip()]}


def render_debug(report: dict, code: str, language: str) -> str:
    out = [verification_note(language), "", f"## Summary\n{report['summary']}", ""]
    if not report["issues"]:
        out.append("No issues were identified. That does not prove the code is correct, so test it with several inputs.")
    for i, it in enumerate(report["issues"], 1):
        where = f"line {it['line']}" if it["line"] else "location unclear"
        origin = {"python-parser": " · verified by Python parser", "static-heuristic": " · heuristic check"}.get(it["source"], "")
        out.append(f"### Issue {i}: {SEVERITY_LABEL[it['severity']]} · {it['category']} ({where}){origin}")
        if it["snippet"]:
            out.append(f"```{language.lower().split()[0]}\n{it['snippet']}\n```")
        for label, key in (("What", "description"), ("Why it happens", "why"), ("Effect on the program", "effect"),
                           ("Suggested correction", "fix"), ("Why the correction works", "fix_explanation")):
            if it[key]:
                out.append(f"**{label}:** {it[key]}")
        out.append("")
    if report["corrected_code"]:
        diff = "\n".join(difflib.unified_diff(code.splitlines(), report["corrected_code"].splitlines(),
                                              "your original", "suggested", lineterm=""))
        out += ["## Suggested corrected version", "_Your original code is unchanged; compare before you copy anything._",
                f"```{language.lower().split()[0]}\n{report['corrected_code']}\n```"]
        if diff:
            out += ["### What changed", f"```diff\n{diff}\n```"]
    if report["notes"]:
        out += ["## Notes"] + [f"- {n}" for n in report["notes"]]
    return "\n".join(out)


def debug_code(code: str, language: str, level: str, *, focus: str = "") -> ToolOutput:
    code = validate_code(code, language)
    findings = static_inspect(language, code)
    prompt = f"""Task: DEBUG this {language} code for a {level} student. Look for syntax errors, logic errors, potential runtime
errors, wrong variable use or types, bad loop conditions, wrong function logic, memory-management problems (where relevant)
and inefficient/redundant code.
{code_block(code, language)}
{findings_for_prompt(findings)}
<student_question>{focus or 'general debugging'}</student_question>
{JSON_ONLY}
Schema: {{"summary":str,"issues":[{{"severity":"confirmed|possible","category":str,"line":int|null,"code_snippet":str,
"description":str,"why":str,"effect":str,"fix":str,"fix_explanation":str}}],"corrected_code":str,"notes":[str]}}
Rules: use "confirmed" only when the problem is certain from reading the code, otherwise "possible"; "line" must be a line number
from the numbered code and "code_snippet" the exact text of that line; NEVER invent line numbers (use null if unsure); you did not compile
or run anything; "corrected_code" is the full corrected program (empty string if nothing needs changing); keep explanations teachable."""
    data = ai.generate_json(prompt, system=system_prompt(level))
    report = normalize_debug(data, code, findings)
    text, _, warnings = clean_answer(render_debug(report, code, language), "", with_refs=False)
    return ToolOutput("debug_code", f"Debug report ({language})", text, "Code Debugging",
                      {"mode": "debug", "issues": report["issues"], "corrected_code": report["corrected_code"], "original_code": code, "language": language},
                      warnings)
