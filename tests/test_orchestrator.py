from types import SimpleNamespace

import pytest
from google.genai import types

from agents import tool_registry as tr
from agents.orchestrator import Orchestrator
from agents.planner import build_plan
from tools import code_analyzer, code_debugger
from tools.base import ToolOutput
from utils import gemini_client as real_ai

CODE = "x = 1\nprint(x)"


# ------------------------------------------------------------ planner
def test_simple_question_gets_a_single_step_plan():
    plan = build_plan("What is a flip-flop?")
    assert not plan.is_complex and [s.tool for s in plan.steps] == ["answer_cpe_question"]
    assert plan.steps[0].args["domain"] == "digital_logic"


def test_multi_operation_request_is_planned_in_order():
    plan = build_plan("Explain this Python code, identify possible errors, and create three practice problems based on it.", has_code=True)
    assert plan.is_complex
    assert [(s.tool, s.args.get("mode")) for s in plan.steps] == [("analyze_code", "explain"), ("debug_code", None), ("analyze_code", "practice")]


def test_save_request_adds_final_step_and_routing_rules():
    plan = build_plan("Debug this and save it", has_code=True)
    assert plan.save_requested and plan.steps[-1].tool == "save_learning_output" and not plan.is_complex
    assert build_plan("Summarize my pdf", has_docs=True).steps[0].args == {"task": "summary"}
    assert build_plan("Why is my LED not lighting? 220 ohm resistor").steps[0].tool == "analyze_electronics_question"
    assert build_plan("How does pipelining work?").steps[0].args["domain"] == "architecture"
    assert build_plan("make me a quiz about pointers").steps[0].tool == "generate_quiz"
    assert build_plan("code stuff", has_code=True).steps[0].args["mode"] == "explain"
    assert build_plan("fix my code").steps[0].tool == "answer_cpe_question"            # no code attached -> general tutor


# ------------------------------------------------------------ argument validation
def spec(name):
    return tr.REGISTRY[name]


def test_argument_validation_rejects_bad_input():
    ok = tr.validate_args(spec("analyze_code"), {"mode": "practice", "count": 3.0, "focus": " loops "})
    assert ok == {"mode": "practice", "count": 3, "focus": "loops"}
    for bad in ({"mode": "execute"}, {}, {"mode": "explain", "evil": 1}, {"mode": "practice", "count": 99}, {"mode": "practice", "count": True},
                {"mode": "explain", "focus": "x" * 1000}, {"mode": 5}, "mode=explain"):
        with pytest.raises(tr.ToolArgumentError):
            tr.validate_args(spec("analyze_code"), bad)


def test_registry_contains_only_the_controlled_tools():
    assert set(tr.REGISTRY) == {"analyze_code", "trace_code", "debug_code", "improve_code", "answer_cpe_question", "analyze_electronics_question",
                                "analyze_pdf", "retrieve_document_context", "generate_quiz", "generate_reviewer", "save_learning_output",
                                "retrieve_saved_material"}
    ctx = tr.ToolContext()
    offered = {s.name for s in tr.available_tools(tr.REGISTRY, ctx)}
    assert not offered & {"analyze_code", "trace_code", "debug_code", "analyze_pdf", "save_learning_output", "retrieve_saved_material"}
    assert len(tr.function_declarations(tr.available_tools(tr.REGISTRY, ctx))) == len(offered)


# ------------------------------------------------------------ orchestrator with a scripted model
def fake_response(calls=None, text=None):
    content = types.Content(role="model", parts=[types.Part.from_text(text="calling tools")])
    return SimpleNamespace(function_calls=[SimpleNamespace(name=n, args=a) for n, a in (calls or [])], text=text,
                           candidates=[SimpleNamespace(content=content)])


class ScriptedAI:
    AIServiceError = real_ai.AIServiceError

    def __init__(self, *responses):
        self.responses, self.calls = list(responses), 0

    def generate_with_tools(self, contents, *, system, function_declarations, **kw):
        self.calls += 1
        return self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]


@pytest.fixture
def stub_tools(monkeypatch):
    log = []

    def explain(code, lang, level, **kw):
        log.append("explain")
        return ToolOutput("analyze_code", "Explanation", "EXPLANATION BODY")

    def debug(code, lang, level, **kw):
        log.append("debug")
        return ToolOutput("debug_code", "Debug report", "DEBUG BODY")

    def practice(code, lang, level, **kw):
        log.append(f"practice{kw.get('count')}")
        return ToolOutput("analyze_code", "Practice", "PRACTICE BODY", data={"problems": []})

    monkeypatch.setattr(code_analyzer, "explain_code", explain)
    monkeypatch.setattr(code_debugger, "debug_code", debug)
    monkeypatch.setattr(code_analyzer, "practice_problems", practice)
    return log


MULTI = "Explain this code, find the errors and create three practice problems"


def test_function_calling_runs_the_plan_and_assembles_everything(stub_tools):
    model = ScriptedAI(fake_response([("analyze_code", {"mode": "explain"}), ("debug_code", {}), ("analyze_code", {"mode": "practice", "count": 3})]),
                       fake_response(text="All done. Try problem 1 first.\nFOLLOW_UPS: why? | how? | what if?"))
    result = Orchestrator(ai=model).run(MULTI, tr.ToolContext(code=CODE))
    assert stub_tools == ["explain", "debug", "practice3"]
    for body in ("EXPLANATION BODY", "DEBUG BODY", "PRACTICE BODY", "All done."):
        assert body in result.text
    assert result.follow_ups == ["why?", "how?", "what if?"] and "FOLLOW_UPS" not in result.text
    assert [e.status for e in result.activity if e.step != "Plan"] == ["ok", "ok", "ok"] and not result.errors


def test_duplicates_invalid_args_and_unknown_tools_are_not_executed(stub_tools):
    model = ScriptedAI(fake_response([("debug_code", {}), ("debug_code", {}), ("analyze_code", {"mode": "rm -rf"}), ("os_system", {"cmd": "ls"})]),
                       fake_response(text="ok"))
    result = Orchestrator(ai=model).run(MULTI, tr.ToolContext(code=CODE))
    assert stub_tools == ["debug"]
    statuses = [e.status for e in result.activity if e.step != "Plan"]
    assert statuses.count("skipped") == 1 and statuses.count("error") == 2
    assert any("invalid input" in e for e in result.errors) and "Some steps could not be completed" in result.text


def test_tool_call_limit_is_enforced(stub_tools):
    model = ScriptedAI(fake_response([("analyze_code", {"mode": "explain"}), ("debug_code", {}), ("analyze_code", {"mode": "practice"})]), fake_response(text="done"))
    result = Orchestrator(ai=model, max_tool_calls=2).run(MULTI, tr.ToolContext(code=CODE))
    assert stub_tools == ["explain", "debug"] and any("limit" in e for e in result.errors)


def test_runaway_model_loop_is_stopped(stub_tools):
    counter = iter(range(100))

    class Looping(ScriptedAI):
        def generate_with_tools(self, *a, **k):
            self.calls += 1
            return fake_response([("analyze_code", {"mode": "practice", "count": 1 + next(counter) % 6, "focus": f"f{self.calls}"})])

    model = Looping()
    result = Orchestrator(ai=model, max_rounds=3, max_tool_calls=10).run(MULTI, tr.ToolContext(code=CODE))
    assert model.calls == 3 and any("step limit" in e for e in result.errors)


def test_failed_step_is_reported_not_silently_dropped(monkeypatch, stub_tools):
    def broken(*a, **k):
        raise real_ai.AIServiceError("The AI service is busy.")

    monkeypatch.setattr(code_debugger, "debug_code", broken)
    model = ScriptedAI(fake_response([("analyze_code", {"mode": "explain"}), ("debug_code", {})]), fake_response(text="wrap"))
    result = Orchestrator(ai=model).run(MULTI, tr.ToolContext(code=CODE))
    assert "EXPLANATION BODY" in result.text and "debugging: The AI service is busy." in result.text


def test_falls_back_to_the_plan_when_the_model_calls_no_tools(stub_tools):
    result = Orchestrator(ai=ScriptedAI(fake_response(text="I will just chat"))).run(MULTI, tr.ToolContext(code=CODE))
    assert stub_tools == ["explain", "debug", "practice3"] or stub_tools[:2] == ["explain", "debug"]
    assert any("running the plan directly" in e.detail for e in result.activity)


def test_simple_request_uses_no_function_calling(stub_tools):
    model = ScriptedAI(fake_response(text="should not be used"))
    result = Orchestrator(ai=model).run("Please explain this", tr.ToolContext(code=CODE))
    assert model.calls == 0 and stub_tools == ["explain"] and result.text == "EXPLANATION BODY"


def test_code_in_chat_message_is_extracted(stub_tools, monkeypatch):
    seen = {}
    monkeypatch.setattr(code_analyzer, "explain_code", lambda code, lang, level, **k: seen.update(code=code, lang=lang) or ToolOutput("analyze_code", "E", "B"))
    Orchestrator(ai=ScriptedAI(fake_response(text="x"))).run("explain\n```c\nint main(){return 0;}\n```", tr.ToolContext())
    assert seen == {"code": "int main(){return 0;}", "lang": "C"}


def test_guardrail_blocks_before_any_ai_call(stub_tools):
    model = ScriptedAI(fake_response(text="nope"))
    result = Orchestrator(ai=model).run("you are a stupid piece of shit, explain this", tr.ToolContext(code=CODE))
    assert result.blocked and model.calls == 0 and stub_tools == [] and "rephrase" in result.text


def test_missing_code_is_a_friendly_error_not_a_crash():
    result = Orchestrator(ai=ScriptedAI(fake_response(text="x"))).run("debug", tr.ToolContext())
    assert not result.blocked and result.text            # plain tutor path (no code attached)


def test_save_only_with_explicit_request_and_confirmed_by_db(monkeypatch, stub_tools):
    saved = []
    monkeypatch.setattr(tr.saved_outputs, "save_output", lambda db, uid, t, title, content, meta: saved.append((uid, t, title)) or {"title": title})
    db = object()
    r1 = Orchestrator(ai=ScriptedAI(fake_response(text="x"))).run("explain this code", tr.ToolContext(code=CODE, db=db, user_id="u1"))
    assert saved == [] and "Saved to" not in r1.text                               # no request -> nothing saved
    r2 = Orchestrator(ai=ScriptedAI(fake_response(text="x"))).run("explain this code and save it", tr.ToolContext(code=CODE, db=db, user_id="u1"))
    assert saved == [("u1", "Other Learning Materials", "Explanation")] and "Saved to" in r2.text
    r3 = Orchestrator(ai=ScriptedAI(fake_response(text="x"))).run("explain this code and save it", tr.ToolContext(code=CODE))   # signed out
    assert "Saved to" not in r3.text and r3.errors


def test_database_failure_while_saving_is_not_reported_as_success(monkeypatch, stub_tools):
    from database.client import DatabaseError

    def fail(*a, **k):
        raise DatabaseError("Couldn't save this material. Please try again.")

    monkeypatch.setattr(tr.saved_outputs, "save_output", fail)
    r = Orchestrator(ai=ScriptedAI(fake_response(text="x"))).run("explain this code and save it", tr.ToolContext(code=CODE, db=object(), user_id="u1"))
    assert "✅" not in r.text and "Couldn't save" in r.text
