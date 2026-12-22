"""The shopper's delivery details. Postgres only: never written to the context graph or to search."""

import re

import psycopg

from app.db import vocab

FIELDS = ("full_name", "phone", "line", "city", "pincode")


def phone(raw: str | None) -> str | None:
    """A 10-digit Indian mobile number, with an optional +91 or 0 in front; None if it is not one."""
    digits = re.sub(r"\D", "", raw or "")
    digits = digits[2:] if len(digits) == 12 and digits.startswith("91") else digits
    digits = digits[1:] if len(digits) == 11 and digits.startswith("0") else digits
    return digits if re.fullmatch(r"[6-9]\d{9}", digits) else None


def pincode(raw: str | None) -> str | None:
    digits = re.sub(r"\s", "", raw or "")
    return digits if re.fullmatch(r"[1-9]\d{5}", digits) else None


def city(raw: str | None) -> str | None:
    """The served city's own spelling ("pune" -> "Pune"); None if we do not deliver there."""
    return next((c for c in vocab()["cities"] if c.lower() == (raw or "").strip().lower()), None)


def get(conn: psycopg.Connection, user_id: str) -> dict:
    row = conn.execute(f"SELECT {', '.join(FIELDS)}, source, updated_at FROM profiles WHERE user_id = %s",
                       (user_id,)).fetchone()
    return dict(row) if row else {f: None for f in FIELDS} | {"source": None, "updated_at": None}


def save(conn: psycopg.Connection, user_id: str, fields: dict, source: str) -> None:
    """Upsert the given fields only; anything not given keeps its value. Callers validate first."""
    fields = {k: v for k, v in fields.items() if k in FIELDS and v}
    if not fields:
        return
    cols = ", ".join(fields)
    conn.execute(
        f"""INSERT INTO profiles (user_id, {cols}, source) VALUES (%s, {', '.join(['%s'] * len(fields))}, %s)
            ON CONFLICT (user_id) DO UPDATE SET {', '.join(f'{k} = EXCLUDED.{k}' for k in fields)},
                source = EXCLUDED.source, updated_at = now()""",
        (user_id, *fields.values(), source))


def delivery_address(conn: psycopg.Connection, user_id: str) -> dict | None:
    """The complete address an order can go to, or None while any part is missing."""
    p = get(conn, user_id)
    return {f: p[f] for f in FIELDS} if all(p[f] for f in FIELDS) else None
