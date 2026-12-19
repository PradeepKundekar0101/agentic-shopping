-- Vision Hack Track 04 - Agentic Shopping
-- Schema for the catalog, customers, and the fulfilment data (stock, delivery, offers, lenses).
-- Safe to re-run.

BEGIN;

CREATE TABLE IF NOT EXISTS catalog (
    product_id                text PRIMARY KEY,
    product_name              text NOT NULL,
    brand_name                text,
    collection_group          text,
    classification            text NOT NULL,          -- eyeframe | sunglasses
    product_gender            text,                   -- Men | Women | Unisex
    frame_shape               text,
    frame_type                text,                   -- Full Rim | Half Rim | Rimless
    frame_material            text,
    temple_material           text,
    frame_color               text,
    frame_size                text,                   -- Extra Narrow .. Extra Wide (can be null)
    market_price              numeric(10,2),
    lenskart_price            numeric(10,2) NOT NULL,
    image_url                 text,
    side_image_url            text,
    model_name                text,
    catalog_bridge_mm         numeric(5,1),
    catalog_frame_width_mm    numeric(5,1),
    catalog_lens_width_mm     numeric(5,1),
    catalog_temple_length_mm  numeric(5,1)
);
CREATE INDEX IF NOT EXISTS catalog_filter_idx
    ON catalog (classification, frame_shape, frame_size, lenskart_price);

CREATE TABLE IF NOT EXISTS customers (
    customer_id         text PRIMARY KEY,
    customer_gender     text,
    age_years           int,
    age_band            text,
    zone                text,
    face_shape          text,
    skin_tone           text,
    face_proportion     text,                         -- wide / short | balanced | long / narrow
    brow_eye_gap        text,
    canthal_tilt        text,
    nose_alar           text,
    nose_length         text,
    philtrum            text,
    facial_hair         text,
    vision              text,
    astigmatism         text,
    sph_right           numeric(5,2),
    cyl_right           numeric(5,2),
    axis_right          int,
    sph_left            numeric(5,2),
    cyl_left            numeric(5,2),
    axis_left           int,
    pd_mm               numeric(4,1),
    pd_band             text,
    purchase_count      int,
    last_purchase_date  date
);

CREATE TABLE IF NOT EXISTS purchases (
    id             bigserial PRIMARY KEY,
    customer_id    text NOT NULL REFERENCES customers(customer_id),
    product_id     text NOT NULL REFERENCES catalog(product_id),
    purchase_date  date
);
CREATE INDEX IF NOT EXISTS purchases_customer_idx ON purchases (customer_id);
CREATE INDEX IF NOT EXISTS purchases_product_idx  ON purchases (product_id);

CREATE TABLE IF NOT EXISTS warehouses (
    warehouse_id  text PRIMARY KEY,
    city          text NOT NULL,
    zone          text
);

CREATE TABLE IF NOT EXISTS stock (
    product_id    text NOT NULL REFERENCES catalog(product_id),
    warehouse_id  text NOT NULL REFERENCES warehouses(warehouse_id),
    qty           int  NOT NULL CHECK (qty >= 0),
    PRIMARY KEY (product_id, warehouse_id)
);

CREATE TABLE IF NOT EXISTS delivery (
    warehouse_id   text NOT NULL REFERENCES warehouses(warehouse_id),
    city           text NOT NULL,
    days           int  NOT NULL CHECK (days > 0),
    cod_available  boolean NOT NULL DEFAULT true,
    PRIMARY KEY (warehouse_id, city)
);

CREATE TABLE IF NOT EXISTS offers (
    offer_id     text PRIMARY KEY,
    type         text NOT NULL,     -- percent_off_min_cart | flat_off_brand | free_lens_upgrade
    percent      numeric(5,2) DEFAULT 0,
    min_cart     numeric(10,2) DEFAULT 0,
    brand        text,
    flat         numeric(10,2) DEFAULT 0,
    valid_until  date NOT NULL,
    stackable    boolean NOT NULL DEFAULT false,
    text         text
);

CREATE TABLE IF NOT EXISTS lenses (
    lens_id   text PRIMARY KEY,
    name      text NOT NULL,
    price     numeric(10,2) NOT NULL,
    "index"   numeric(4,2) NOT NULL,   -- refractive index; 1.61+ needed for high power in rimless / half rim
    sph_min   numeric(5,2) NOT NULL,
    sph_max   numeric(5,2) NOT NULL,
    max_cyl   numeric(5,2) NOT NULL,
    features  text                     -- pipe separated: anti_glare|blue_cut|thin|photochromic|zero_power
);

CREATE TABLE IF NOT EXISTS practice_requests (
    id       text PRIMARY KEY,
    payload  jsonb NOT NULL
);

-- Where can a product ship from, and how fast, per city (only warehouses with stock).
CREATE OR REPLACE VIEW product_availability AS
SELECT s.product_id,
       d.city,
       min(d.days)                       AS best_days,
       sum(s.qty)                        AS total_qty,
       bool_or(d.cod_available)          AS cod_available
FROM stock s
JOIN delivery d USING (warehouse_id)
WHERE s.qty > 0
GROUP BY s.product_id, d.city;

COMMIT;
