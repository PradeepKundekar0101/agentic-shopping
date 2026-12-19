from app.models import Constraints
from app.skills.availability.schema import Slot
from app.skills.build_cart.handler import run
from app.skills.build_cart.schema import Input
from app.skills.price_offers.schema import Priced


def product(pid, price, brand="Lenskart"):
    return {"product_id": pid, "product_name": pid, "brand_name": brand, "frame_shape": "Round",
            "frame_type": "Full Rim", "frame_color": "Black", "frame_size": "Medium", "frame_price": price}


def make(c, prods, slots, prefs=(), relevance=None):
    prices = {p["product_id"]: Priced(subtotal=p["frame_price"], total=p["frame_price"]) for p in prods}
    return Input(constraints=c, candidates=prods, total_matches=len(prods), availability=slots, prices=prices,
                 preferences={f"brand:{b}": 1.0 for b in prefs}, relevance=relevance or {})


def test_picks_cheapest_valid_and_alternatives():
    c = Constraints(max_total=1500, city="Pune", within_days=3)
    prods = [product("A", 1400), product("B", 900), product("C", 1600), product("D", 1000)]
    slots = {k: Slot(warehouse_id="WH-BOM", qty=3, eta_days=1) for k in "ABCD"}
    slots["D"] = Slot(warehouse_id="WH-CCU", qty=1, eta_days=5)  # too slow
    out = run(make(c, prods, slots), None)
    assert out.status == "cart" and [l.product_id for l in out.lines] == ["B", "A"]
    assert out.diagnosis["eliminated"] == {"budget": 1, "eta": 1}


def test_no_cart_suggests_nearest_relaxation():
    c = Constraints(max_total=800)
    out = run(make(c, [product("A", 950)], {"A": Slot(warehouse_id="WH-BOM", qty=1)}), None)
    assert out.status == "no_valid_cart" and "Rs 950 (+Rs 150)" in out.diagnosis["relaxations"][0]


def test_preferred_brand_ranks_first():
    c = Constraints()
    prods = [product("A", 900), product("B", 1200, brand="Vincent Chase")]
    slots = {k: Slot(warehouse_id="WH-BOM", qty=1) for k in "AB"}
    assert run(make(c, prods, slots, prefs=["Vincent Chase"]), None).lines[0].product_id == "B"


def test_style_relevance_beats_price():
    c = Constraints()
    prods = [product("A", 900), product("B", 1200)]
    slots = {k: Slot(warehouse_id="WH-BOM", qty=1) for k in "AB"}
    assert run(make(c, prods, slots, relevance={"B": 0, "A": 7}), None).lines[0].product_id == "B"
