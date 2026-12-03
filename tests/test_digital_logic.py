import itertools

import pytest

from tools import digital_logic as dl
from utils.validators import ValidationError


def rows(expr):
    names, table = dl.truth_table(expr)
    return names, {bits: out for bits, out in table}


def test_xor_truth_table_and_sop():
    names, table = rows("A'B + AB'")
    assert names == ["A", "B"] and table == {(0, 0): 0, (0, 1): 1, (1, 0): 1, (1, 1): 0}
    assert dl.analyze_expression("A'B + AB'")["sop"] == "A'B + AB'"
    assert dl.analyze_expression("A ^ B")["minterms"] == [1, 2]


def test_precedence_and_operators():
    assert rows("A + B C")[1][(1, 0, 0)] == 1 and rows("A + B C")[1][(0, 1, 0)] == 0     # AND binds tighter than OR
    assert rows("A NAND B")[1] == {(0, 0): 1, (0, 1): 1, (1, 0): 1, (1, 1): 0}
    assert rows("NOT (A OR B)")[1] == rows("A NOR B")[1]
    assert rows("!A")[1] == {(0,): 1, (1,): 0}
    assert rows("(A + B)'")[1] == rows("A'B'")[1]                                         # De Morgan
    assert rows("A xnor B")[1] == {(0, 0): 1, (0, 1): 0, (1, 0): 0, (1, 1): 1}


@pytest.mark.parametrize("expr,expected", [("A + A'B", "A + B"), ("AB + AB'", "A"), ("A + A'", "1"), ("A A'", "0"), ("A'B'C' + A'B'C + AB'C' + AB'C", "B'")])
def test_minimal_sop(expr, expected):
    assert dl.analyze_expression(expr)["sop"] == expected


@pytest.mark.parametrize("expr", ["A'B + AB' + C", "AB + A'C + BC", "(A + B)(C + D)", "A ^ B ^ C", "A'B'C'D + ABCD + A'BC'D'", "AB + CD + EF", "A NOR (B NAND C)"])
def test_simplified_form_is_equivalent_to_the_original(expr):
    result = dl.analyze_expression(expr)
    names = result["variables"]
    simplified = dl.parse_expression(result["sop"])
    original = dl.parse_expression(expr)
    for bits in itertools.product((0, 1), repeat=len(names)):
        env = dict(zip(names, bits))
        assert dl._evaluate(simplified, env) == dl._evaluate(original, env), (expr, result["sop"], bits)


def test_kmap_layout_uses_gray_code():
    km = dl.kmap_markdown(["A", "B", "C"], [0, 1, 6])
    lines = km.splitlines()
    assert lines[0] == "| A \\ BC | 00 | 01 | 11 | 10 |"
    assert lines[2] == "| 0 | 1 | 1 | 0 | 0 |" and lines[3] == "| 1 | 0 | 0 | 0 | 1 |"
    assert dl.kmap_markdown(["A"], [0]) == "" and dl.kmap_markdown(list("ABCDE"), [0]) == ""


@pytest.mark.parametrize("bad", ["", "A +", "A ) B", "(A + B", "A & & B", "A > B", "+"])
def test_bad_expressions_give_friendly_errors(bad):
    with pytest.raises(ValidationError):
        dl.analyze_expression(bad)


def test_variable_limit_and_no_eval():
    with pytest.raises(ValidationError):
        dl.analyze_expression("ABCDEFG")
    with pytest.raises(ValidationError):
        dl.analyze_expression("__import__('os').system('ls')")


def test_number_conversion():
    r = dl.convert_number("1011", 2, 10)
    assert r["result"] == "11" and r["decimal"] == 11 and "1×2^3" in r["steps"][0]
    assert dl.convert_number("FF", 16, 2)["result"] == "11111111"
    assert dl.convert_number("0xFF", 16, 10)["result"] == "255"
    assert dl.convert_number("255", 10, 16)["result"] == "FF" and "Remainder" in dl.convert_number("255", 10, 16)["steps"][0]
    assert dl.convert_number("-10", 10, 2)["result"] == "-1010"
    assert dl.convert_number("0", 10, 2)["result"] == "0"
    assert dl.convert_number("17", 8, 16)["result"] == "F"
    for value, src in (("12", 2), ("", 10), ("G", 16), ("1.5", 10)):
        with pytest.raises(ValidationError):
            dl.convert_number(value, src, 10)
    with pytest.raises(ValidationError):
        dl.convert_number("10", 3, 10)


def test_round_trip_property():
    for n in (0, 1, 7, 8, 255, 1023, 4096):
        for base in (2, 8, 16):
            assert dl.convert_number(dl.convert_number(str(n), 10, base)["result"], base, 10)["result"] == str(n)
