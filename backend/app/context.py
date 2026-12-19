from dataclasses import dataclass, field
from datetime import date

import psycopg


class BudgetExceeded(Exception):
    pass


@dataclass
class Ctx:
    """Per-request state shared by the orchestrator and skills."""

    conn: psycopg.Connection
    today: date
    request_id: str
    session_id: str
    user_id: str
    skill_calls: int = 0
    cost_inr: float = 0.0
    model_calls: list[dict] = field(default_factory=list)   # model, why, tokens, cost, ms
    fallbacks: list[str] = field(default_factory=list)       # logged degradations
    grants: set[tuple[str, str]] = field(default_factory=set)  # (write skill, cart_id) the policy engine allowed
