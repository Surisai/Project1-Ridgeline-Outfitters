-- =====================================================================
-- 01_create_raw.sql
-- Landing zone. Every column is TEXT on purpose: raw extracts are loaded
-- exactly as received so that nothing is silently coerced or rejected.
-- Typing and cleaning happen in 04_clean.sql.
-- =====================================================================

DROP SCHEMA IF EXISTS raw CASCADE;
CREATE SCHEMA raw;

CREATE TABLE raw.customers (
    customer_id          TEXT,
    first_name           TEXT,
    last_name            TEXT,
    email                TEXT,
    signup_date          TEXT,
    country              TEXT,
    province_state       TEXT,
    city                 TEXT,
    birth_year           TEXT,
    acquisition_channel  TEXT,
    marketing_opt_in     TEXT
);

CREATE TABLE raw.products (
    sku                  TEXT,
    product_name         TEXT,
    category             TEXT,
    brand                TEXT,
    gender               TEXT,
    color                TEXT,
    list_price_cad       TEXT,
    unit_cost_cad        TEXT,
    launch_date          TEXT,
    discontinued_date    TEXT
);

CREATE TABLE raw.orders (
    order_id             TEXT,
    customer_id          TEXT,
    order_ts             TEXT,
    device               TEXT,
    currency             TEXT,
    discount_code        TEXT,
    subtotal             TEXT,
    discount_total       TEXT,
    shipping_fee         TEXT,
    order_total          TEXT,
    carrier              TEXT,
    ship_date            TEXT,
    delivered_date       TEXT,
    order_status         TEXT,
    ship_country         TEXT,
    ship_region          TEXT
);

CREATE TABLE raw.order_items (
    order_item_id        TEXT,
    order_id             TEXT,
    line_number          TEXT,
    sku                  TEXT,
    quantity             TEXT,
    unit_price           TEXT,
    discount_amount      TEXT
);

CREATE TABLE raw.returns (
    return_id            TEXT,
    order_id             TEXT,
    line_number          TEXT,
    return_date          TEXT,
    quantity_returned    TEXT,
    reason               TEXT,
    refund_amount        TEXT,
    return_status        TEXT
);

CREATE TABLE raw.marketing_spend (
    spend_date           TEXT,
    channel              TEXT,
    spend                TEXT,
    impressions          TEXT,
    clicks               TEXT
);

CREATE TABLE raw.fx_rates (
    month                TEXT,
    currency             TEXT,
    rate_to_cad          TEXT
);
