from app.skills.size_fit.handler import run
from app.skills.size_fit.schema import Input


def test_customer_face_with_pd_shift():
    out = run(Input(face_proportion="balanced", pd_band="Wide (>64)"), None)
    assert out.source == "customer" and out.sizes == ["Narrow", "Medium", "Wide", "Extra Wide"]


def test_text_face_and_measured_wins():
    assert run(Input(face_text="wide / short"), None).sizes == ["Wide", "Extra Wide"]  # words: conservative
    out = run(Input(face_proportion="long / narrow", pd_band="Medium (60–64)", face_text="wide / short"), None)
    assert out.source == "customer" and out.note and "Extra Wide" not in out.sizes


def test_unknown_face_means_no_rule():
    assert run(Input(), None).sizes == []
