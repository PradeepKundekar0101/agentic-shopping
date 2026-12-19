-- Agent working memory, carts, reservations, orders, review queue, audit, eval candidates.
-- Plus the stock functions that make "two buyers, last unit" safe. Safe to re-run.

BEGIN;

CREATE TABLE IF NOT EXISTS sessions (
    session_id   text PRIMARY KEY,
    user_id      text NOT NULL,
    constraints  jsonb NOT NULL DEFAULT '{}',          -- latest merged constraints (working memory)
    created_at   timestamptz NOT NULL DEFAULT now(),
    updated_at   timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS turns (
    id           bigserial PRIMARY KEY,
    session_id   text NOT NULL REFERENCES sessions(session_id),
    user_id      text NOT NULL,
    request_id   text NOT NULL UNIQUE,
    text         text NOT NULL,
    constraints  jsonb,
    outcome      text,                                  -- cart | no_valid_cart | clarify | error
    result       jsonb,
    latency_ms   int,
    cost_inr     numeric(10,4),
    created_at   timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS carts (
    cart_id      text PRIMARY KEY,
    session_id   text NOT NULL REFERENCES sessions(session_id),
    user_id      text NOT NULL,
    request_id   text NOT NULL,
    status       text NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'ordered', 'expired', 'review')),
    constraints  jsonb NOT NULL,
    offer_id     text REFERENCES offers(offer_id),
    subtotal     numeric(10,2) NOT NULL,
    discount     numeric(10,2) NOT NULL DEFAULT 0,
    total        numeric(10,2) NOT NULL,
    city         text,
    created_at   timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS cart_items (
    id            bigserial PRIMARY KEY,
    cart_id       text NOT NULL REFERENCES carts(cart_id),
    product_id    text NOT NULL REFERENCES catalog(product_id),
    lens_id       text REFERENCES lenses(lens_id),
    warehouse_id  text NOT NULL REFERENCES warehouses(warehouse_id),
    qty           int  NOT NULL DEFAULT 1 CHECK (qty > 0),
    frame_price   numeric(10,2) NOT NULL,
    lens_price    numeric(10,2) NOT NULL DEFAULT 0,
    eta_days      int
);

CREATE TABLE IF NOT EXISTS reservations (
    id               bigserial PRIMARY KEY,
    session_id       text NOT NULL,
    cart_id          text REFERENCES carts(cart_id),
    product_id       text NOT NULL,
    warehouse_id     text NOT NULL,
    qty              int  NOT NULL DEFAULT 1,
    idempotency_key  text NOT NULL,
    status           text NOT NULL DEFAULT 'held' CHECK (status IN ('held', 'converted', 'released')),
    expires_at       timestamptz NOT NULL,
    created_at       timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (product_id, warehouse_id) REFERENCES stock(product_id, warehouse_id)
);
CREATE INDEX IF NOT EXISTS reservations_held_idx ON reservations (expires_at) WHERE status = 'held';

CREATE TABLE IF NOT EXISTS orders (
    order_id         text PRIMARY KEY,
    cart_id          text NOT NULL REFERENCES carts(cart_id),
    session_id       text NOT NULL,
    user_id          text NOT NULL,
    idempotency_key  text NOT NULL UNIQUE,              -- a retried or double-clicked order is placed once
    payment          text NOT NULL DEFAULT 'COD' CHECK (payment = 'COD'),
    total            numeric(10,2) NOT NULL,
    city             text,
    created_at       timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS orders_one_per_cart ON orders (cart_id);

CREATE TABLE IF NOT EXISTS order_items (
    id            bigserial PRIMARY KEY,
    order_id      text NOT NULL REFERENCES orders(order_id),
    product_id    text NOT NULL,
    lens_id       text,
    warehouse_id  text NOT NULL,
    qty           int  NOT NULL,
    frame_price   numeric(10,2) NOT NULL,
    lens_price    numeric(10,2) NOT NULL
);

CREATE TABLE IF NOT EXISTS review_queue (
    id          bigserial PRIMARY KEY,
    session_id  text,
    user_id     text,
    request_id  text,
    tier        text NOT NULL,
    action      jsonb NOT NULL,
    reasons     jsonb NOT NULL,
    status      text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'rejected')),
    decided_by  text,
    decided_at  timestamptz,
    created_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS audit_log (
    id          bigserial PRIMARY KEY,
    session_id  text,
    user_id     text,
    request_id  text,
    actor       text NOT NULL,                          -- policy_engine | guard_model | human | system
    action      text NOT NULL,
    tier        text,
    decision    text NOT NULL,                          -- allow | block | escalate
    detail      jsonb,
    created_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS eval_candidates (
    id           bigserial PRIMARY KEY,
    request_id   text,
    text         text NOT NULL,
    constraints  jsonb,
    reason       text NOT NULL,                         -- gate_fail | guard_block | exception | thumbs_down | ...
    detail       jsonb,
    status       text NOT NULL DEFAULT 'new' CHECK (status IN ('new', 'promoted', 'dismissed')),
    created_at   timestamptz NOT NULL DEFAULT now()
);

-- Return held units whose hold expired. Called on read before reserving, and safe to run from cron.
CREATE OR REPLACE FUNCTION release_expired_reservations() RETURNS int
LANGUAGE plpgsql AS $$
DECLARE n int;
BEGIN
    WITH expired AS (
        UPDATE reservations SET status = 'released'
         WHERE status = 'held' AND expires_at < now()
        RETURNING product_id, warehouse_id, qty
    ), back AS (
        SELECT product_id, warehouse_id, sum(qty) AS qty FROM expired GROUP BY 1, 2
    )
    UPDATE stock s SET qty = s.qty + b.qty FROM back b
     WHERE s.product_id = b.product_id AND s.warehouse_id = b.warehouse_id;
    GET DIAGNOSTICS n = ROW_COUNT;
    RETURN n;
END $$;

-- Reserve units. The conditional decrement succeeds for exactly one caller when qty = 1.
-- Returns the reservation id, or NULL when out of stock.
CREATE OR REPLACE FUNCTION reserve_item(p_session_id text, p_cart_id text, p_product_id text,
                                        p_warehouse_id text, p_qty int, p_idempotency_key text,
                                        p_ttl_minutes int DEFAULT 10) RETURNS bigint
LANGUAGE plpgsql AS $$
DECLARE rid bigint;
BEGIN
    UPDATE stock SET qty = qty - p_qty
     WHERE product_id = p_product_id AND warehouse_id = p_warehouse_id AND qty >= p_qty;
    IF NOT FOUND THEN
        RETURN NULL;
    END IF;
    INSERT INTO reservations (session_id, cart_id, product_id, warehouse_id, qty, idempotency_key, expires_at)
    VALUES (p_session_id, p_cart_id, p_product_id, p_warehouse_id, p_qty, p_idempotency_key,
            now() + make_interval(mins => p_ttl_minutes))
    RETURNING id INTO rid;
    RETURN rid;
END $$;

-- Convert this cart's held reservations into an order. Raises unique_violation on a reused key.
CREATE OR REPLACE FUNCTION place_order(p_order_id text, p_cart_id text, p_idempotency_key text) RETURNS text
LANGUAGE plpgsql AS $$
DECLARE c carts%ROWTYPE;
BEGIN
    SELECT * INTO c FROM carts WHERE cart_id = p_cart_id FOR UPDATE;
    IF c.status <> 'open' THEN
        RAISE EXCEPTION 'cart % is %', p_cart_id, c.status USING ERRCODE = 'check_violation';
    END IF;
    INSERT INTO orders (order_id, cart_id, session_id, user_id, idempotency_key, total, city)
    VALUES (p_order_id, c.cart_id, c.session_id, c.user_id, p_idempotency_key, c.total, c.city);
    INSERT INTO order_items (order_id, product_id, lens_id, warehouse_id, qty, frame_price, lens_price)
    SELECT p_order_id, product_id, lens_id, warehouse_id, qty, frame_price, lens_price
      FROM cart_items WHERE cart_id = p_cart_id;
    UPDATE reservations SET status = 'converted'
     WHERE cart_id = p_cart_id AND idempotency_key = p_idempotency_key AND status = 'held';
    UPDATE carts SET status = 'ordered' WHERE cart_id = p_cart_id;
    RETURN p_order_id;
END $$;

COMMIT;
