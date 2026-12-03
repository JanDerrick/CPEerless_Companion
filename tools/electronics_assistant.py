"""Electronics and Hardware Assistant: explanations, troubleshooting, Arduino/ESP32 help, circuit-photo review."""
from __future__ import annotations

import re

from tools.base import ToolOutput, clean_answer, generate_with_sections, with_references
from utils import gemini_client as ai
from utils.formatting import split_follow_ups
from utils.prompts import system_prompt
from utils.validators import validate_message

MODES = ["Explain a concept", "Troubleshoot a problem", "Arduino / ESP32 help"]
IMAGE_SECTIONS = ["Visible observations", "Assumptions", "Possible problems", "Safe diagnostic steps"]
SAFETY_TRIGGERS = re.compile(r"mains|\b(110|120|220|230|240) ?v\b|wall (outlet|socket)|\bac\b|high voltage|lipo|li-?ion|battery|"
                             r"capacitor|solder|relay|motor|heater|transformer|power supply", re.IGNORECASE)
SAFETY_NOTE = ("\n\n> ⚠️ **Safety reminder:** disconnect power before inspecting or changing a circuit. Never work on mains-voltage "
               "wiring without proper training and supervision. Treat batteries (especially LiPo) and charged capacitors with respect: "
               "avoid short circuits, check polarity, and use fuses or current limits where appropriate.")

MODE_HINTS = {
    "Explain a concept": "Explain the component or principle, how it works, typical values, and where it is used in computer engineering projects.",
    "Troubleshoot a problem": "Give a step-by-step troubleshooting procedure from the safest, simplest checks to deeper ones. Ask for measurements you need.",
    "Arduino / ESP32 help": "Help with Arduino/ESP32 wiring and code. Note ESP32 pins are 3.3 V (not 5 V tolerant) and check pin capabilities. Explain code line by line when you show it.",
}


def answer_electronics(question: str, level: str, *, mode: str = "Explain a concept", image: tuple[bytes, str] | None = None,
                       history: list[dict] | None = None) -> ToolOutput:
    question = validate_message(question)
    image_part = ""
    sections: list[str] = []
    if image:
        sections = IMAGE_SECTIONS
        image_part = ("A photo of the student's circuit/hardware is attached. Use exactly these headings: "
                      "## Visible observations (only what you can actually see), ## Assumptions (what you cannot see or are guessing), "
                      "## Possible problems, ## Safe diagnostic steps. Never claim certainty about hidden connections, "
                      "component values or anything not visible; say 'cannot tell from the photo' instead.")
    prompt = f"""<student_question>{question}</student_question>
Mode: {mode}. {MODE_HINTS.get(mode, '')}
{image_part}
Include a short comprehension check or practice question at the end (without the answer).
Finish with exactly one last line: FOLLOW_UPS: <q1> | <q2> | <q3>"""
    system = system_prompt(level, "Domain: electronics, embedded hardware and sensors/actuators. Distinguish facts from assumptions.")
    images = [image] if image else None
    if sections:
        raw, missing = generate_with_sections(prompt, system=system, required=sections, images=images, history=history)
    else:
        raw, missing = ai.generate_text(prompt, system=system, images=images, history=history), []
    text, follow_ups = split_follow_ups(raw)
    text, refs, warnings = clean_answer(text, f"electronics {mode} {question}")
    if missing:
        warnings.append("Some photo-analysis sections may be missing; ask a follow-up if something looks incomplete.")
    if SAFETY_TRIGGERS.search(question) or SAFETY_TRIGGERS.search(text):
        text += SAFETY_NOTE
    return ToolOutput("analyze_electronics_question", "Electronics assistance", with_references(text, refs), "Electronics Assistance",
                      {"follow_ups": follow_ups, "mode": mode, "had_image": bool(image)}, warnings, refs)
