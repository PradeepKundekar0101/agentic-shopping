from datetime import date

from app.rules import best_offer, offer_problem

TODAY = date(2026, 12, 19)
LENSES = [{"lens_id": "LNS-BLUE", "price": 500.0, "features": "anti_glare|blue_cut"}]
OFFERS = [
    {"offer_id": "P10", "type": "percent_off_min_cart", "percent": 10.0, "min_cart": 2500.0, "brand": None, "flat": 0.0,
     "valid_until": date(2026, 12, 31), "stackable": False, "text": ""},
    {"offer_id": "VC", "type": "flat_off_brand", "percent": 0.0, "min_cart": 0.0, "brand": "Vincent Chase", "flat": 300.0,
     "valid_until": date(2026, 12, 31), "stackable": False, "text": ""},
    {"offer_id": "OLD", "type": "percent_off_min_cart", "percent": 50.0, "min_cart": 0.0, "brand": None, "flat": 0.0,
     "valid_until": date(2026, 11, 30), "stackable": False, "text": ""},
]


def test_expired_offer_never_applies():
    assert "expired" in offer_problem(OFFERS[2], TODAY, 1000, None, None)
    offer, discount = best_offer(OFFERS, TODAY, 1000, None, "Lenskart", LENSES)
    assert offer is None and discount == 0


def test_one_non_stackable_offer_the_biggest():
    offer, discount = best_offer(OFFERS, TODAY, 2600, None, "Vincent Chase Online", LENSES)
    assert offer["offer_id"] == "VC" and discount == 300  # 300 beats 10% of 2600, and they do not stack
    offer, discount = best_offer(OFFERS, TODAY, 3500, None, "Vincent Chase", LENSES)
    assert offer["offer_id"] == "P10" and discount == 350
