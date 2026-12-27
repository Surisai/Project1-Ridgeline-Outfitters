-- =====================================================================
-- 03_profile_raw.sql
-- Data-quality audit of the raw extracts, run BEFORE cleaning.
-- Each query returns one row per issue: (table, check, rows affected).
-- The results drive every rule in 04_clean.sql.
-- =====================================================================

WITH checks AS (

    -- ---------------- customers ----------------
    SELECT 'customers' AS tbl, 'email missing' AS check_name,
           COUNT(*) FILTER (WHERE NULLIF(TRIM(email), '') IS NULL) AS rows_affected
    FROM raw.customers
    UNION ALL
    SELECT 'customers', 'email has leading/trailing spaces or capitals',
           COUNT(*) FILTER (WHERE email <> LOWER(TRIM(email)))
    FROM raw.customers
    UNION ALL
    SELECT 'customers', 'duplicate accounts (same email, different id)',
           COALESCE(SUM(n - 1), 0)
    FROM (SELECT LOWER(TRIM(email)) AS e, COUNT(*) AS n
          FROM raw.customers WHERE NULLIF(TRIM(email), '') IS NOT NULL
          GROUP BY 1 HAVING COUNT(*) > 1) d
    UNION ALL
    SELECT 'customers', 'signup_date in MM/DD/YYYY format',
           COUNT(*) FILTER (WHERE signup_date ~ '^\d{2}/\d{2}/\d{4}$')
    FROM raw.customers
    UNION ALL
    SELECT 'customers', 'country not an ISO code',
           COUNT(*) FILTER (WHERE country NOT IN ('CA', 'US'))
    FROM raw.customers
    UNION ALL
    SELECT 'customers', 'province_state not a 2-letter code',
           COUNT(*) FILTER (WHERE province_state !~ '^[A-Z]{2}$')
    FROM raw.customers
    UNION ALL
    SELECT 'customers', 'birth_year implausible (<1925 or >2009)',
           COUNT(*) FILTER (WHERE birth_year::INT < 1925 OR birth_year::INT > 2009)
    FROM raw.customers
    UNION ALL
    SELECT 'customers', 'QA / test accounts',
           COUNT(*) FILTER (WHERE email ILIKE '%@test.ridgelineoutfitters.com'
                            OR (first_name = 'Test' AND last_name ~ '^User\d+$'))
    FROM raw.customers

    -- ---------------- products ----------------
    UNION ALL
    SELECT 'products', 'category casing / whitespace inconsistent',
           COUNT(*) FILTER (WHERE category <> INITCAP(LOWER(TRIM(category))))
    FROM raw.products
    UNION ALL
    SELECT 'products', 'product_name has leading/trailing spaces',
           COUNT(*) FILTER (WHERE product_name <> TRIM(product_name))
    FROM raw.products

    -- ---------------- orders ----------------
    UNION ALL
    SELECT 'orders', 'exact duplicate rows',
           COUNT(*) - COUNT(DISTINCT order_id)
    FROM raw.orders
    UNION ALL
    SELECT 'orders', 'currency label non-standard or missing',
           COUNT(*) FILTER (WHERE currency IS NULL OR currency NOT IN ('CAD', 'USD'))
    FROM raw.orders
    UNION ALL
    SELECT 'orders', 'test orders (total <= $0.01)',
           COUNT(*) FILTER (WHERE order_total::NUMERIC <= 0.01)
    FROM raw.orders
    UNION ALL
    SELECT 'orders', 'delivered but no delivered_date',
           COUNT(*) FILTER (WHERE order_status = 'Delivered' AND delivered_date IS NULL
                            AND order_total::NUMERIC > 0.01)
    FROM raw.orders
    UNION ALL
    SELECT 'orders', 'device missing',
           COUNT(*) FILTER (WHERE device IS NULL)
    FROM raw.orders
    UNION ALL
    SELECT 'orders', 'customer_id not found in customers',
           COUNT(*) FILTER (WHERE c.customer_id IS NULL)
    FROM raw.orders o LEFT JOIN raw.customers c USING (customer_id)

    -- ---------------- order_items ----------------
    UNION ALL
    SELECT 'order_items', 'negative quantity',
           COUNT(*) FILTER (WHERE quantity::INT < 0)
    FROM raw.order_items
    UNION ALL
    SELECT 'order_items', 'unit_price > 20x list price (cents keyed as dollars)',
           COUNT(*) FILTER (WHERE oi.unit_price::NUMERIC > 20 * p.list_price_cad::NUMERIC)
    FROM raw.order_items oi JOIN raw.products p USING (sku)
    UNION ALL
    SELECT 'order_items', 'discount_amount missing',
           COUNT(*) FILTER (WHERE discount_amount IS NULL)
    FROM raw.order_items

    -- ---------------- returns ----------------
    UNION ALL
    SELECT 'returns', 'orphan (no matching order line)',
           COUNT(*) FILTER (WHERE oi.order_item_id IS NULL)
    FROM raw.returns r
    LEFT JOIN raw.order_items oi
           ON oi.order_id = r.order_id AND oi.line_number = r.line_number
    UNION ALL
    SELECT 'returns', 'return_date before order date (placeholder 1970-01-01)',
           COUNT(*) FILTER (WHERE r.return_date::DATE < o.order_ts::DATE)
    FROM raw.returns r JOIN (SELECT DISTINCT order_id, order_ts FROM raw.orders) o USING (order_id)
    UNION ALL
    SELECT 'returns', 'reason label inconsistent (UPPER_SNAKE)',
           COUNT(*) FILTER (WHERE reason ~ '^[A-Z_]+$')
    FROM raw.returns

    -- ---------------- marketing_spend ----------------
    UNION ALL
    SELECT 'marketing_spend', 'channel label non-standard',
           COUNT(*) FILTER (WHERE channel NOT IN ('Paid Search', 'Paid Social', 'Affiliate', 'Email'))
    FROM raw.marketing_spend
    UNION ALL
    SELECT 'marketing_spend', 'missing channel-days in the date range',
           (SELECT COUNT(*) FROM generate_series('2022-01-01'::DATE, '2025-12-31'::DATE, '1 day') d)
             * 4 - COUNT(*)
    FROM raw.marketing_spend
)
SELECT tbl AS "table", check_name AS "check", rows_affected
FROM checks
ORDER BY tbl, rows_affected DESC;
