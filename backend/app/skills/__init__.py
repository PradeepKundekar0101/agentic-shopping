"""Skill registry (procedural memory). Each skill is a folder with SKILL.md, schema.py (Input/Output) and
handler.py (run). The router reads only SKILL.md front-matter; every call is a traced, budgeted span."""

import importlib
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import yaml
from pydantic import BaseModel

from app import tracing
from app.config import config
from app.context import BudgetExceeded, Ctx


@dataclass(frozen=True)
class Skill:
    name: str
    meta: dict
    Input: type[BaseModel]
    Output: type[BaseModel]
    run: Callable[[BaseModel, Ctx], BaseModel]


def _front_matter(path: Path) -> dict:
    text = path.read_text()
    if not text.startswith("---"):
        raise ValueError(f"{path} has no front-matter")
    return yaml.safe_load(text.split("---", 2)[1])


def _load() -> dict[str, Skill]:
    out = {}
    for d in sorted(Path(__file__).parent.iterdir()):
        if not (d / "SKILL.md").exists():
            continue
        schema = importlib.import_module(f"app.skills.{d.name}.schema")
        handler = importlib.import_module(f"app.skills.{d.name}.handler")
        meta = _front_matter(d / "SKILL.md")
        assert meta["name"] == d.name, f"SKILL.md name {meta['name']} != folder {d.name}"
        out[d.name] = Skill(d.name, meta, schema.Input, schema.Output, handler.run)
    return out


SKILLS = _load()


def manifest() -> list[dict]:
    """What a router sees: name, description, when_to_use. Never the whole SKILL.md."""
    return [{k: s.meta[k] for k in ("name", "description", "when_to_use")} for s in SKILLS.values()]


def invoke(name: str, ctx: Ctx, **kwargs) -> BaseModel:
    skill = SKILLS[name]
    ctx.skill_calls += 1
    if ctx.skill_calls > config()["budgets"]["max_skill_calls"]:
        raise BudgetExceeded(f"skill call {ctx.skill_calls} ({name}) over budget")
    inp = skill.Input(**kwargs)
    with ctx.tool("skill", name, description=skill.meta["description"]), \
            tracing.span(f"skill:{name}", as_type="tool", input=inp.model_dump(mode="json")) as s:
        t0 = time.perf_counter()
        out = skill.run(inp, ctx)
        ms = int((time.perf_counter() - t0) * 1000)
        s.update(output=out.model_dump(mode="json"), metadata={"ms": ms})
    return out
