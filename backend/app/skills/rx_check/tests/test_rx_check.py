from app.models import Eye, Rx
from app.skills.rx_check.handler import run
from app.skills.rx_check.schema import Input


def rx(sph, cyl=0.0, axis=None, source="customer"):
    return Rx(source=source, right=Eye(sph=sph, cyl=cyl, axis=axis), left=Eye(sph=sph, cyl=cyl, axis=axis))


def test_no_lens_needed_passes():
    assert run(Input(needs_lens=False), None).ok


def test_conflict_holds_and_asks():
    out = run(Input(needs_lens=True, text_rx=rx(-2.5, source="text"), customer_rx=rx(-1.75)), None)
    assert not out.ok and out.conflict and out.question and out.rx is None


def test_cyl_without_axis_and_bad_step():
    out = run(Input(needs_lens=True, text_rx=rx(-2.3, cyl=-0.75, source="text")), None)
    assert not out.ok and any("AXIS" in i for i in out.issues) and any("0.25" in i for i in out.issues)


def test_missing_rx_asks():
    out = run(Input(needs_lens=True), None)
    assert not out.ok and "power" in out.question


def test_valid_rx():
    assert run(Input(needs_lens=True, customer_rx=rx(-5.0, cyl=-1.0, axis=90)), None).ok
