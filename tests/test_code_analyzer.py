import json

import pytest

from tools import code_analyzer as ca
from tools import code_debugger as dbg
from tools import code_improver as imp
from tools import code_tracer as tr
from utils import gemini_client as ai
from utils.validators import ValidationError

C_CODE = "#include <stdio.h>\nint main() {\n  int sum = 0;\n  for (int i = 1; i <= 3; i++) {\n    sum += i;\n  }\n  printf(\"%d\\n\", sum);\n  return 0;\n}\n"
FULL_EXPLANATION = "\n".join(f"## {i}. {t}\ntext" for i, t in enumerate(ca.EXPLAIN_SECTIONS, 1))


# ------------------------------------------------------------ static inspection
def test_python_syntax_check_reports_real_line():
    findings = ca.python_syntax_check("x = 1\nif x == 1\n    print(x)\n")
    assert findings and findings[0]["line"] == 2 and findings[0]["verified"] and findings[0]["source"] == "python-parser"
    assert ca.python_syntax_check("x = 1\nprint(x)\n") == []


def test_python_is_never_executed():
    marker = "import os\nos.environ['CPE_EXEC_TEST'] = 'ran'\n"
    ca.static_inspect("Python", marker)
    import os
    assert "CPE_EXEC_TEST" not in os.environ


def test_delimiter_check_ignores_strings_and_comments():
    ok = 'int main() { printf("}"); /* { */ // )\n return 0; }\n'
    assert ca.delimiter_check(ok, "C") == []
    assert ca.delimiter_check(C_CODE, "C") == []


def test_delimiter_check_finds_problems_with_lines():
    unclosed = ca.delimiter_check("int main() {\n  if (x) {\n  return 0;\n}\n", "C")
    assert len(unclosed) == 1 and unclosed[0]["line"] == 1 and not unclosed[0]["verified"]
    mismatch = ca.delimiter_check("int a[3);\n", "C")
    assert mismatch and mismatch[0]["line"] == 1
    assert ca.delimiter_check("assign y = 4'b0101;\n", "Verilog") == []


# ------------------------------------------------------------ explain
def test_explain_has_sections_note_and_references(monkeypatch):
    monkeypatch.setattr(ai, "generate_text", lambda *a, **k: FULL_EXPLANATION + "\nSee https://made-up.example/fake for more")
    out = ca.explain_code(C_CODE, "C", "Beginner", question="how does the for loop work?")
    for title in ca.EXPLAIN_SECTIONS:
        assert title in out.content
    assert "not* compiled or executed" in out.content or "*not* compiled" in out.content
    assert "made-up.example" not in out.content                     # unverified link removed
    assert any("unverified" in w for w in out.warnings)
    assert out.output_type == "Code Explanation"


def test_explain_retries_once_when_sections_missing(monkeypatch):
    calls = []

    def fake(prompt, **kw):
        calls.append(prompt)
        return "## 1. Program Overview\nonly this" if len(calls) == 1 else FULL_EXPLANATION

    monkeypatch.setattr(ai, "generate_text", fake)
    out = ca.explain_code(C_CODE, "C", "Beginner")
    assert len(calls) == 2 and "MUST contain" in calls[1] and not any("missing" in w for w in out.warnings)


def test_explain_warns_if_sections_still_missing(monkeypatch):
    monkeypatch.setattr(ai, "generate_text", lambda *a, **k: "## 1. Program Overview\nonly this")
    out = ca.explain_code(C_CODE, "C", "Beginner")
    assert any("sections may be missing" in w for w in out.warnings)


def test_numbered_code_is_sent_to_the_model(monkeypatch):
    seen = {}
    monkeypatch.setattr(ai, "generate_text", lambda prompt, **k: seen.setdefault("p", prompt) and FULL_EXPLANATION)
    ca.explain_code("a = 1\nb = 2", "Python", "Advanced")
    assert "1 | a = 1" in seen["p"] and "2 | b = 2" in seen["p"]


def test_empty_code_and_api_errors(monkeypatch):
    with pytest.raises(ValidationError):
        ca.explain_code("   ", "Python", "Beginner")

    def boom(*a, **k):
        raise ai.AIServiceError("The AI service is busy.")

    monkeypatch.setattr(ai, "generate_text", boom)
    with pytest.raises(ai.AIServiceError):
        ca.explain_code("print(1)", "Python", "Beginner")


def test_practice_problems_keep_solutions_out_of_the_text(monkeypatch):
    monkeypatch.setattr(ai, "generate_json", lambda *a, **k: {"problems": [
        {"title": "Sum evens", "statement": "Sum even numbers 1..10", "difficulty": "easy", "hints": ["use %", "loop", "accumulate"],
         "solution": "SECRET_SOLUTION", "solution_explanation": "why"}, {"statement": ""}]})
    out = ca.practice_problems("x=1", "Python", "Beginner", count=3)
    assert "Hint 1" in out.content and "SECRET_SOLUTION" not in out.content
    assert out.data["problems"][0]["solution"] == "SECRET_SOLUTION" and len(out.data["problems"]) == 1


# ------------------------------------------------------------ debug
def test_locate_line_never_trusts_bad_numbers():
    lines = ["a = 1", "b = a +", "print(b)"]
    assert dbg.locate_line(lines, 2, "b = a +") == (2, True)
    assert dbg.locate_line(lines, 99, "print(b)") == (3, True)          # wrong line number corrected from the snippet
    assert dbg.locate_line(lines, 1, "b = a +") == (2, True)
    assert dbg.locate_line(lines, 99, "nonexistent") == (None, False)    # never invent
    assert dbg.locate_line(lines, 2, "") == (2, False)
    assert dbg.locate_line(lines, True, "") == (None, False)


def test_debug_report_corrected_code_is_separate_and_original_untouched(monkeypatch):
    code = "total = 0\nfor i in range(1, 5)\n    total += i\nprint(totl)\n"
    monkeypatch.setattr(ai, "generate_json", lambda *a, **k: {
        "summary": "Two problems.", "corrected_code": "```python\ntotal = 0\nfor i in range(1, 5):\n    total += i\nprint(total)\n```",
        "issues": [{"severity": "confirmed", "category": "Name error", "line": 40, "code_snippet": "print(totl)", "description": "typo",
                    "why": "totl is undefined", "effect": "NameError", "fix": "print(total)", "fix_explanation": "use the right name"},
                   {"severity": "possible", "category": "Style", "line": None, "code_snippet": "", "description": "no docstring"}]})
    out = dbg.debug_code(code, "Python", "Beginner")
    lines = [i["line"] for i in out.data["issues"]]
    assert 4 in lines                                            # model said 40; corrected via snippet
    parser_issue = out.data["issues"][0]
    assert parser_issue["source"] == "python-parser" and parser_issue["line"] == 2 and parser_issue["severity"] == "confirmed"
    assert out.data["original_code"] == code.strip("\n")        # exactly what the student submitted
    assert out.data["corrected_code"].startswith("total = 0") and "```" not in out.data["corrected_code"]
    assert "Confirmed" in out.content and "Possible issue" in out.content and "```diff" in out.content


def test_debug_with_no_issues_says_so(monkeypatch):
    monkeypatch.setattr(ai, "generate_json", lambda *a, **k: {"summary": "Looks fine", "issues": [], "corrected_code": ""})
    out = dbg.debug_code("x = 1", "Python", "Beginner")
    assert "does not prove" in out.content and out.data["corrected_code"] == ""


def test_debug_rejects_malformed_report(monkeypatch):
    monkeypatch.setattr(ai, "generate_json", lambda *a, **k: {"nope": 1})
    with pytest.raises(ValidationError):
        dbg.debug_code("x = 1", "Python", "Beginner")


# ------------------------------------------------------------ trace
GOOD_TRACE = {"summary": "Sums 1..3", "execution_sequence": ["sum = 0", "loop i=1..3"],
              "trace_table": {"columns": ["Iteration", "i", "sum", "Condition"], "rows": [["1", "1", "1", "1<=3 True"], ["2", "2", "3", "2<=3 True"], ["3", "3", "6", "3<=3 True"]]},
              "function_calls": [], "expected_output": "6", "caveats": []}


def test_trace_table_rows_match_columns():
    t = tr.normalize_trace(GOOD_TRACE)
    assert all(len(r) == len(t["columns"]) for r in t["rows"])
    md = tr.render_trace(t, "C")
    assert "| Iteration | i | sum | Condition |" in md and "not a real run" in md.lower() and "reasoned, not executed" in md


def test_trace_rejects_inconsistent_rows():
    bad = json.loads(json.dumps(GOOD_TRACE))
    bad["trace_table"]["rows"][1] = ["2", "2"]
    with pytest.raises(ValidationError):
        tr.normalize_trace(bad)


def test_trace_retries_after_bad_table(monkeypatch):
    bad = json.loads(json.dumps(GOOD_TRACE))
    bad["trace_table"]["rows"][0] = ["only one"]
    replies = iter([bad, GOOD_TRACE])
    monkeypatch.setattr(ai, "generate_json", lambda *a, **k: next(replies))
    out = tr.trace_code(C_CODE, "C", "Beginner")
    assert out.data["trace"]["rows"][2][2] == "6"
    monkeypatch.setattr(ai, "generate_json", lambda *a, **k: bad)
    with pytest.raises(ValidationError):
        tr.trace_code(C_CODE, "C", "Beginner")


# ------------------------------------------------------------ improve
def test_improve_shows_improved_code_separately(monkeypatch):
    monkeypatch.setattr(ai, "generate_json", lambda *a, **k: {
        "overview": "Use sum()", "improvements": [{"title": "Use built-in", "category": "readability", "why": "shorter", "before": "t=0", "after": "sum(x)"}],
        "improved_code": "print(sum(range(4)))", "complexity_notes": "O(n)", "alternatives": ["formula n(n+1)/2"]})
    out = imp.improve_code("t=0\nfor i in range(4): t+=i\nprint(t)", "Python", "Intermediate")
    assert out.data["corrected_code"] == "print(sum(range(4)))" and "your original code was not changed" in out.content
    assert out.data["original_code"].startswith("t=0")
