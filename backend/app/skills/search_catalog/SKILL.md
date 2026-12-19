---
name: search_catalog
description: Find catalog products matching the hard attribute filters (type, shape, colour, frame type, brand, gender, size).
when_to_use: After constraints and sizes are known; returns candidates for lens, stock, ETA and price checks.
---

# search_catalog

Input: `Constraints` and allowed `sizes`. Output: candidate products, cheapest first, and the total match count.
Today this is SQL only (exact filters, colour as a substring of the frame colour).
Qdrant hybrid search for style words ("nerdy", "pastel") plugs in here later; the SQL filters stay as the hard gate.
Failure mode: zero candidates is a valid answer; build_cart explains which filter to relax.
