"""The controlled set of tools the orchestrator (and the model) may use.

* Every tool is a Python function registered here with a JSON-schema description of its arguments.
* Arguments are VALIDATED before execution (unknown keys, wrong types, bad enums, too-long strings are rejected).
* Tools never receive raw database access from the model: saving/searching goes through the database modules and
  only when the context says the student asked for it.
* Student code and documents are read from the ToolContext, not copied through the model.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Callable

from database import saved_outputs
from tools import (code_analyzer, code_debugger, code_improver, code_tracer, cpe_tutor, digital_logic,
                   electronics_assistant, pdf_analyzer, quiz_generator, reviewer_generator)
from tools.base import ToolOutput
from utils.document_retrieval import DocumentStore, build_context
from utils.helpers import truncate


class ToolArgumentError(ValueError):
    """The (model- or rule-supplied) arguments did not pass validation."""


class ToolPrecondition(ValueError):
    """The tool cannot run yet (e.g. no code supplied). The message is safe to show to students."""


@dataclass
class ToolContext:
    """Everything a tool may use. Built by the UI; the model never sees or edits it directly."""
    level: str = "Beginner"
    language: str = "Python"
    code: str = ""
    history: list[dict] = field(default_factory=list)
    documents: DocumentStore | None = None
    image: tuple[bytes, str] | None = None
    db: Any = None                 # user-scoped Supabase client (RLS enforced) or None
    user_id: str | None = None
    allow_save: bool = False       # True only when the student explicitly asked to save
    results: list[ToolOutput] = field(default_factory=list)

    def has(self, requirement: str) -> bool:
        return {"code": bool(self.code.strip()), "docs": bool(self.documents and not self.documents.is_empty),
                "db": self.db is not None and bool(self.user_id), "save": self.allow_save and self.db is not None and bool(self.user_id),
                }.get(requirement, True)


@dataclass
class ToolSpec:
    name: str
    description: str
    parameters: dict
    handler: Callable[[ToolContext, dict], ToolOutput]
    label: str
    requires: tuple[str, ...] = ()


def validate_args(spec: ToolSpec, args: Any) -> dict:
    """Validate and normalise tool arguments against the spec's JSON schema subset."""
    if not isinstance(args, dict):
        raise ToolArgumentError("arguments must be an object")
    props, required = spec.parameters.get("properties", {}), spec.parameters.get("required", [])
    unknown = set(args) - set(props)
    if unknown:
        raise ToolArgumentError(f"unknown argument(s): {', '.join(sorted(unknown))}")
    missing = [r for r in required if args.get(r) in (None, "")]
    if missing:
        raise ToolArgumentError(f"missing argument(s): {', '.join(missing)}")
    clean: dict = {}
    for key, value in args.items():
        schema, kind = props[key], props[key].get("type")
        if kind == "string":
            if not isinstance(value, str):
                raise ToolArgumentError(f"'{key}' must be text")
            value = value.strip()
            if len(value) > schema.get("maxLength", 500):
                raise ToolArgumentError(f"'{key}' is too long")
            if "enum" in schema and value not in schema["enum"]:
                raise ToolArgumentError(f"'{key}' must be one of {schema['enum']}")
        elif kind == "integer":
            if isinstance(value, bool) or not isinstance(value, (int, float)) or int(value) != value:
                raise ToolArgumentError(f"'{key}' must be a whole number")
            value = int(value)
            if not schema.get("minimum", value) <= value <= schema.get("maximum", value):
                raise ToolArgumentError(f"'{key}' is out of range")
        elif kind == "boolean":
            if not isinstance(value, bool):
                raise ToolArgumentError(f"'{key}' must be true or false")
        else:
            raise ToolArgumentError(f"unsupported schema type for '{key}'")
        clean[key] = value
    return clean


# ------------------------------------------------------------------ handlers
def _code(ctx: ToolContext) -> str:
    if not ctx.code.strip():
        raise ToolPrecondition("No code was provided. Paste your code in a ``` block (or use the Code Analyzer) and ask again.")
    return ctx.code


def _analyze_code(ctx, a):
    mode, focus = a["mode"], a.get("focus", "")
    if mode == "teach":
        return code_analyzer.teach_concept(focus, ctx.level, code=_code(ctx), language=ctx.language)
    if mode == "practice":
        return code_analyzer.practice_problems(_code(ctx), ctx.language, ctx.level, count=a.get("count", 3), concept=focus)
    return code_analyzer.explain_code(_code(ctx), ctx.language, ctx.level, question=focus, line_by_line=a.get("line_by_line", False))


def _need_docs(ctx) -> DocumentStore:
    if not ctx.has("docs"):
        raise ToolPrecondition("Please upload a PDF first in the PDF Learning Assistant.")
    return ctx.documents


def _quiz(ctx, a):
    source = ""
    if a.get("source") == "documents":
        source = build_context(_need_docs(ctx).sample(8000))
    return quiz_generator.generate_quiz(a["topic"], n=a.get("num_questions", 5), difficulty=a.get("difficulty", "Medium"),
                                        source_text=source, level=ctx.level)


def _reviewer(ctx, a):
    material, label = "", ""
    if a.get("source") == "documents":
        material, label = build_context(_need_docs(ctx).sample(10000)), "uploaded PDF excerpts"
    elif a.get("source") == "conversation":
        material = "\n".join(f"{m['role']}: {m['content']}" for m in ctx.history[-10:])
        label = "conversation"
    return reviewer_generator.generate_reviewer(a["topic"], ctx.level, material=material, material_label=label)


def _save(ctx, a):
    if not ctx.has("save"):
        raise ToolPrecondition("Nothing was saved: saving only happens when you ask for it while signed in.")
    items = [r for r in ctx.results if r.tool != "save_learning_output"]
    if not items:
        raise ToolPrecondition("There is nothing to save yet.")
    items = items[-1:] if a.get("which") == "last" else items
    titles = []
    for out in items:
        content = json.dumps(out.data["quiz"]) if "quiz" in out.data else out.content
        meta = {k: v for k, v in out.data.items() if k in ("mode", "language", "problems", "topic")}
        row = saved_outputs.save_output(ctx.db, ctx.user_id, out.output_type, a.get("title") or out.title, content, meta)
        titles.append(row["title"])
    return ToolOutput("save_learning_output", "Saved", "✅ Saved to **My Saved Materials**: " + "; ".join(titles))


def _retrieve_saved(ctx, a):
    if not ctx.has("db"):
        raise ToolPrecondition("Sign in to search your saved materials.")
    rows = saved_outputs.list_outputs(ctx.db, search=a["query"], limit=5)
    if not rows:
        return ToolOutput("retrieve_saved_material", "Saved materials", "I couldn't find any saved materials matching that.")
    lines = [f"- **{r['title']}** ({r['output_type']}): {truncate(' '.join(r['content'].split()), 160)}" for r in rows]
    return ToolOutput("retrieve_saved_material", "Your saved materials", "\n".join(lines))


def _s(max_len=300, **extra):
    return {"type": "string", "maxLength": max_len, **extra}


def build_registry() -> dict[str, ToolSpec]:
    specs = [
        ToolSpec("analyze_code", "Explain the student's submitted code, teach a concept from it, or create practice problems from it.",
                 {"type": "object", "properties": {"mode": _s(enum=["explain", "teach", "practice"]), "focus": _s(),
                                                   "line_by_line": {"type": "boolean"}, "count": {"type": "integer", "minimum": 1, "maximum": 6}},
                  "required": ["mode"]}, _analyze_code, "code analysis", ("code",)),
        ToolSpec("trace_code", "Trace how the submitted code executes with a variable table (a reasoned walkthrough, not a real run).",
                 {"type": "object", "properties": {"focus": _s()}},
                 lambda c, a: code_tracer.trace_code(_code(c), c.language, c.level, focus=a.get("focus", "")), "code trace", ("code",)),
        ToolSpec("debug_code", "Find syntax, logic and runtime problems in the submitted code and suggest corrections.",
                 {"type": "object", "properties": {"focus": _s()}},
                 lambda c, a: code_debugger.debug_code(_code(c), c.language, c.level, focus=a.get("focus", "")), "debugging", ("code",)),
        ToolSpec("improve_code", "Suggest readability, structure and efficiency improvements for the submitted code.",
                 {"type": "object", "properties": {"goal": _s()}},
                 lambda c, a: code_improver.improve_code(_code(c), c.language, c.level, goal=a.get("goal", "")), "code improvement", ("code",)),
        ToolSpec("answer_cpe_question", "Answer a Computer Engineering concept question (programming, architecture, networks, OS, AI...).",
                 {"type": "object", "properties": {"question": _s(4000), "domain": _s(enum=["general", "digital_logic", "architecture"])},
                  "required": ["question"]},
                 lambda c, a: cpe_tutor.answer_question(a["question"], c.level, history=c.history, domain=a.get("domain", "general")), "tutoring"),
        ToolSpec("analyze_electronics_question", "Explain electronics/hardware concepts, troubleshoot circuits, or help with Arduino/ESP32 (uses an attached photo if any).",
                 {"type": "object", "properties": {"question": _s(4000), "mode": _s(enum=electronics_assistant.MODES)}, "required": ["question"]},
                 lambda c, a: electronics_assistant.answer_electronics(a["question"], c.level, mode=a.get("mode", "Explain a concept"),
                                                                       image=c.image, history=c.history), "electronics help"),
        ToolSpec("analyze_pdf", "Summarise the uploaded PDFs or extract their definitions or formulas, with page citations.",
                 {"type": "object", "properties": {"task": _s(enum=["summary", "definitions", "formulas"])}, "required": ["task"]},
                 lambda c, a: pdf_analyzer.analyze_documents(_need_docs(c), a["task"], c.level), "PDF analysis", ("docs",)),
        ToolSpec("retrieve_document_context", "Answer a question using only the uploaded PDFs, with page citations.",
                 {"type": "object", "properties": {"question": _s(1000)}, "required": ["question"]},
                 lambda c, a: pdf_analyzer.answer_from_documents(_need_docs(c), a["question"], c.level), "document search", ("docs",)),
        ToolSpec("generate_quiz", "Create a quiz on a topic or from the uploaded PDFs.",
                 {"type": "object", "properties": {"topic": _s(), "num_questions": {"type": "integer", "minimum": 1, "maximum": 15},
                                                   "difficulty": _s(enum=quiz_generator.DIFFICULTIES), "source": _s(enum=["topic", "documents"])},
                  "required": ["topic"]}, _quiz, "quiz generation"),
        ToolSpec("generate_reviewer", "Create a structured study reviewer on a topic, from PDFs, or from the conversation.",
                 {"type": "object", "properties": {"topic": _s(), "source": _s(enum=["topic", "documents", "conversation"])}, "required": ["topic"]},
                 _reviewer, "reviewer generation"),
        ToolSpec("save_learning_output", "Save the results produced in this request to the student's library. Only call when the student asked to save.",
                 {"type": "object", "properties": {"title": _s(120), "which": _s(enum=["last", "all"])}}, _save, "saving", ("save",)),
        ToolSpec("retrieve_saved_material", "Search the student's saved learning materials by keyword (read only).",
                 {"type": "object", "properties": {"query": _s(100)}, "required": ["query"]}, _retrieve_saved, "library search", ("db",)),
    ]
    return {s.name: s for s in specs}


REGISTRY = build_registry()


def available_tools(registry: dict[str, ToolSpec], ctx: ToolContext) -> list[ToolSpec]:
    """Tools whose requirements (code, documents, db, save permission) are currently met."""
    return [s for s in registry.values() if all(ctx.has(r) for r in s.requires)]


def function_declarations(specs: list[ToolSpec]) -> list:
    """Gemini FunctionDeclaration objects for the given tool specs."""
    from google.genai import types

    return [types.FunctionDeclaration(name=s.name, description=s.description, parameters_json_schema=s.parameters) for s in specs]
