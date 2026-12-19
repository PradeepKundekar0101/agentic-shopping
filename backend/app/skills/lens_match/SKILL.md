---
name: lens_match
description: Cheapest lens per frame type that covers the prescription and the requested feature.
when_to_use: When lenses are needed; run once for all candidate frame types.
---

# lens_match

Input: prescription, requested feature (blue_cut, photochromic, ...), frame types present in the candidates.
Output: the lens to use for each frame type, or the reason none fits.
Rules: lens SPH range covers both eyes; |CYL| <= lens max; zero-power lenses only for zero power;
|SPH| > 4 in Rimless or Half Rim needs index >= 1.61 (fit_rules.json high_power_rule).
