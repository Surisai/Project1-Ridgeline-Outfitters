-- =====================================================================
-- 05_model.sql
-- staging -> analytics : an analysis-ready star schema.
-- All money is converted to CAD at the monthly average rate.
-- "Net revenue" = merchandise revenue after discounts, before shipping
-- and tax. Cancelled orders are kept but flagged (is_sale = FALSE).
-- =====================================================================

DROP SCHEMA IF EXISTS analytics CASCADE;
CREATE SCHEMA analytics;

-- ---------------------------------------------------------------------
-- dim_products
-- ---------------------------------------------------------------------
CREATE TABLE analytics.dim_products AS
SELECT sku, product_name, category, brand, is_house_brand, gender, color,
       list_price_cad, unit_cost_cad,
       ROUND(1 - unit_cost_cad / list_price_cad, 3) AS list_margin_pct,
       launch_date, discontinued_date
FROM staging.products;
ALTER TABLE analytics.dim_products ADD PRIMARY KEY (sku);

-- ---------------------------------------------------------------------
-- fct_order_items : one row per order line, with returns attached
-- ---------------------------------------------------------------------
CREATE TABLE analytics.fct_order_items AS
WITH ret AS (
    SELECT order_item_id,
           SUM(quantity_returned)            AS returned_qty,
           SUM(COALESCE(refund_amount, 0))   AS refund_amount,
           MIN(reason)                       AS return_reason
    FROM staging.returns
    GROUP BY order_item_id
)
SELECT
    oi.order_item_id,
    oi.order_id,
    o.customer_id,
    o.order_date,
    o.order_status <> 'Cancelled'                                         AS is_sale,
    oi.sku,
    p.category,
    p.brand,
    p.is_house_brand,
    oi.quantity,
    oi.unit_price                                                         AS unit_price_local,
    o.currency,
    ROUND(oi.quantity * oi.unit_price * o.fx_to_cad, 2)                   AS gross_cad,
    ROUND(oi.discount_amount * o.fx_to_cad, 2)                            AS discount_cad,
    ROUND((oi.quantity * oi.unit_price - oi.discount_amount) * o.fx_to_cad, 2) AS net_cad,
    ROUND(oi.quantity * p.unit_cost_cad, 2)                               AS cogs_cad,
    COALESCE(r.returned_qty, 0)                                           AS returned_qty,
    ROUND(COALESCE(r.refund_amount, 0) * o.fx_to_cad, 2)                  AS refund_cad,
    -- returned units are restocked, so their cost is not a loss
    ROUND((oi.quantity * oi.unit_price - oi.discount_amount) * o.fx_to_cad
          - COALESCE(r.refund_amount, 0) * o.fx_to_cad
          - (oi.quantity - COALESCE(r.returned_qty, 0)) * p.unit_cost_cad, 2) AS gross_profit_cad,
    r.return_reason,
    r.order_item_id IS NOT NULL                                           AS is_returned
FROM staging.order_items oi
JOIN staging.orders   o USING (order_id)
JOIN staging.products p USING (sku)
LEFT JOIN ret r USING (order_item_id);
ALTER TABLE analytics.fct_order_items ADD PRIMARY KEY (order_item_id);

-- ---------------------------------------------------------------------
-- fct_orders : one row per order
-- ---------------------------------------------------------------------
CREATE TABLE analytics.fct_orders AS
WITH lines AS (
    SELECT order_id,
           SUM(quantity)    AS units,
           SUM(gross_cad)   AS gross_cad,
           SUM(discount_cad) AS discount_cad,
           SUM(net_cad)     AS net_cad,
           SUM(cogs_cad)    AS cogs_cad,
           SUM(refund_cad)  AS refund_cad,
           SUM(gross_profit_cad) AS gross_profit_cad,
           BOOL_OR(is_returned) AS has_return
    FROM analytics.fct_order_items
    GROUP BY order_id
),
base AS (
    SELECT
        o.order_id,
        o.customer_id,
        o.order_ts,
        o.order_date,
        DATE_TRUNC('month', o.order_date)::DATE                           AS order_month,
        o.order_status,
        o.order_status <> 'Cancelled'                                     AS is_sale,
        o.device,
        o.currency,
        o.fx_to_cad,
        o.discount_code,
        CASE WHEN o.subtotal > 0 THEN ROUND(o.discount_total / o.subtotal, 3) ELSE 0 END AS discount_pct,
        l.units,
        l.gross_cad,
        l.discount_cad,
        l.net_cad,
        ROUND(o.shipping_fee * o.fx_to_cad, 2)                            AS shipping_cad,
        l.cogs_cad,
        l.refund_cad,
        l.net_cad - l.refund_cad                                          AS net_after_returns_cad,
        l.gross_profit_cad,
        l.has_return,
        o.carrier,
        o.ship_country,
        o.ship_region,
        CASE WHEN o.ship_region IN ('BC','AB','SK','MB')                THEN 'Western Canada'
             WHEN o.ship_region IN ('ON','QC')                          THEN 'Central Canada'
             WHEN o.ship_country = 'CA'                                 THEN 'Atlantic & North'
             ELSE 'United States' END                                     AS region_group,
        o.ship_date,
        o.delivered_date,
        o.delivered_date - o.order_date                                   AS delivery_days
    FROM staging.orders o
    JOIN lines l USING (order_id)
)
SELECT
    b.*,
    CASE WHEN b.discount_pct = 0     THEN '0% (full price)'
         WHEN b.discount_pct < 0.15  THEN '1-14%'
         WHEN b.discount_pct < 0.30  THEN '15-29%'
         ELSE '30%+' END                                                  AS discount_band,
    b.delivery_days >= 9                                                  AS is_delayed,
    -- sequence of completed purchases per customer (cancelled orders get NULL)
    CASE WHEN b.is_sale THEN
        ROW_NUMBER() OVER (PARTITION BY b.customer_id, b.is_sale ORDER BY b.order_ts, b.order_id)
    END                                                                   AS customer_order_number
FROM base b;

ALTER TABLE analytics.fct_orders ADD PRIMARY KEY (order_id);
ALTER TABLE analytics.fct_orders ADD COLUMN is_first_order BOOLEAN;
UPDATE analytics.fct_orders SET is_first_order = (customer_order_number = 1);
CREATE INDEX ON analytics.fct_orders (customer_id, order_ts);

-- ---------------------------------------------------------------------
-- dim_customers : one row per real (canonical, non-test) customer
-- ---------------------------------------------------------------------
CREATE TABLE analytics.dim_customers AS
WITH first_order AS (
    SELECT customer_id, order_date AS first_order_date, order_month AS cohort_month,
           discount_pct AS first_order_discount_pct, discount_band AS first_order_discount_band,
           discount_code AS first_order_code, net_cad AS first_order_net_cad,
           is_delayed AS first_order_delayed
    FROM analytics.fct_orders
    WHERE customer_order_number = 1
),
lifetime AS (
    SELECT customer_id,
           COUNT(*)                                    AS lifetime_orders,
           SUM(net_after_returns_cad)                  AS lifetime_net_cad,
           SUM(gross_profit_cad)                       AS lifetime_gross_profit_cad,
           MAX(order_date)                             AS last_order_date,
           BOOL_OR(is_delayed)                         AS ever_delayed
    FROM analytics.fct_orders
    WHERE is_sale
    GROUP BY customer_id
)
SELECT
    c.customer_id,
    c.first_name, c.last_name, c.email,
    c.signup_date,
    c.country, c.province_state, c.city,
    c.birth_year,
    CASE WHEN c.birth_year IS NULL          THEN 'Unknown'
         WHEN 2025 - c.birth_year < 25      THEN '18-24'
         WHEN 2025 - c.birth_year < 35      THEN '25-34'
         WHEN 2025 - c.birth_year < 45      THEN '35-44'
         WHEN 2025 - c.birth_year < 55      THEN '45-54'
         ELSE '55+' END                                     AS age_band,
    c.acquisition_channel,
    c.marketing_opt_in,
    f.first_order_date, f.cohort_month,
    f.first_order_code, f.first_order_discount_pct, f.first_order_discount_band,
    f.first_order_net_cad, f.first_order_delayed,
    COALESCE(l.lifetime_orders, 0)                          AS lifetime_orders,
    COALESCE(l.lifetime_net_cad, 0)                         AS lifetime_net_cad,
    COALESCE(l.lifetime_gross_profit_cad, 0)                AS lifetime_gross_profit_cad,
    l.last_order_date,
    COALESCE(l.ever_delayed, FALSE)                         AS ever_delayed,
    f.customer_id IS NOT NULL                               AS is_buyer,
    COALESCE(l.lifetime_orders, 0) > 1                      AS is_repeat_buyer,
    d.merged_accounts                                       AS merged_duplicate_accounts
FROM staging.customers c
JOIN staging.customer_id_map m ON m.customer_id = c.customer_id
                              AND m.canonical_customer_id = c.customer_id
LEFT JOIN first_order f ON f.customer_id = c.customer_id
LEFT JOIN lifetime    l ON l.customer_id = c.customer_id
LEFT JOIN (SELECT canonical_customer_id, COUNT(*) - 1 AS merged_accounts
           FROM staging.customer_id_map GROUP BY 1) d ON d.canonical_customer_id = c.customer_id
WHERE NOT c.is_test_account;
ALTER TABLE analytics.dim_customers ADD PRIMARY KEY (customer_id);

-- ---------------------------------------------------------------------
-- fct_returns
-- ---------------------------------------------------------------------
CREATE TABLE analytics.fct_returns AS
SELECT r.return_id, r.order_id, r.order_item_id, oi.sku, oi.category,
       o.order_date, o.delivered_date, r.return_date,
       r.return_date - o.delivered_date                     AS days_to_return,
       r.quantity_returned, r.reason,
       ROUND(COALESCE(r.refund_amount, 0) * o.fx_to_cad, 2) AS refund_cad,
       r.return_status
FROM staging.returns r
JOIN analytics.fct_order_items oi USING (order_item_id)
JOIN analytics.fct_orders o ON o.order_id = r.order_id;

-- ---------------------------------------------------------------------
-- fct_marketing_daily
-- ---------------------------------------------------------------------
CREATE TABLE analytics.fct_marketing_daily AS
SELECT spend_date, channel, spend AS spend_cad, impressions, clicks,
       ROUND(clicks::NUMERIC / NULLIF(impressions, 0), 4) AS ctr,
       is_imputed
FROM staging.marketing_spend;

-- =====================================================================
-- Reporting tables (feed the charts and the README)
-- =====================================================================

-- Monthly business KPIs
CREATE TABLE analytics.rpt_monthly_kpis AS
SELECT
    order_month                                               AS month,
    COUNT(*)                                                  AS orders,
    COUNT(DISTINCT customer_id)                               AS active_customers,
    COUNT(*) FILTER (WHERE is_first_order)                    AS new_customers,
    SUM(net_cad)                                              AS net_revenue_cad,
    SUM(net_cad) FILTER (WHERE NOT is_first_order)            AS returning_revenue_cad,
    ROUND(AVG(net_cad), 2)                                    AS aov_cad,
    ROUND(SUM(units)::NUMERIC / COUNT(*), 2)                  AS units_per_order,
    ROUND(SUM(gross_cad) / NULLIF(SUM(units), 0), 2)          AS avg_unit_price_cad,
    ROUND(SUM(discount_cad) / NULLIF(SUM(gross_cad), 0), 3)   AS discount_rate,
    ROUND(SUM(refund_cad) / NULLIF(SUM(net_cad), 0), 3)       AS refund_rate,
    ROUND(1 - SUM(cogs_cad) / NULLIF(SUM(net_cad), 0), 3)     AS gross_margin_pct
FROM analytics.fct_orders
WHERE is_sale
GROUP BY order_month;

-- Monthly cohort retention: share of each first-purchase cohort that
-- bought again N months later
CREATE TABLE analytics.rpt_cohort_retention AS
WITH activity AS (
    SELECT DISTINCT c.cohort_month, o.customer_id,
           (EXTRACT(YEAR FROM AGE(o.order_month, c.cohort_month)) * 12
            + EXTRACT(MONTH FROM AGE(o.order_month, c.cohort_month)))::INT AS month_number
    FROM analytics.fct_orders o
    JOIN analytics.dim_customers c USING (customer_id)
    WHERE o.is_sale
),
sizes AS (
    SELECT cohort_month, COUNT(*) AS cohort_size
    FROM analytics.dim_customers WHERE is_buyer GROUP BY cohort_month
)
SELECT a.cohort_month, a.month_number, s.cohort_size,
       COUNT(*)                                   AS active_customers,
       ROUND(COUNT(*)::NUMERIC / s.cohort_size, 4) AS retention_rate
FROM activity a JOIN sizes s USING (cohort_month)
GROUP BY a.cohort_month, a.month_number, s.cohort_size;

-- Monthly marketing efficiency: spend vs. customers acquired per channel
CREATE TABLE analytics.rpt_marketing_monthly AS
WITH spend AS (
    SELECT DATE_TRUNC('month', spend_date)::DATE AS month, channel,
           SUM(spend_cad) AS spend_cad, SUM(clicks) AS clicks, SUM(impressions) AS impressions
    FROM analytics.fct_marketing_daily
    GROUP BY 1, 2
),
acq AS (
    SELECT cohort_month AS month, acquisition_channel AS channel, COUNT(*) AS new_customers,
           SUM(first_order_net_cad) AS first_order_revenue_cad
    FROM analytics.dim_customers
    WHERE is_buyer
    GROUP BY 1, 2
)
SELECT COALESCE(s.month, a.month) AS month,
       COALESCE(s.channel, a.channel) AS channel,
       COALESCE(s.spend_cad, 0) AS spend_cad,
       s.clicks, s.impressions,
       COALESCE(a.new_customers, 0) AS new_customers,
       a.first_order_revenue_cad,
       ROUND(s.spend_cad / NULLIF(a.new_customers, 0), 2) AS cac_cad
FROM spend s
FULL JOIN acq a ON a.month = s.month AND a.channel = s.channel;

-- Row counts of the finished model
SELECT 'dim_customers' AS table_name, COUNT(*) AS row_count FROM analytics.dim_customers
UNION ALL SELECT 'dim_products',        COUNT(*) FROM analytics.dim_products
UNION ALL SELECT 'fct_orders',          COUNT(*) FROM analytics.fct_orders
UNION ALL SELECT 'fct_order_items',     COUNT(*) FROM analytics.fct_order_items
UNION ALL SELECT 'fct_returns',         COUNT(*) FROM analytics.fct_returns
UNION ALL SELECT 'fct_marketing_daily', COUNT(*) FROM analytics.fct_marketing_daily;
