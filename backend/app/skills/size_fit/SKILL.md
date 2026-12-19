---
name: size_fit
description: Allowed frame size bands from face proportion and PD band (fit_rules.json).
when_to_use: Whenever the face is known, from the customer record or from words like "wide face".
---

# size_fit

Input: the customer's measured face proportion and PD band, and any face words from the request.
Output: allowed `sizes` and their `source`. Empty sizes means no size rule applies (face unknown).
The measured record wins over words; a disagreement is noted, not hidden.
From words only ("wide face"), the window keeps the half that leans that way: a subset of the rule, never wider.
Products with no size cannot be size-verified, so they never pass when a size rule applies.
