---
name: reserve_and_order
description: Reserve stock and place a COD order for one cart in a single database transaction (T2 write).
when_to_use: Only after the policy engine allowed this cart and the shopper confirmed. Never callable directly by the agent.
tier: T2
---

# reserve_and_order

Input: `cart_id`, `idempotency_key`. Output: `status` (placed | already_placed | out_of_stock | not_open), `order_id`.

One transaction: release expired holds, reserve each item with a conditional decrement
(`UPDATE stock SET qty = qty - n WHERE ... AND qty >= n`), then convert the holds into an order.
Two buyers, last unit: exactly one decrement succeeds; the other transaction rolls back and returns `out_of_stock`.
Same idempotency key twice (retry, double click): the unique index makes the second call return the first order.
Refuses to run unless the policy engine granted this exact (skill, cart) pair for this request.
