import pytest

from utils import validators as v
from utils.validators import ValidationError


def test_email_and_password():
    assert v.validate_email("  Student@Example.COM ") == "student@example.com"
    for bad in ("", "no-at", "a@b", "a b@c.com"):
        with pytest.raises(ValidationError):
            v.validate_email(bad)
    assert v.validate_password("longenough")
    with pytest.raises(ValidationError):
        v.validate_password("short")


def test_code_validation():
    assert v.validate_code("print(1)\r\n", "Python") == "print(1)"
    with pytest.raises(ValidationError):
        v.validate_code("   \n  ")
    with pytest.raises(ValidationError):
        v.validate_code("a\x00b")
    with pytest.raises(ValidationError):
        v.validate_code("x" * 50, max_chars=10)
    with pytest.raises(ValidationError):
        v.validate_code("x = 1", "Brainfuck")


def test_pdf_upload_validation(monkeypatch):
    v.validate_pdf_upload("a.pdf", b"%PDF-1.7 ...")
    for name, data in (("a.txt", b"%PDF-"), ("a.pdf", b""), ("a.pdf", b"hello")):
        with pytest.raises(ValidationError):
            v.validate_pdf_upload(name, data)
    monkeypatch.setattr(v.config, "MAX_PDF_MB", 0.0001)
    with pytest.raises(ValidationError):
        v.validate_pdf_upload("a.pdf", b"%PDF-" + b"0" * 500)


def test_image_mime_from_magic_bytes():
    assert v.validate_image_upload("x.png", b"\x89PNG\r\n\x1a\n....") == "image/png"
    assert v.validate_image_upload("x.jpg", b"\xff\xd8\xff\xe0....") == "image/jpeg"
    assert v.validate_image_upload("x.webp", b"RIFF\x00\x00\x00\x00WEBPVP8 ") == "image/webp"
    with pytest.raises(ValidationError):
        v.validate_image_upload("x.png", b"not an image")


def test_parse_json_response_variants():
    assert v.parse_json_response('{"a": 1}') == {"a": 1}
    assert v.parse_json_response('```json\n{"a": 1}\n```') == {"a": 1}
    assert v.parse_json_response('Sure! Here you go: {"a": [1, 2]} hope it helps') == {"a": [1, 2]}
    with pytest.raises(ValidationError):
        v.parse_json_response("no json here")


def test_missing_sections_is_case_insensitive():
    assert v.missing_sections("## program overview\n## Code Breakdown", ["Program Overview", "Code Breakdown", "Expected Output"]) == ["Expected Output"]


def good_mc(**kw):
    return {"type": "multiple_choice", "question": "Q?", "choices": ["a", "b", "c", "d"], "answer_index": 2, "explanation": "because", **kw}


def test_validate_quiz_normalises_and_drops_invalid():
    data = {"questions": [
        good_mc(),
        {"type": "true_false", "question": "Sky is blue", "answer": "true", "explanation": "yes"},
        {"type": "multiple_choice", "question": "bad index", "choices": ["a", "b"], "answer_index": 5, "explanation": "x"},
        {"type": "multiple_choice", "question": "dupes", "choices": ["a", "A"], "answer_index": 0, "explanation": "x"},
        {"type": "identification", "question": "Name it", "explanation": "x"},          # no answer -> invalid
        {"type": "identification", "question": "Name it", "answer": "ALU", "accepted": ["arithmetic logic unit"], "explanation": "x"},
    ]}
    qs = v.validate_quiz(data)
    assert [q["type"] for q in qs] == ["multiple_choice", "true_false", "identification"]
    assert qs[1]["choices"] == ["True", "False"] and qs[1]["answer_index"] == 0
    assert [q["id"] for q in qs] == ["q1", "q2", "q3"]
    assert len(v.validate_quiz(data, expected=2)) == 2


def test_validate_quiz_rejects_when_nothing_valid():
    with pytest.raises(ValidationError):
        v.validate_quiz({"questions": [{"question": "", "explanation": ""}]})
    with pytest.raises(ValidationError):
        v.validate_quiz({"questions": []})
