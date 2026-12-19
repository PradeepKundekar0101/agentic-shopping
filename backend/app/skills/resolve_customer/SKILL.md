---
name: resolve_customer
description: Load a customer's face proportion, PD band, prescription and purchase history by customer id.
when_to_use: The request names a customer id, or the session already has one.
---

# resolve_customer

Input: `customer_id`. Output: `found`, the `Customer` (face, PD band, rx for both eyes) and the brands they bought most.
Never sends names to a model; only ids leave this skill.
Failure modes: unknown id returns `found=false`; the orchestrator then asks for the prescription instead of guessing.
