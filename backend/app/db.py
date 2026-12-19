import os
from functools import cache

from supabase import Client, create_client


@cache
def get_supabase() -> Client | None:
    url, key = os.getenv("SUPABASE_URL"), os.getenv("SUPABASE_SERVICE_ROLE_KEY")
    return create_client(url, key) if url and key else None
