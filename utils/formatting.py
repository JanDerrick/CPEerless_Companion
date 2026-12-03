"""Text/markdown formatting helpers and the app's CSS theme."""
from __future__ import annotations

import re

FENCE_RE = re.compile(r"```([\w+#-]*)\n(.*?)```", re.DOTALL)
FOLLOW_UP_RE = re.compile(r"^\s*FOLLOW_UPS?:\s*(.+)$", re.IGNORECASE | re.MULTILINE)


def number_lines(code: str) -> str:
    """Prefix each line with its 1-based number so the AI can cite REAL line numbers."""
    lines = code.splitlines() or [""]
    width = len(str(len(lines)))
    return "\n".join(f"{i:>{width}} | {line}" for i, line in enumerate(lines, 1))


def strip_code_fences(text: str) -> str:
    """Remove a wrapping ```json ... ``` fence, if present."""
    text = (text or "").strip()
    match = re.match(r"^```[\w+#-]*\s*\n(.*?)\n?```\s*$", text, re.DOTALL)
    return match.group(1).strip() if match else text


def extract_code_blocks(text: str) -> list[tuple[str, str]]:
    """Return [(language, code)] for each fenced block in a chat message."""
    return [(m.group(1).strip(), m.group(2).rstrip("\n")) for m in FENCE_RE.finditer(text or "")]


def markdown_table(columns: list[str], rows: list[list]) -> str:
    def cell(v) -> str:
        return str(v).replace("|", "\\|").replace("\n", " ").strip()

    head = "| " + " | ".join(cell(c) for c in columns) + " |"
    sep = "|" + "|".join("---" for _ in columns) + "|"
    body = ["| " + " | ".join(cell(c) for c in row) + " |" for row in rows]
    return "\n".join([head, sep, *body])


def split_follow_ups(text: str) -> tuple[str, list[str]]:
    """Split a trailing 'FOLLOW_UPS: a | b | c' line off a model answer."""
    match = FOLLOW_UP_RE.search(text or "")
    if not match:
        return (text or "").strip(), []
    items = [s.strip(" -•\t") for s in match.group(1).split("|")]
    items = [s for s in items if 3 < len(s) <= 140][:3]
    cleaned = (text[: match.start()] + text[match.end():]).strip()
    return cleaned, items


APP_CSS = """
<style>
:root { --maroon:#800000; --gold:#D4A017; --gray:#2B2B2B; --light:#F6F4EF; }
h1, h2, h3 { color: var(--maroon); }
h1 { border-bottom: 3px solid var(--gold); padding-bottom: .25rem; }
.stButton > button[kind="primary"], .stFormSubmitButton > button[kind="primary"] {
    background: var(--maroon); border-color: var(--maroon); color: #fff; }
.stButton > button:hover { border-color: var(--gold); }
[data-testid="stSidebar"] { background: var(--light); border-right: 2px solid var(--gold); }
.cpe-card { background:#fff; border:1px solid #e4e0d6; border-left:5px solid var(--gold);
            border-radius:8px; padding:.8rem 1rem; margin-bottom:.6rem; }
.cpe-badge { display:inline-block; padding:.1rem .55rem; border-radius:999px; font-size:.78rem;
             background:var(--light); border:1px solid var(--gold); color:var(--gray); }
</style>
"""
