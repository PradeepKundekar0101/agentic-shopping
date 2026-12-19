---
name: explain_alternatives
description: When no cart passes every rule, tell the shopper in their own language which rule failed and the nearest relaxations.
when_to_use: After build_cart returns no_valid_cart. Never adds options; only phrases the ones build_cart computed.
---

# explain_alternatives

Input: the shopper's request text, the constraints that were applied, and build_cart's `diagnosis`
(`matches`, `eliminated` per rule, `relaxations`).
Output: `message` and `source` (`model` | `code`).

A small model writes one or two short sentences in the shopper's language (English, Hindi, Hinglish).
It may only use facts in its input: the rules that removed products and the relaxations, which are computed in
code (budget +Rs X, a later delivery date, dropping one attribute).
Code checks the answer: if it contains a number that is not in the input, or the model is unavailable, the
plain code message is used instead. The relaxations themselves always come from code; the UI shows them as
quick replies.
