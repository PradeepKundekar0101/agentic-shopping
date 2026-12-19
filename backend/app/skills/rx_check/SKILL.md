---
name: rx_check
description: Validate a prescription and pick which one to use; flag conflicts instead of fixing them.
when_to_use: Whenever lenses are needed, after parse_request and resolve_customer.
---

# rx_check

Input: the power typed in the request (if any), the customer's stored power (if any), `needs_lens`.
Output: `ok`, the prescription to use, `issues`, and one `question` when the shopper must answer.

Checks per eye: SPH and CYL in range and on 0.25 steps; CYL other than 0 needs AXIS 1-180.
Conflict: typed power differs from the stored record -> hold and ask which is current. Never pick silently.
Missing: lenses needed but no power anywhere -> ask for it (or a customer id).
