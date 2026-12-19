-- Shopper accounts for email + password login. Safe to re-run.

BEGIN;

CREATE TABLE IF NOT EXISTS users (
    user_id        text PRIMARY KEY,
    email          text NOT NULL UNIQUE CHECK (email = lower(email)),
    password_hash  text NOT NULL,
    created_at     timestamptz NOT NULL DEFAULT now()
);

-- The sidebar lists a user's conversations, newest first.
CREATE INDEX IF NOT EXISTS sessions_user_idx ON sessions (user_id);

COMMIT;
