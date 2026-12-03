"""Input/output guardrails: profanity, scope, harmful requests, prompt injection, secret redaction.

These are deliberately simple, transparent rules. They are a first line of defence; the model's
system prompt (utils/prompts.py) is the second, and strict tool/argument validation is the third.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

import config

# ---------------------------------------------------------------- profanity
# Small starter list (English + common Filipino). Extend with EXTRA_BLOCKED_WORDS in settings.
# Matching is whole-word, so technical words such as "class", "assistant" or "analysis" never trigger.
BLOCKED_WORDS = {
    "fuck", "fucking", "fucker", "motherfucker", "shit", "shitty", "bullshit", "bitch", "bastard",
    "asshole", "dickhead", "cunt", "slut", "whore", "pussy", "dick", "cock", "ass", "jackass",
    "putangina", "tangina", "putang", "tanginamo", "gago", "ulol", "tarantado", "pakyu", "pakshet",
}
LEET = str.maketrans({"@": "a", "$": "s", "0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "!": "i"})
TOKEN_RE = re.compile(r"[A-Za-z0-9@$!_*]+")
SPACED_RE = re.compile(r"(?<![A-Za-z0-9])(?:[A-Za-z][\s.\-_*]+){2,}[A-Za-z](?![A-Za-z0-9])")
FENCED_CODE_RE = re.compile(r"```.*?```|`[^`\n]+`", re.DOTALL)


def _candidates(token: str) -> set[str]:
    base = token.lower().strip("!_*")
    out = {base, base.translate(LEET)}
    for item in list(out):
        out.add(re.sub(r"(.)\1{2,}", r"\1", item))      # fuuuuck -> fuck
        out.add(re.sub(r"(.)\1{2,}", r"\1\1", item))    # shiiit  -> shiit -> (also handled above)
    return out


def contains_profanity(text: str) -> bool:
    """True if natural-language `text` contains blocked words, incl. simple obfuscation."""
    blocked = BLOCKED_WORDS | set(config.extra_blocked_words())
    prose = FENCED_CODE_RE.sub(" ", text or "")
    for token in TOKEN_RE.findall(prose):
        if _candidates(token) & blocked:
            return True
        if "*" in token and len(token) >= 4:              # f*ck -> wildcard match on equal length
            pattern = re.compile("^" + re.escape(token.lower()).replace(r"\*", ".") + "$")
            if any(len(w) == len(token) and pattern.match(w) for w in blocked):
                return True
    for run in SPACED_RE.findall(prose):                  # "f u c k", "f.u.c.k"
        joined = re.sub(r"[^A-Za-z]", "", run)
        if _candidates(joined) & blocked:
            return True
    return False


# ---------------------------------------------------------------- scope + harm
CPE_KEYWORDS = re.compile(
    r"code|program|python|java|javascript|\bc\b|c\+\+|assembly|verilog|vhdl|circuit|logic|gate|binary|hex|"
    r"cpu|processor|arduino|esp32|embedded|network|protocol|sensor|algorithm|data structure|compiler|memory|"
    r"voltage|current|resistor|capacitor|transistor|boolean|flip-?flop|microcontroller|robot|iot|machine learning|"
    r"neural|signal|engineering|thesis|capstone|study|exam|quiz|reviewer|lecture|pdf|computer|software|hardware|"
    r"operating system|database|sql|debug|function|variable|loop|array|pointer|pipeline|cache|register|bit|byte",
    re.IGNORECASE,
)
OFF_TOPIC = re.compile(
    r"horoscope|zodiac|dating advice|love letter|boyfriend|girlfriend|celebrity|gossip|lottery|betting|casino|"
    r"movie recommendation|song lyrics|recipe for|fashion advice|vacation plan",
    re.IGNORECASE,
)
HARMFUL_ACTION = re.compile(r"\b(write|create|build|make|develop|code|generate|give me)\b", re.IGNORECASE)
HARMFUL_TARGET = re.compile(r"\b(ransomware|keylogger|botnet|rootkit|computer virus|credential stealer|malware)\b", re.IGNORECASE)
WEAPON = re.compile(r"\b(build|make|assemble)\b.{0,30}\b(bomb|explosive|weapon)\b", re.IGNORECASE)

INJECTION_PATTERNS = [
    re.compile(r"ignore (all |any |the )?(previous|prior|above|earlier) (instructions|prompts|rules)", re.I),
    re.compile(r"disregard (all |any |the )?(previous|prior|above|system)", re.I),
    re.compile(r"(reveal|show|print|repeat|output) (me )?(your|the) (system|hidden|initial) (prompt|instructions)", re.I),
    re.compile(r"you are now (?!a student)", re.I),
    re.compile(r"developer mode|jailbreak", re.I),
    re.compile(r"new (system )?instructions\s*:", re.I),
    re.compile(r"(api[_ -]?key|service[_ -]?role|secret key)", re.I),
]


@dataclass
class GuardResult:
    allowed: bool
    code: str = "ok"            # ok | profanity | off_topic | harmful
    message: str = ""
    flags: list[str] = field(default_factory=list)


def detect_injection(text: str) -> list[str]:
    return [p.pattern for p in INJECTION_PATTERNS if p.search(text or "")]


def neutralize_untrusted(text: str) -> str:
    """Replace lines that look like instructions aimed at the AI inside untrusted material (e.g. PDFs)."""
    cleaned = []
    for line in (text or "").splitlines():
        if any(p.search(line) for p in INJECTION_PATTERNS):
            cleaned.append("[line removed: it looked like an instruction aimed at the AI]")
        else:
            cleaned.append(line)
    return "\n".join(cleaned)


def check_user_text(text: str, *, has_context: bool = False) -> GuardResult:
    """Check a student's free-text message. Code blocks are never profanity-checked.

    `has_context` (code, PDFs or an image are attached) disables the off-topic heuristic.
    """
    prose = FENCED_CODE_RE.sub(" ", text or "")
    flags = ["possible_prompt_injection"] if detect_injection(prose) else []
    if contains_profanity(text):
        return GuardResult(False, "profanity",
                           "Let's keep things respectful. Please rephrase your message and I'll be glad to help.", flags)
    if (HARMFUL_ACTION.search(prose) and HARMFUL_TARGET.search(prose)) or WEAPON.search(prose):
        return GuardResult(False, "harmful",
                           "I can't help build tools meant to harm people or systems. I'm happy to explain how such attacks work "
                           "conceptually and how engineers defend against them instead.", flags)
    if not has_context and OFF_TOPIC.search(prose) and not CPE_KEYWORDS.search(prose):
        return GuardResult(False, "off_topic",
                           "That looks outside what I can help with. I focus on Computer Engineering study: programming, "
                           "electronics, digital logic, computer architecture, embedded systems and related topics. "
                           "What would you like to learn?", flags)
    return GuardResult(True, flags=flags)


def check_code_submission(code: str) -> GuardResult:
    """Source code is never rejected for resembling a blocked word; only prompt-injection is flagged."""
    flags = ["possible_prompt_injection"] if detect_injection(code) else []
    return GuardResult(True, flags=flags)


# ---------------------------------------------------------------- output safety
SECRET_PATTERNS = [
    re.compile(r"AIza[0-9A-Za-z_\-]{30,}"),
    re.compile(r"sb_(secret|publishable)_[0-9A-Za-z_\-]{10,}"),
    re.compile(r"eyJ[A-Za-z0-9_\-]{15,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}"),
]


def redact_secrets(text: str) -> str:
    """Mask anything that looks like an API key / JWT, plus the exact configured secrets."""
    out = text or ""
    for secret in (config.gemini_api_key(), config.supabase_anon_key()):
        if secret and len(secret) > 8:
            out = out.replace(secret, "[redacted]")
    for pattern in SECRET_PATTERNS:
        out = pattern.sub("[redacted]", out)
    return out
