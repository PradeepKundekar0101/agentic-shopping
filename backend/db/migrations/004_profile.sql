-- Shopper profile: where orders are delivered. Safe to re-run.

BEGIN;

CREATE TABLE IF NOT EXISTS profiles (
    user_id     text PRIMARY KEY,
    full_name   text,
    phone       text CHECK (phone ~ '^[6-9][0-9]{9}$'),           -- Indian mobile, 10 digits
    line        text,                                             -- house, street, area
    city        text,                                             -- a city we deliver to
    pincode     text CHECK (pincode ~ '^[1-9][0-9]{5}$'),
    source      text NOT NULL DEFAULT 'shopper' CHECK (source IN ('shopper', 'assistant')),  -- who last changed it
    updated_at  timestamptz NOT NULL DEFAULT now()
);

-- The address an order was placed for, as it was then: a later profile edit must not move a placed order.
ALTER TABLE orders ADD COLUMN IF NOT EXISTS delivery_address jsonb;

COMMIT;
