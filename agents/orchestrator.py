"""AI Orchestrator: understands a request, plans, runs validated tools, checks results and assembles the answer.

Simple request  -> one tool is run directly (no planning overhead).
Complex request -> Gemini function calling drives the registered tools inside hard limits:
                   max tool calls, max model rounds, no duplicate calls, validated arguments, visible failures.
The model can only call functions registered in agents.tool_registry; it never runs code or touches the database.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Callable

import config
from agents.planner import Plan, build_plan
from agents.tool_registry import (REGISTRY, ToolArgumentError, ToolContext, ToolPrecondition, ToolSpec, available_tools,
                                  function_declarations, validate_args)
from database.client import DatabaseError
from tools.base import ToolOutput
from utils import gemini_client as ai_module
from utils.formatting import FENCE_RE, extract_code_blocks, split_follow_ups
from utils.guardrails import check_user_text, redact_secrets
from utils.helpers import LANGUAGES, stable_hash, truncate
from utils.prompts import system_prompt
from utils.validators import ValidationError

log = logging.getLogger(__name__)
FENCE_LANG = {"py": "Python", "python": "Python", "c": "C", "cpp": "C++", "c++": "C++", "java": "Java", "js": "JavaScript",
              "javascript": "JavaScript", "arduino": "Arduino C/C++", "ino": "Arduino C/C++", "asm": "Assembly", "assembly": "Assembly",
              "verilog": "Verilog", "v": "Verilog", "vhdl": "VHDL"}

ORCH_EXTRA = """You are also the orchestrator. Use the provided functions to complete the student's request.
Suggested plan: {plan}
Rules: call each function at most once with the same arguments; the student's code and documents are supplied to the functions
automatically (do not paste them); function results are shown to the student automatically, so after the functions finish write
ONLY a short wrap-up (max 4 sentences: what was done and one suggested next step), then a last line: FOLLOW_UPS: <q1> | <q2> | <q3>. Do not repeat function output. If a function reports
an error, mention it briefly."""


@dataclass
class ActivityEvent:
    step: str
    detail: str
    status: str = "ok"          # ok | error | skipped


@dataclass
class OrchestratorResult:
    text: str
    outputs: list[ToolOutput] = field(default_factory=list)
    activity: list[ActivityEvent] = field(default_factory=list)
    plan: Plan | None = None
    follow_ups: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    blocked: bool = False


def _friendly(exc: Exception) -> str:
    if isinstance(exc, (ai_module.AIServiceError, DatabaseError)):
        return exc.user_message
    if isinstance(exc, ToolPrecondition | ValidationError):
        return str(exc)
    if isinstance(exc, ToolArgumentError):
        return "That step was given invalid input, so it was skipped."
    log.exception("Unexpected tool failure")
    return "Something unexpected went wrong in this step."


class Orchestrator:
    def __init__(self, registry: dict[str, ToolSpec] | None = None, ai=ai_module, max_tool_calls: int | None = None,
                 max_rounds: int | None = None):
        self.registry = registry or REGISTRY
        self.ai = ai
        self.max_tool_calls = max_tool_calls or config.MAX_TOOL_CALLS
        self.max_rounds = max_rounds or config.MAX_AGENT_ROUNDS

    # ------------------------------------------------------------ public API
    def run(self, message: str, ctx: ToolContext, progress: Callable[[str], None] | None = None) -> OrchestratorResult:
        emit = progress or (lambda _m: None)
        activity: list[ActivityEvent] = []
        has_docs = ctx.has("docs")
        guard = check_user_text(message, has_context=bool(ctx.code.strip() or ctx.image or has_docs))
        if not guard.allowed:
            activity.append(ActivityEvent("Safety check", f"request not processed ({guard.code})", "skipped"))
            return OrchestratorResult(guard.message, activity=activity, blocked=True)
        if guard.flags:
            activity.append(ActivityEvent("Safety check", "message contains instruction-like text; treated as data only"))

        blocks = extract_code_blocks(message)
        if blocks and not ctx.code.strip():
            lang, code = blocks[0]
            ctx.code = code
            ctx.language = FENCE_LANG.get(lang.lower(), ctx.language if ctx.language in LANGUAGES else "Python")
        plain = FENCE_RE.sub("[code block attached]", message).strip()

        plan = build_plan(plain, has_code=ctx.has("code"), has_docs=has_docs, has_image=ctx.image is not None)
        ctx.allow_save = plan.save_requested and ctx.db is not None and bool(ctx.user_id)   # the student asked for it in words
        activity.append(ActivityEvent("Plan", plan.describe() if plan.is_complex else f"single step: {plan.steps[0].purpose}"))
        emit("Planning your request…" if plan.is_complex else "Thinking…")

        state = {"calls": 0, "seen": set(), "errors": []}
        wrap_up = ""
        if plan.is_complex:
            wrap_up = self._agentic(plain, ctx, plan, activity, emit, state)
        else:
            self._run_steps(plan.steps, ctx, activity, emit, state)
        return self._assemble(ctx, plan, activity, state, wrap_up)

    # ------------------------------------------------------------ tool execution
    def _execute(self, name: str, args: dict, ctx: ToolContext, activity: list, emit, state: dict) -> dict:
        """Validate and run ONE tool call. Returns a small dict describing the outcome (for the model)."""
        spec = self.registry.get(name)
        if spec is None:
            activity.append(ActivityEvent(name, "unknown tool; ignored", "error"))
            return {"status": "error", "message": "unknown function"}
        key = (name, stable_hash(args))
        if key in state["seen"]:
            activity.append(ActivityEvent(spec.label, "duplicate request; skipped", "skipped"))
            return {"status": "skipped", "message": "already executed with the same arguments"}
        if state["calls"] >= self.max_tool_calls:
            activity.append(ActivityEvent(spec.label, "tool-call limit reached", "error"))
            state["errors"].append(f"{spec.label}: skipped because the step limit was reached")
            return {"status": "error", "message": "tool call limit reached"}
        state["seen"].add(key)
        state["calls"] += 1
        try:
            clean = validate_args(spec, args)
            missing = [r for r in spec.requires if not ctx.has(r)]
            if missing:
                raise ToolPrecondition({"code": "No code was provided. Paste your code in a ``` block or use the Code Analyzer.",
                                        "docs": "Please upload a PDF first.", "save": "Nothing was saved because you didn't ask me to save.",
                                        "db": "Please sign in to use that."}.get(missing[0], "That step is not available right now."))
            emit(f"Running {spec.label}…")
            output = spec.handler(ctx, clean)
            if not isinstance(output, ToolOutput) or not (output.content or "").strip():
                raise ValidationError("The step returned an empty result.")
        except Exception as exc:
            message = _friendly(exc)
            activity.append(ActivityEvent(spec.label, message, "error"))
            state["errors"].append(f"{spec.label}: {message}")
            return {"status": "error", "message": message}
        ctx.results.append(output)
        activity.append(ActivityEvent(spec.label, output.title))
        return {"status": "ok", "summary": truncate(output.content, 500),
                "note": "Full result is shown to the student automatically. Do not repeat it."}

    def _run_steps(self, steps, ctx, activity, emit, state) -> None:
        for step in steps:
            self._execute(step.tool, dict(step.args), ctx, activity, emit, state)

    # ------------------------------------------------------------ agentic loop (Gemini function calling)
    def _agentic(self, plain: str, ctx: ToolContext, plan: Plan, activity: list, emit, state: dict) -> str:
        from google.genai import types

        tools = available_tools(self.registry, ctx)
        context_line = (f"Context: code_attached={ctx.has('code')} (language {ctx.language}); documents_attached={ctx.has('docs')}; "
                        f"image_attached={ctx.image is not None}; student_level={ctx.level}.")
        contents = [types.Content(role="user", parts=[types.Part.from_text(
            text=f"<student_question>{plain}</student_question>\n{context_line}")])]
        system = system_prompt(ctx.level, ORCH_EXTRA.replace("{plan}", plan.describe()))
        wrap_up = ""
        for round_no in range(1, self.max_rounds + 1):
            emit(f"Coordinating tools (step {round_no})…")
            response = self.ai.generate_with_tools(contents, system=system, function_declarations=function_declarations(tools))
            calls = list(getattr(response, "function_calls", None) or [])
            if not calls:
                wrap_up = (getattr(response, "text", None) or "").strip()
                break
            contents.append(response.candidates[0].content)      # keep the model turn exactly as returned
            parts = []
            for call in calls:
                outcome = self._execute(call.name, dict(call.args or {}), ctx, activity, emit, state)
                parts.append(types.Part.from_function_response(name=call.name, response=outcome))
            contents.append(types.Content(role="user", parts=parts))
        else:
            activity.append(ActivityEvent("Agent", "stopped after the maximum number of steps", "error"))
            state["errors"].append("The assistant stopped early because it reached its step limit.")

        if not ctx.results and state["calls"] == 0:          # the model did not use tools: fall back to the plan
            activity.append(ActivityEvent("Agent", "no tools were called; running the plan directly"))
            self._run_steps(plan.work_steps, ctx, activity, emit, state)
        if plan.save_requested and not any(r.tool == "save_learning_output" for r in ctx.results):
            self._run_steps([s for s in plan.steps if s.tool == "save_learning_output"], ctx, activity, emit, state)
        return wrap_up

    # ------------------------------------------------------------ final answer
    def _assemble(self, ctx: ToolContext, plan: Plan, activity: list, state: dict, wrap_up: str) -> OrchestratorResult:
        work = [r for r in ctx.results if r.tool != "save_learning_output"]
        saved = [r for r in ctx.results if r.tool == "save_learning_output"]
        parts: list[str] = []
        if len(work) == 1:
            parts.append(work[0].content)
        else:
            parts += [f"## {r.title}\n\n{r.content}" for r in work]
        text = "\n\n---\n\n".join(parts)
        wrap_up, follow_ups = split_follow_ups(wrap_up) if wrap_up else ("", [])
        if wrap_up:
            text += f"\n\n---\n\n{wrap_up}" if text else wrap_up
        for r in saved:
            text += f"\n\n{r.content}"
        if state["errors"]:
            text += ("\n\n" if text else "") + "**Some steps could not be completed:**\n" + "\n".join(f"- {e}" for e in state["errors"])
        if not follow_ups:
            follow_ups = next((r.data["follow_ups"] for r in work if r.data.get("follow_ups")), [])
        if not text.strip():
            text = "I couldn't complete that request. Please try rephrasing it."
        warnings = [w for r in work for w in r.warnings]
        return OrchestratorResult(redact_secrets(text.strip()), outputs=ctx.results, activity=activity, plan=plan,
                                  follow_ups=follow_ups, warnings=warnings, errors=state["errors"])
