---
name: price_offers
description: Price each frame + lens and apply the single best valid offer; reject expired, stacked or invented coupons.
when_to_use: After lens and availability; offers are read fresh from Postgres every time.
---

# price_offers

Input: priced items (frame price, brand, chosen lens) and any coupon codes the shopper typed.
Output: per product the offer applied, discount and total; and why each typed coupon was rejected or ignored.
Rules: offer not expired (valid_until >= today), its conditions met, at most one non-stackable offer.
A typed coupon never forces an offer: the best valid offer is chosen by code, and a typed expired or unknown code is reported.
