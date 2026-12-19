from datetime import date
from types import SimpleNamespace

from app import llm
from app.skills.explain_alternatives.handler import run
from app.skills.explain_alternatives.schema import Explanation, Input

DIAG = {"matches": 12, "eliminated": {"budget": 12}, "relaxations": ["raise the budget to Rs 2,150 (+Rs 150)"]}


def ctx():
    return SimpleNamespace(fallbacks=[], today=date(2026, 12, 19))


def answer(monkeypatch, text):
    monkeypatch.setattr(llm, "parse", lambda *a, **k: None if text is None else Explanation(message=text))


def test_model_message_using_only_given_numbers(monkeypatch):
    answer(monkeypatch, "Rs 2,000 mein kuch nahi mila; budget Rs 2,150 kar dein to options milenge.")
    out = run(Input(text="black frames under 2000", constraints={"max_total": 2000}, diagnosis=DIAG), ctx())
    assert out.source == "model" and "2,150" in out.message


def test_invented_number_falls_back_to_code(monkeypatch):
    answer(monkeypatch, "Add Rs 99 and get a 30% discount.")
    c = ctx()
    out = run(Input(text="black frames under 2000", constraints={"max_total": 2000}, diagnosis=DIAG), c)
    assert out.source == "code" and out.message.startswith("Nothing passes every rule; most options failed on budget.")
    assert "raise the budget to Rs 2,150" in out.message and c.fallbacks


def test_no_model_uses_code_message(monkeypatch):
    answer(monkeypatch, None)
    out = run(Input(text="x", diagnosis={"matches": 0, "relaxations": []}), ctx())
    assert (out.source, out.message, out.reason) == ("code", "No product matches those filters.",
                                                     "No product matches those filters.")
