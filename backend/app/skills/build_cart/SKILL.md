---
name: build_cart
description: Combine candidates, lenses, stock/ETA and prices into the best cart plus alternatives, with a reason per rule.
when_to_use: Last step before verification. When nothing fits, says which rule failed and the nearest relaxations.
---

# build_cart

Input: constraints, allowed sizes, candidates, lens per frame type, availability, prices, preferred brands.
Output: `status` (cart | no_valid_cart), ranked `lines` (first = chosen, then alternatives), and a `diagnosis`.

A line is kept only if every rule passes: size, prescription (lens found), stock, ETA, budget, offer.
Ranking: relevance to the shopper's style words (Qdrant hybrid search) first, then liked brands, shapes and
colours (purchase history + graph memory), then lowest total, then fastest delivery.
When nothing fits, the diagnosis counts which rule removed candidates and suggests the nearest relaxation:
budget +Rs X, a later delivery date, or dropping one attribute (with how many products that would bring back).
