"""Rule-based request planner. Cheap, deterministic and testable: simple questions get a one-step plan (no planning
overhead); requests that ask for several operations get an ordered multi-step plan that the orchestrator executes
through controlled function calling."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

I = re.IGNORECASE
OPS = [  # (operation, pattern) in canonical execution order
    ("explain", re.compile(r"\b(explain|what does|walk me through|describe|line[- ]by[- ]line|help me understand)\b", I)),
    ("trace", re.compile(r"\b(trace|dry[- ]run|variable table|iteration)s?\b", I)),
    ("debug", re.compile(r"\b(debug|errors?|bugs?|fix|not working|wrong|doesn'?t work|crash(es)?|syntax|mistakes?)\b", I)),
    ("improve", re.compile(r"\b(improve|optimi[sz]e|refactor|clean ?up|better way|more efficient|readab\w+|faster|speed up)\b", I)),
    ("practice", re.compile(r"\b(practice (problems?|exercises?|questions?)|exercises?|similar problems?)\b", I)),
    ("quiz", re.compile(r"\b(quiz|test me|multiple[- ]choice)\b", I)),
    ("reviewer", re.compile(r"\b(reviewer|study guide|cheat ?sheet|review notes)\b", I)),
    ("summary", re.compile(r"\b(summari[sz]e|summary)\b", I)),
    ("definitions", re.compile(r"\b(definitions?|key terms)\b", I)),
    ("formulas", re.compile(r"\b(formulas?|equations?)\b", I)),
]
SAVE_RE = re.compile(r"\b(save (this|it|that|these|them|the (result|analysis|explanation|quiz|reviewer))|add (it|this) to my (saved|library))\b", I)
DOC_HINT = re.compile(r"\b(pdf|document|module|lecture|handout|uploaded|my notes|the file|according to)\b", I)
ELECTRONICS = re.compile(r"\b(circuit|resistor|capacitor|transistor|diode|led|voltage|current|ohm|breadboard|arduino|esp32|sensor|"
                         r"relay|motor driver|pcb|multimeter|wiring|gpio|servo|oscilloscope|op[- ]?amp)\b", I)
LOGIC = re.compile(r"\b(boolean|truth table|karnaugh|k-?map|logic gates?|flip-?flops?|latch|multiplexer|decoder|binary|hexadecimal|"
                   r"octal|number system|counter|register)\b", I)
ARCH = re.compile(r"\b(pipeline|pipelining|cpu|datapath|cache|memory hierarchy|instruction set|isa|microarchitecture|hazard|risc|cisc)\b", I)


@dataclass
class PlanStep:
    tool: str
    args: dict
    purpose: str


@dataclass
class Plan:
    steps: list[PlanStep] = field(default_factory=list)
    save_requested: bool = False

    @property
    def work_steps(self) -> list[PlanStep]:
        return [s for s in self.steps if s.tool != "save_learning_output"]

    @property
    def is_complex(self) -> bool:
        return len(self.work_steps) >= 2

    def describe(self) -> str:
        return " → ".join(f"{i}. {s.purpose}" for i, s in enumerate(self.steps, 1)) or "answer directly"


def build_plan(message: str, *, has_code: bool = False, has_docs: bool = False, has_image: bool = False) -> Plan:
    text = message or ""
    found = [op for op, pattern in OPS if pattern.search(text)]
    steps: list[PlanStep] = []
    focus = " ".join(text.split())[:300]
    wants_docs = has_docs and bool(DOC_HINT.search(text))

    for op in found:
        if op == "explain" and has_code:
            steps.append(PlanStep("analyze_code", {"mode": "explain", "focus": focus}, "explain the code"))
        elif op == "trace" and has_code:
            steps.append(PlanStep("trace_code", {"focus": focus}, "trace its execution"))
        elif op == "debug" and has_code:
            steps.append(PlanStep("debug_code", {"focus": focus}, "look for errors"))
        elif op == "improve" and has_code:
            steps.append(PlanStep("improve_code", {"goal": focus}, "suggest improvements"))
        elif op == "practice":
            if has_code:
                steps.append(PlanStep("analyze_code", {"mode": "practice", "focus": focus}, "create practice problems"))
            else:
                steps.append(PlanStep("generate_quiz", {"topic": focus or "Computer Engineering"}, "create practice questions"))
        elif op == "quiz":
            steps.append(PlanStep("generate_quiz", {"topic": focus or "Computer Engineering", "source": "documents" if wants_docs else "topic"}, "create a quiz"))
        elif op == "reviewer":
            steps.append(PlanStep("generate_reviewer", {"topic": focus or "Computer Engineering", "source": "documents" if wants_docs else "topic"}, "create a reviewer"))
        elif op in ("summary", "definitions", "formulas") and has_docs:
            steps.append(PlanStep("analyze_pdf", {"task": op}, f"{op} of your PDFs"))

    if not steps:  # a single, simple request
        if has_code:
            steps.append(PlanStep("analyze_code", {"mode": "explain", "focus": focus}, "explain the code"))
        elif wants_docs or (has_docs and "?" in text and not (ELECTRONICS.search(text) or LOGIC.search(text))):
            steps.append(PlanStep("retrieve_document_context", {"question": focus}, "answer from your PDFs"))
        elif has_image or ELECTRONICS.search(text):
            steps.append(PlanStep("analyze_electronics_question", {"question": text.strip()[:4000]}, "electronics help"))
        elif LOGIC.search(text):
            steps.append(PlanStep("answer_cpe_question", {"question": text.strip()[:4000], "domain": "digital_logic"}, "digital logic tutoring"))
        elif ARCH.search(text):
            steps.append(PlanStep("answer_cpe_question", {"question": text.strip()[:4000], "domain": "architecture"}, "architecture tutoring"))
        else:
            steps.append(PlanStep("answer_cpe_question", {"question": text.strip()[:4000], "domain": "general"}, "answer the question"))

    save = bool(SAVE_RE.search(text))
    if save:
        steps.append(PlanStep("save_learning_output", {"which": "all"}, "save the results"))
    return Plan(steps=steps, save_requested=save)
