import json
import os
from functools import cache
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent  # backend/


@cache
def config() -> dict:
    return yaml.safe_load((ROOT / "config.yaml").read_text())


@cache
def fit_rules() -> dict:
    # fit_rules.json ships with the data folder, so new organiser data brings its own rules.
    path = Path(os.getenv("FIT_RULES_PATH", ROOT.parent / "data" / "generated" / "fit_rules.json"))
    return json.loads(path.read_text())
