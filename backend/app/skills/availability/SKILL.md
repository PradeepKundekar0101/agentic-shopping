---
name: availability
description: Best warehouse with stock for each product, and its delivery days to the city.
when_to_use: After search; read fresh from Postgres stock and delivery on every request (never cached).
---

# availability

Input: product ids and the delivery city (optional).
Output: per product, the warehouse to ship from, units on hand, and ETA days.
With a city: the fastest warehouse that has stock and delivers there. Without a city: the warehouse with most stock, no ETA.
Failure modes: a product missing from the output has no stock (or no route to the city).
