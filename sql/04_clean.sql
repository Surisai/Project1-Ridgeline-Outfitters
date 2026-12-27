-- =====================================================================
-- 04_clean.sql
-- raw  ->  staging : typed, standardised, de-duplicated, test data removed.
-- Every rule below maps to an issue found by 03_profile_raw.sql.
-- =====================================================================

DROP SCHEMA IF EXISTS staging CASCADE;
CREATE SCHEMA staging;

-- ---------------------------------------------------------------------
-- Reference: every spelling of a province / state seen in the raw data
-- ---------------------------------------------------------------------
CREATE TABLE staging.region_lookup (
    region_code  CHAR(2) PRIMARY KEY,
    region_name  TEXT NOT NULL,
    country      CHAR(2) NOT NULL,
    alt_spelling TEXT            -- abbreviation used by the legacy CRM
);

INSERT INTO staging.region_lookup VALUES
    ('ON','Ontario','CA','ONT'), ('QC','Quebec','CA','QUE'),
    ('BC','British Columbia','CA',NULL), ('AB','Alberta','CA','ALTA'),
    ('MB','Manitoba','CA','MAN'), ('SK','Saskatchewan','CA','SASK'),
    ('NS','Nova Scotia','CA',NULL), ('NB','New Brunswick','CA',NULL),
    ('NL','Newfoundland and Labrador','CA',NULL), ('PE','Prince Edward Island','CA',NULL),
    ('YT','Yukon','CA',NULL),
    ('WA','Washington','US','WASH'), ('CA','California','US','CALIF'),
    ('CO','Colorado','US','COLO'), ('OR','Oregon','US',NULL), ('NY','New York','US',NULL),
    ('MA','Massachusetts','US',NULL), ('MN','Minnesota','US',NULL), ('MI','Michigan','US',NULL),
    ('IL','Illinois','US',NULL), ('UT','Utah','US',NULL), ('PA','Pennsylvania','US',NULL),
    ('VT','Vermont','US',NULL), ('ME','Maine','US',NULL), ('MT','Montana','US',NULL),
    ('ID','Idaho','US',NULL), ('WI','Wisconsin','US',NULL);

-- Normalise any spelling to a matching key: upper case, no dots, no spaces
CREATE FUNCTION staging.region_key(t TEXT) RETURNS TEXT
LANGUAGE sql IMMUTABLE AS $$ SELECT UPPER(REGEXP_REPLACE(t, '[.\s]', '', 'g')) $$;

-- ---------------------------------------------------------------------
-- Customers
-- ---------------------------------------------------------------------
CREATE TABLE staging.customers AS
WITH typed AS (
    SELECT
        customer_id::INT                                        AS customer_id,
        INITCAP(TRIM(first_name))                               AS first_name,
        INITCAP(TRIM(last_name))                                AS last_name,
        LOWER(NULLIF(TRIM(email), ''))                          AS email,
        CASE WHEN signup_date ~ '^\d{2}/\d{2}/\d{4}$'
             THEN TO_DATE(signup_date, 'MM/DD/YYYY')            -- legacy CRM format
             ELSE signup_date::DATE END                         AS signup_date,
        CASE UPPER(TRIM(country)) WHEN 'CANADA' THEN 'CA'
                                  WHEN 'USA'    THEN 'US'
                                  ELSE UPPER(TRIM(country)) END AS country,
        province_state                                          AS province_state_raw,
        TRIM(city)                                              AS city,
        CASE WHEN birth_year::INT BETWEEN 1925 AND 2009
             THEN birth_year::INT END                           AS birth_year,
        acquisition_channel,
        marketing_opt_in::BOOLEAN                               AS marketing_opt_in
    FROM raw.customers
)
SELECT
    t.customer_id, t.first_name, t.last_name, t.email, t.signup_date, t.country,
    r.region_code AS province_state,
    t.city, t.birth_year, t.acquisition_channel, t.marketing_opt_in,
    COALESCE(t.email LIKE '%@test.ridgelineoutfitters.com', FALSE)
      OR (t.first_name = 'Test' AND t.last_name ~ '^User\d+$')  AS is_test_account   -- some QA rows lost their email
FROM typed t
LEFT JOIN staging.region_lookup r
       ON r.country = t.country
      AND staging.region_key(t.province_state_raw)
          IN (r.region_code, staging.region_key(r.region_name), r.alt_spelling);

-- Duplicate accounts: same normalised email. Keep the earliest sign-up as
-- the canonical customer and map every other id onto it.
CREATE TABLE staging.customer_id_map AS
SELECT
    customer_id,
    FIRST_VALUE(customer_id) OVER (
        PARTITION BY COALESCE(email, 'no-email-' || customer_id)
        ORDER BY signup_date, customer_id)                      AS canonical_customer_id
FROM staging.customers;

ALTER TABLE staging.customer_id_map ADD PRIMARY KEY (customer_id);

-- ---------------------------------------------------------------------
-- Products
-- ---------------------------------------------------------------------
CREATE TABLE staging.products AS
SELECT
    TRIM(sku)                                   AS sku,
    TRIM(product_name)                          AS product_name,
    INITCAP(LOWER(TRIM(category)))              AS category,
    TRIM(brand)                                 AS brand,
    (TRIM(brand) = 'Ridgeline')                 AS is_house_brand,
    gender,
    color,
    list_price_cad::NUMERIC(10,2)               AS list_price_cad,
    unit_cost_cad::NUMERIC(10,2)                AS unit_cost_cad,
    launch_date::DATE                           AS launch_date,
    NULLIF(discontinued_date, '')::DATE         AS discontinued_date
FROM raw.products;

ALTER TABLE staging.products ADD PRIMARY KEY (sku);

-- ---------------------------------------------------------------------
-- FX rates (monthly USD -> CAD)
-- ---------------------------------------------------------------------
CREATE TABLE staging.fx_rates AS
SELECT month::DATE AS month, currency, rate_to_cad::NUMERIC(8,4) AS rate_to_cad
FROM raw.fx_rates;

-- ---------------------------------------------------------------------
-- Orders
-- ---------------------------------------------------------------------
CREATE TABLE staging.orders AS
WITH dedup AS (                       -- ingestion retries produced exact duplicates
    SELECT DISTINCT * FROM raw.orders
),
typed AS (
    SELECT
        d.order_id,
        d.customer_id::INT                                       AS source_customer_id,
        d.order_ts::TIMESTAMP                                    AS order_ts,
        COALESCE(d.device, 'Unknown')                            AS device,
        CASE
            WHEN UPPER(d.currency) IN ('CAD', 'CA$') THEN 'CAD'
            WHEN UPPER(d.currency) IN ('USD', 'US$') THEN 'USD'
            WHEN d.currency IS NULL AND d.ship_country = 'CA' THEN 'CAD'   -- legacy default
            WHEN d.currency IS NULL AND d.ship_country = 'US' THEN 'USD'
        END                                                      AS currency,
        NULLIF(d.discount_code, '')                              AS discount_code,
        d.subtotal::NUMERIC(12,2)                                AS subtotal,
        d.discount_total::NUMERIC(12,2)                          AS discount_total,
        d.shipping_fee::NUMERIC(12,2)                            AS shipping_fee,
        d.order_total::NUMERIC(12,2)                             AS order_total,
        d.carrier,
        d.ship_date::DATE                                        AS ship_date,
        d.delivered_date::DATE                                   AS delivered_date,
        d.order_status,
        d.ship_country,
        d.ship_region
    FROM dedup d
)
SELECT
    t.order_id,
    m.canonical_customer_id                                      AS customer_id,
    t.source_customer_id,
    t.order_ts,
    t.order_ts::DATE                                             AS order_date,
    t.device, t.currency, t.discount_code,
    t.subtotal, t.discount_total, t.shipping_fee, t.order_total,
    COALESCE(fx.rate_to_cad, 1)                                  AS fx_to_cad,
    t.carrier, t.ship_date, t.delivered_date, t.order_status,
    t.ship_country, t.ship_region,
    (t.order_status = 'Delivered' AND t.delivered_date IS NULL)  AS delivery_scan_missing
FROM typed t
JOIN staging.customer_id_map m ON m.customer_id = t.source_customer_id
JOIN staging.customers c       ON c.customer_id = t.source_customer_id
LEFT JOIN staging.fx_rates fx
       ON fx.currency = t.currency
      AND fx.month = DATE_TRUNC('month', t.order_ts)::DATE
WHERE NOT c.is_test_account
  AND t.order_total > 0.01;

ALTER TABLE staging.orders ADD PRIMARY KEY (order_id);

-- ---------------------------------------------------------------------
-- Order items
-- ---------------------------------------------------------------------
CREATE TABLE staging.order_items AS
SELECT
    oi.order_item_id::INT                                        AS order_item_id,
    oi.order_id,
    oi.line_number::INT                                          AS line_number,
    oi.sku,
    ABS(oi.quantity::INT)                                        AS quantity,       -- sign errors
    CASE WHEN oi.unit_price::NUMERIC > 20 * p.list_price_cad      -- cents keyed as dollars
         THEN ROUND(oi.unit_price::NUMERIC / 100, 2)
         ELSE oi.unit_price::NUMERIC END::NUMERIC(10,2)          AS unit_price,
    COALESCE(oi.discount_amount::NUMERIC, 0)::NUMERIC(10,2)      AS discount_amount,
    (oi.quantity::INT < 0)                                       AS fixed_negative_qty,
    (oi.unit_price::NUMERIC > 20 * p.list_price_cad)             AS fixed_price_scale
FROM raw.order_items oi
JOIN staging.orders   o ON o.order_id = oi.order_id               -- drops test-order lines
JOIN staging.products p ON p.sku = oi.sku;

ALTER TABLE staging.order_items ADD PRIMARY KEY (order_item_id);
CREATE UNIQUE INDEX ON staging.order_items (order_id, line_number);

-- ---------------------------------------------------------------------
-- Returns
-- ---------------------------------------------------------------------
CREATE TABLE staging.returns AS
SELECT
    r.return_id,
    r.order_id,
    r.line_number::INT                                           AS line_number,
    oi.order_item_id,
    CASE WHEN r.return_date::DATE >= o.order_date
         THEN r.return_date::DATE END                            AS return_date,   -- 1970 placeholders -> NULL
    r.quantity_returned::INT                                     AS quantity_returned,
    INITCAP(REPLACE(LOWER(TRIM(r.reason)), '_', ' '))            AS reason,
    NULLIF(r.refund_amount, '')::NUMERIC(10,2)                   AS refund_amount,
    r.return_status
FROM raw.returns r
JOIN staging.order_items oi                                       -- drops orphans
  ON oi.order_id = r.order_id AND oi.line_number = r.line_number::INT
JOIN staging.orders o ON o.order_id = r.order_id;

ALTER TABLE staging.returns ADD PRIMARY KEY (return_id);

-- ---------------------------------------------------------------------
-- Marketing spend: standard channel names + a complete date spine.
-- Missing days are imputed with the mean of the neighbouring days.
-- ---------------------------------------------------------------------
CREATE TABLE staging.marketing_spend AS
WITH std AS (
    SELECT
        spend_date::DATE AS spend_date,
        CASE
            WHEN channel IN ('paid_social', 'Meta/IG')    THEN 'Paid Social'
            WHEN channel IN ('paid_search', 'Google Ads') THEN 'Paid Search'
            WHEN LOWER(channel) = 'email'                 THEN 'Email'
            ELSE channel
        END                         AS channel,
        spend::NUMERIC(12,2)        AS spend,
        impressions::BIGINT         AS impressions,
        clicks::BIGINT              AS clicks
    FROM raw.marketing_spend
),
spine AS (
    SELECT d::DATE AS spend_date, ch.channel
    FROM generate_series('2022-01-01'::DATE, '2025-12-31'::DATE, '1 day') d
    CROSS JOIN (VALUES ('Paid Search'), ('Paid Social'), ('Affiliate'), ('Email')) ch(channel)
),
joined AS (
    SELECT s.spend_date, s.channel, x.spend, x.impressions, x.clicks,
           LAG(x.spend)  OVER w AS prev_spend,  LEAD(x.spend)  OVER w AS next_spend,
           LAG(x.impressions) OVER w AS prev_imp, LEAD(x.impressions) OVER w AS next_imp,
           LAG(x.clicks) OVER w AS prev_clk,    LEAD(x.clicks) OVER w AS next_clk
    FROM spine s
    LEFT JOIN std x USING (spend_date, channel)
    WINDOW w AS (PARTITION BY s.channel ORDER BY s.spend_date)
)
SELECT
    spend_date,
    channel,
    COALESCE(spend, ROUND((COALESCE(prev_spend, next_spend) + COALESCE(next_spend, prev_spend)) / 2, 2)) AS spend,
    COALESCE(impressions, (COALESCE(prev_imp, next_imp) + COALESCE(next_imp, prev_imp)) / 2)             AS impressions,
    COALESCE(clicks, (COALESCE(prev_clk, next_clk) + COALESCE(next_clk, prev_clk)) / 2)                  AS clicks,
    (spend IS NULL)                                                                                     AS is_imputed
FROM joined;

ALTER TABLE staging.marketing_spend ADD PRIMARY KEY (spend_date, channel);

-- ---------------------------------------------------------------------
-- Post-clean validation: every query below should return zero rows / 0
-- ---------------------------------------------------------------------
SELECT 'customers with unmapped region' AS validation, COUNT(*) AS failures
FROM staging.customers WHERE province_state IS NULL
UNION ALL
SELECT 'orders lost beyond the expected duplicates + test orders',
       (SELECT COUNT(DISTINCT order_id) FROM raw.orders WHERE order_total::NUMERIC > 0.01)
       - (SELECT COUNT(*) FROM staging.orders)
UNION ALL
SELECT 'orders with unknown currency', COUNT(*) FROM staging.orders WHERE currency IS NULL
UNION ALL
SELECT 'currency does not match ship country', COUNT(*)
FROM staging.orders
WHERE (ship_country = 'CA') <> (currency = 'CAD')
UNION ALL
SELECT 'order subtotal does not reconcile with its lines', COUNT(*)
FROM (SELECT o.order_id
      FROM staging.orders o JOIN staging.order_items oi USING (order_id)
      GROUP BY o.order_id, o.subtotal
      HAVING ABS(SUM(oi.quantity * oi.unit_price) - o.subtotal) > 0.05) x
UNION ALL
SELECT 'returned more units than were bought', COUNT(*)
FROM staging.returns r JOIN staging.order_items oi USING (order_item_id)
WHERE r.quantity_returned > oi.quantity;
