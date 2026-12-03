"""Trace My Code: a reasoned execution walkthrough with a variable-trace table (never a real run)."""
from __future__ import annotations

from tools.base import ToolOutput, code_block
from tools.code_analyzer import findings_for_prompt, static_inspect
from utils import gemini_client as ai
from utils.formatting import markdown_table
from utils.prompts import JSON_ONLY, system_prompt
from utils.validators import ValidationError, require_keys, validate_code

MAX_ROWS = 60


def normalize_trace(data) -> dict:
    """Validate the AI's trace JSON. Every table row must have exactly one cell per column."""
    require_keys(data, ["summary", "execution_sequence", "trace_table", "expected_output"], "trace")
    table = require_keys(data["trace_table"], ["columns", "rows"], "trace table")
    columns = [str(c).strip() for c in table["columns"] if str(c).strip()]
    if not 1 <= len(columns) <= 12:
        raise ValidationError("The trace table has an invalid number of columns.")
    rows = []
    for row in table["rows"][:MAX_ROWS]:
        if not isinstance(row, list) or len(row) != len(columns):
            raise ValidationError("A trace row does not match the table columns.")
        rows.append([str(c) for c in row])
    if not rows:
        raise ValidationError("The trace table is empty.")
    return {
        "summary": str(data["summary"]).strip(),
        "execution_sequence": [str(s).strip() for s in data["execution_sequence"] if str(s).strip()],
        "columns": columns, "rows": rows,
        "function_calls": [str(s).strip() for s in data.get("function_calls", []) if str(s).strip()],
        "expected_output": str(data["expected_output"]).strip("\n"),
        "caveats": [str(s).strip() for s in data.get("caveats", []) if str(s).strip()],
    }


def render_trace(t: dict, language: str) -> str:
    out = ["> **Reasoned walkthrough, not a real run.** The code was not executed; values below come from reading the code.",
           "", f"## Trace summary\n{t['summary']}", "", "## Execution sequence"]
    out += [f"{i}. {s}" for i, s in enumerate(t["execution_sequence"], 1)]
    out += ["", "## Variable trace", markdown_table(t["columns"], t["rows"])]
    if t["function_calls"]:
        out += ["", "## Function calls and return values"] + [f"- {s}" for s in t["function_calls"]]
    out += ["", "## Expected output (reasoned, not executed)", "```text", t["expected_output"] or "(no output)", "```"]
    if t["caveats"]:
        out += ["", "## Caveats"] + [f"- {s}" for s in t["caveats"]]
    out += ["", "**Your turn:** pick one row of the table and predict the next row before re-reading the explanation."]
    return "\n".join(out)


def trace_code(code: str, language: str, level: str, *, focus: str = "") -> ToolOutput:
    code = validate_code(code, language)
    findings = static_inspect(language, code)
    prompt = f"""Task: produce a TRACE of how this {language} program executes, for a {level} student.
{code_block(code, language)}
{findings_for_prompt(findings)}
<student_question>{focus or 'trace the whole program (or the most important part if it is long)'}</student_question>
{JSON_ONLY}
Schema: {{"summary":str,"execution_sequence":[str],"trace_table":{{"columns":[str],"rows":[[str]]}},"function_calls":[str],"expected_output":str,"caveats":[str]}}
Rules: the table MUST reflect the submitted code: one column per tracked variable plus an iteration/step column and, for
loops/conditions, a condition column; every row must have exactly as many cells as there are columns; do not invent variables
that are not in the code; if the program needs input or is nondeterministic, assume sample input and say so in caveats;
if the code has a bug that stops execution, trace up to that point and say so. Never claim the code was run."""
    last_error: Exception | None = None
    for attempt in range(2):
        data = ai.generate_json(prompt if attempt == 0 else prompt + "\nFix this problem from your previous reply: " + str(last_error),
                                system=system_prompt(level))
        try:
            trace = normalize_trace(data)
            break
        except ValidationError as exc:
            last_error = exc
    else:
        raise ValidationError("I couldn't build a consistent trace table for this code. Try tracing a shorter section.")
    warnings = [f"Line {f['line']}: {f['message']}" for f in findings]
    return ToolOutput("trace_code", f"Trace ({language})", render_trace(trace, language), "Code Explanation",
                      {"mode": "trace", "trace": trace, "language": language}, warnings)
