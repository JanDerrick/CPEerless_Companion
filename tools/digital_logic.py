"""Digital Logic tutor. Calculations are done in plain Python (never eval) so tables and results are always consistent;
the AI then explains the verified results instead of computing them."""
from __future__ import annotations

import itertools

from tools.base import ToolOutput, clean_answer, with_references
from tools.cpe_tutor import answer_question
from utils import gemini_client as ai
from utils.formatting import markdown_table
from utils.prompts import system_prompt
from utils.validators import ValidationError

KEYWORDS = {"AND", "OR", "XOR", "NAND", "NOR", "XNOR"}
MAX_VARS = 6
DIGITS = "0123456789ABCDEF"


# ------------------------------------------------------------------ expression parser (no eval)
def _tokenize(expr: str) -> list[tuple]:
    s = expr.replace("·", "*").replace("⊕", "^").replace("¬", "!").replace("∧", "&").replace("∨", "|")
    tokens, i = [], 0
    while i < len(s):
        c = s[i]
        if c.isspace():
            i += 1
        elif c.isalpha():
            j = i
            while j < len(s) and s[j].isalpha():
                j += 1
            word = s[i:j]
            if word.upper() in KEYWORDS:
                tokens.append(("op", word.upper()))
            elif word.upper() == "NOT":
                tokens.append(("op", "NOT"))
            else:  # adjacent letters are separate variables joined by an implicit AND (AB = A AND B)
                tokens += [("var", ch.upper()) for ch in word]
            i = j
        else:
            i += 1
            if c in "01":
                tokens.append(("const", int(c)))
            elif c in "()":
                tokens.append((c, c))
            elif c in "+|":
                tokens.append(("op", "OR"))
            elif c in "*&.":
                tokens.append(("op", "AND"))
            elif c == "^":
                tokens.append(("op", "XOR"))
            elif c in "!~":
                tokens.append(("op", "NOT"))
            elif c == "'":
                tokens.append(("post", "'"))
            else:
                raise ValidationError(f"Unsupported character '{c}' in the expression.")
    if not tokens:
        raise ValidationError("Please enter a Boolean expression such as A'B + AB'.")
    return tokens


class _Parser:
    def __init__(self, tokens):
        self.t, self.i = tokens, 0

    def peek(self):
        return self.t[self.i] if self.i < len(self.t) else (None, None)

    def take(self):
        tok = self.peek()
        self.i += 1
        return tok

    def parse(self):
        node = self.or_expr()
        if self.i != len(self.t):
            raise ValidationError("I couldn't read part of that expression. Check the parentheses and operators.")
        return node

    def or_expr(self):
        node = self.xor_expr()
        while self.peek() in (("op", "OR"), ("op", "NOR")):
            op = self.take()[1]
            node = (op, node, self.xor_expr())
        return node

    def xor_expr(self):
        node = self.and_expr()
        while self.peek() in (("op", "XOR"), ("op", "XNOR")):
            op = self.take()[1]
            node = (op, node, self.and_expr())
        return node

    def and_expr(self):
        node = self.not_expr()
        while True:
            tok = self.peek()
            if tok in (("op", "AND"), ("op", "NAND")):
                op = self.take()[1]
                node = (op, node, self.not_expr())
            elif tok[0] in ("var", "const", "(") or tok == ("op", "NOT"):  # implicit AND
                node = ("AND", node, self.not_expr())
            else:
                return node

    def not_expr(self):
        if self.peek() == ("op", "NOT"):
            self.take()
            return ("NOT", self.not_expr())
        node = self.primary()
        while self.peek()[0] == "post":
            self.take()
            node = ("NOT", node)
        return node

    def primary(self):
        kind, val = self.take()
        if kind == "var":
            return ("VAR", val)
        if kind == "const":
            return ("CONST", val)
        if kind == "(":
            node = self.or_expr()
            if self.take()[0] != ")":
                raise ValidationError("Missing a closing parenthesis.")
            return node
        raise ValidationError("The expression ends unexpectedly or has a misplaced operator.")


def parse_expression(expr: str):
    return _Parser(_tokenize(expr)).parse()


def _variables(node, found=None) -> list[str]:
    found = set() if found is None else found
    if node[0] == "VAR":
        found.add(node[1])
    elif node[0] != "CONST":
        for child in node[1:]:
            _variables(child, found)
    return sorted(found)


def _evaluate(node, env) -> int:
    op = node[0]
    if op == "VAR":
        return env[node[1]]
    if op == "CONST":
        return node[1]
    if op == "NOT":
        return 1 - _evaluate(node[1], env)
    a, b = _evaluate(node[1], env), _evaluate(node[2], env)
    return {"AND": a & b, "OR": a | b, "XOR": a ^ b, "NAND": 1 - (a & b), "NOR": 1 - (a | b), "XNOR": 1 - (a ^ b)}[op]


def truth_table(expr: str) -> tuple[list[str], list[tuple[tuple[int, ...], int]]]:
    """Return (variables, [(inputs, output)]) with the first variable as the most significant bit."""
    tree = parse_expression(expr)
    names = _variables(tree)
    if len(names) > MAX_VARS:
        raise ValidationError(f"Please use at most {MAX_VARS} variables.")
    rows = [(bits, _evaluate(tree, dict(zip(names, bits)))) for bits in itertools.product((0, 1), repeat=len(names))]
    return names, rows


# ------------------------------------------------------------------ Quine-McCluskey minimisation
def _combine(a: str, b: str) -> str | None:
    diff = [i for i, (x, y) in enumerate(zip(a, b)) if x != y]
    if len(diff) == 1 and "-" not in (a[diff[0]], b[diff[0]]):
        return a[: diff[0]] + "-" + a[diff[0] + 1:]
    return None


def _prime_implicants(minterms: list[int], n: int) -> set[str]:
    terms, primes = {format(m, f"0{n}b") for m in minterms}, set()
    while terms:
        used, nxt, listed = set(), set(), sorted(terms)
        for i in range(len(listed)):
            for j in range(i + 1, len(listed)):
                merged = _combine(listed[i], listed[j])
                if merged:
                    nxt.add(merged)
                    used |= {listed[i], listed[j]}
        primes |= terms - used
        terms = nxt
    return primes


def _covers(pattern: str, m: int, n: int) -> bool:
    return all(p in ("-", b) for p, b in zip(pattern, format(m, f"0{n}b")))


def minimize_sop(names: list[str], minterms: list[int]) -> str:
    """Minimal sum-of-products (exact: essential primes + smallest remaining cover)."""
    n = len(names)
    if not minterms:
        return "0"
    if len(minterms) == 2 ** n:
        return "1"
    primes = sorted(_prime_implicants(minterms, n))
    cover = {p: {m for m in minterms if _covers(p, m, n)} for p in primes}
    chosen = {ps[0] for m in minterms if len(ps := [p for p in primes if m in cover[p]]) == 1}
    remaining = set(minterms) - set().union(*(cover[p] for p in chosen)) if chosen else set(minterms)
    rest = [p for p in primes if p not in chosen and cover[p] & remaining]
    if remaining:
        best = None
        for size in range(1, len(rest) + 1):
            for combo in itertools.combinations(rest, size):
                if remaining <= set().union(*(cover[p] for p in combo)):
                    cost = sum(c != "-" for p in combo for c in p)
                    if best is None or cost < best[0]:
                        best = (cost, combo)
            if best:
                break
        chosen |= set(best[1])

    def term(p: str) -> str:
        lits = "".join(v + ("" if b == "1" else "'") for v, b in zip(names, p) if b != "-")
        return lits or "1"

    # leftmost variable first, so A + B rather than B + A
    order = sorted(chosen, key=lambda p: (next((i for i, c in enumerate(p) if c != "-"), n), p))
    return " + ".join(term(p) for p in order)


def kmap_markdown(names: list[str], minterms: list[int]) -> str:
    """Gray-code K-map for 2-4 variables ('' otherwise)."""
    n = len(names)
    if not 2 <= n <= 4:
        return ""
    rb, cb = n // 2, n - n // 2
    gray = lambda k: [i ^ (i >> 1) for i in range(1 << k)]  # noqa: E731
    head = [f"{''.join(names[:rb])} \\ {''.join(names[rb:])}"] + [format(c, f"0{cb}b") for c in gray(cb)]
    body = [[format(r, f"0{rb}b")] + [str(int(((r << cb) | c) in minterms)) for c in gray(cb)] for r in gray(rb)]
    return markdown_table(head, body)


def analyze_expression(expr: str) -> dict:
    """Everything the Boolean Lab shows, computed deterministically."""
    names, rows = truth_table(expr)
    minterms = [i for i, (_, out) in enumerate(rows) if out == 1]
    header = [*names, "F"]
    table = markdown_table(header, [[*bits, out] for bits, out in rows]) if names else markdown_table(["F"], [[rows[0][1]]])
    return {"expression": expr.strip(), "variables": names, "rows": rows, "minterms": minterms,
            "table_md": table, "sop": minimize_sop(names, minterms) if names else str(rows[0][1]),
            "kmap_md": kmap_markdown(names, minterms)}


def explain_expression(expr: str, level: str, question: str = "") -> ToolOutput:
    """AI explanation built on the verified results above."""
    r = analyze_expression(expr)
    verified = (f"Expression: {r['expression']}\nVariables (MSB first): {', '.join(r['variables'])}\n"
                f"Minterms (output = 1): {r['minterms']}\nMinimal SOP: F = {r['sop']}\nTruth table:\n{r['table_md']}")
    prompt = f"""<tool_data>VERIFIED RESULTS computed by the application. They are correct; do not contradict or recompute them:
{verified}</tool_data>
<student_question>{question or 'Explain how to get from the expression to the truth table and the simplified form, step by step.'}</student_question>
Explain step by step how a student could arrive at these results by hand (Boolean laws used, grouping on the K-map if relevant)."""
    text, refs, warnings = clean_answer(ai.generate_text(prompt, system=system_prompt(level, "Domain: digital logic.")), "boolean logic gate")
    body = (f"**Truth table (computed by the app)**\n\n{r['table_md']}\n\n**Minimal SOP:** `F = {r['sop']}`\n\n"
            + (f"**K-map**\n\n{r['kmap_md']}\n\n" if r["kmap_md"] else "") + text)
    return ToolOutput("answer_cpe_question", f"Boolean analysis: {expr.strip()[:40]}", with_references(body, refs),
                      "Concept Explanation", {"analysis": {k: v for k, v in r.items() if k != "rows"}}, warnings, refs)


# ------------------------------------------------------------------ number systems
def _to_base(n: int, base: int) -> str:
    if n == 0:
        return "0"
    out = []
    while n:
        n, rem = divmod(n, base)
        out.append(DIGITS[rem])
    return "".join(reversed(out))


def convert_number(value: str, from_base: int, to_base: int) -> dict:
    """Integer base conversion with worked steps. Bases 2, 8, 10 or 16."""
    if from_base not in (2, 8, 10, 16) or to_base not in (2, 8, 10, 16):
        raise ValidationError("Supported bases are 2, 8, 10 and 16.")
    raw = (value or "").strip().upper().replace(" ", "").replace("_", "")
    negative = raw.startswith("-")
    body = raw.lstrip("+-")
    for prefix, base in (("0X", 16), ("0B", 2), ("0O", 8)):
        if body.startswith(prefix) and base == from_base:
            body = body[2:]
    if not body or any(d not in DIGITS[:from_base] for d in body):
        raise ValidationError(f"'{value}' is not a valid base-{from_base} number.")
    decimal = int(body, from_base)
    result = ("-" if negative and decimal else "") + _to_base(decimal, to_base)
    steps: list[str] = []
    if from_base != 10:
        terms = " + ".join(f"{DIGITS.index(d)}×{from_base}^{len(body) - 1 - i}" for i, d in enumerate(body))
        steps.append(f"**Step 1: base {from_base} to decimal.** {body} = {terms} = **{decimal}**")
    if to_base != 10 and decimal:
        rows, q = [], decimal
        while q:
            rows.append([f"{q} ÷ {to_base}", q // to_base, DIGITS[q % to_base]])
            q //= to_base
        steps.append(f"**Step {len(steps) + 1}: decimal to base {to_base} (repeated division).** Read the remainders from bottom to top.\n\n"
                     + markdown_table(["Division", "Quotient", "Remainder"], rows))
    if {from_base, to_base} <= {2, 8, 16} and from_base != to_base:
        group = 4 if 16 in (from_base, to_base) else 3
        steps.append(f"**Shortcut:** binary converts to/from {'hexadecimal' if group == 4 else 'octal'} by grouping bits in sets of {group}.")
    if not steps:
        steps.append("The input and output bases are the same, so nothing needs converting.")
    return {"input": raw, "from_base": from_base, "to_base": to_base, "decimal": decimal, "result": result, "steps": steps}


def answer_logic_question(question: str, level: str, *, domain: str = "digital_logic", history=None) -> ToolOutput:
    return answer_question(question, level, history=history, domain=domain)
