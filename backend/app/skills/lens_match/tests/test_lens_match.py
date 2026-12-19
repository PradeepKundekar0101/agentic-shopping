from app.models import Eye, Rx
from app.rules import pick_lens

LENSES = [
    {"lens_id": "LNS-BASIC", "price": 0, "index": 1.5, "sph_min": -4, "sph_max": 4, "max_cyl": 2, "features": "anti_glare"},
    {"lens_id": "LNS-BLUE", "price": 500, "index": 1.56, "sph_min": -6, "sph_max": 4, "max_cyl": 2, "features": "anti_glare|blue_cut"},
    {"lens_id": "LNS-THIN-BLUE", "price": 1200, "index": 1.61, "sph_min": -8, "sph_max": 6, "max_cyl": 4, "features": "anti_glare|blue_cut|thin"},
    {"lens_id": "LNS-ZERO-BLUE", "price": 400, "index": 1.56, "sph_min": 0, "sph_max": 0, "max_cyl": 0, "features": "blue_cut|zero_power"},
]


def rx(r, l=None, cyl=0.0):
    return Rx(right=Eye(sph=r, cyl=cyl, axis=90 if cyl else None), left=Eye(sph=l if l is not None else r, cyl=cyl, axis=90 if cyl else None))


def test_cheapest_covering_lens_for_both_eyes():
    assert pick_lens(LENSES, rx(-2.0), "blue_cut", "Full Rim")["lens_id"] == "LNS-BLUE"
    assert pick_lens(LENSES, rx(-2.0, -7.0), "blue_cut", "Full Rim")["lens_id"] == "LNS-THIN-BLUE"


def test_zero_power_only_for_zero_rx():
    assert pick_lens(LENSES, rx(0.0), "blue_cut", "Full Rim")["lens_id"] == "LNS-ZERO-BLUE"
    assert pick_lens(LENSES, rx(0.0, cyl=-0.5), "blue_cut", "Full Rim")["lens_id"] == "LNS-BLUE"


def test_high_power_rimless_needs_161():
    assert pick_lens(LENSES, rx(-5.0), None, "Full Rim")["lens_id"] == "LNS-BLUE"
    assert pick_lens(LENSES, rx(-5.0), None, "Rimless")["lens_id"] == "LNS-THIN-BLUE"
