-- =====================================================================
-- 06_analysis.sql
-- Business questions answered against the analytics schema.
-- Each block is self-contained and can be run on its own.
-- Revenue = net merchandise revenue in CAD (after discounts, before
-- returns, shipping and tax) unless stated otherwise.
-- =====================================================================


-- ---------------------------------------------------------------------
-- Q1. How has the business grown year over year?
-- ---------------------------------------------------------------------
WITH yearly AS (
    SELECT EXTRACT(YEAR FROM order_date)::INT         AS year,
           COUNT(*)                                   AS orders,
           COUNT(DISTINCT customer_id)                AS active_customers,
           COUNT(*) FILTER (WHERE is_first_order)     AS new_customers,
           SUM(net_cad)                               AS net_revenue,
           SUM(net_after_returns_cad)                 AS net_after_returns,
           SUM(gross_profit_cad)                      AS gross_profit
    FROM analytics.fct_orders
    WHERE is_sale
    GROUP BY 1
)
SELECT year, orders, active_customers, new_customers,
       ROUND(net_revenue)                                              AS net_revenue_cad,
       ROUND(net_revenue / orders, 2)                                  AS aov_cad,
       ROUND(100 * (net_revenue / LAG(net_revenue) OVER (ORDER BY year) - 1), 1) AS revenue_yoy_pct,
       ROUND(100 * (new_customers::NUMERIC / LAG(new_customers) OVER (ORDER BY year) - 1), 1) AS new_cust_yoy_pct,
       ROUND(100 * gross_profit / net_after_returns, 1)                AS gross_margin_after_returns_pct
FROM yearly
ORDER BY year;


-- ---------------------------------------------------------------------
-- Q2. How seasonal is demand? Monthly seasonality index (1.00 = average)
-- ---------------------------------------------------------------------
SELECT TO_CHAR(month, 'Mon')                                          AS month,
       ROUND(AVG(net_revenue_cad) / AVG(AVG(net_revenue_cad)) OVER (), 2) AS seasonality_index,
       ROUND(AVG(net_revenue_cad))                                     AS avg_monthly_revenue_cad
FROM analytics.rpt_monthly_kpis
GROUP BY EXTRACT(MONTH FROM month), TO_CHAR(month, 'Mon')
ORDER BY EXTRACT(MONTH FROM month);


-- ---------------------------------------------------------------------
-- Q3. How big is Black Friday / Cyber Monday (Fri-Mon) each year?
-- ---------------------------------------------------------------------
WITH bf AS (   -- Black Friday = the day after the 4th Thursday of November
    SELECT y AS year,
           (DATE_TRUNC('month', MAKE_DATE(y, 11, 1))
             + ((4 - EXTRACT(DOW FROM MAKE_DATE(y, 11, 1))::INT + 7) % 7) * INTERVAL '1 day'
             + INTERVAL '22 days')::DATE AS black_friday
    FROM generate_series(2022, 2025) y
)
SELECT bf.year, bf.black_friday,
       ROUND(SUM(o.net_cad) FILTER (WHERE o.order_date BETWEEN bf.black_friday AND bf.black_friday + 3)) AS bfcm_revenue_cad,
       ROUND(100 * SUM(o.net_cad) FILTER (WHERE o.order_date BETWEEN bf.black_friday AND bf.black_friday + 3)
             / SUM(o.net_cad), 1)                                                         AS pct_of_annual_revenue,
       ROUND(AVG(o.discount_pct) FILTER (WHERE o.order_date BETWEEN bf.black_friday AND bf.black_friday + 3) * 100, 1)
                                                                                          AS avg_discount_pct
FROM bf
JOIN analytics.fct_orders o ON EXTRACT(YEAR FROM o.order_date) = bf.year AND o.is_sale
GROUP BY bf.year, bf.black_friday
ORDER BY bf.year;


-- ---------------------------------------------------------------------
-- Q4. When does each category sell? Share of category revenue by quarter
-- ---------------------------------------------------------------------
SELECT category,
       ROUND(100 * SUM(net_cad) FILTER (WHERE EXTRACT(QUARTER FROM order_date) = 1) / SUM(net_cad), 1) AS q1_pct,
       ROUND(100 * SUM(net_cad) FILTER (WHERE EXTRACT(QUARTER FROM order_date) = 2) / SUM(net_cad), 1) AS q2_pct,
       ROUND(100 * SUM(net_cad) FILTER (WHERE EXTRACT(QUARTER FROM order_date) = 3) / SUM(net_cad), 1) AS q3_pct,
       ROUND(100 * SUM(net_cad) FILTER (WHERE EXTRACT(QUARTER FROM order_date) = 4) / SUM(net_cad), 1) AS q4_pct,
       ROUND(SUM(net_cad))                                                                         AS total_net_cad
FROM analytics.fct_order_items
WHERE is_sale
GROUP BY category
ORDER BY total_net_cad DESC;


-- ---------------------------------------------------------------------
-- Q5. Where is growth coming from? New vs returning customer revenue
-- ---------------------------------------------------------------------
SELECT EXTRACT(YEAR FROM order_date)::INT AS year,
       ROUND(SUM(net_cad) FILTER (WHERE is_first_order))     AS new_customer_revenue,
       ROUND(SUM(net_cad) FILTER (WHERE NOT is_first_order)) AS returning_customer_revenue,
       ROUND(100 * SUM(net_cad) FILTER (WHERE NOT is_first_order) / SUM(net_cad), 1) AS returning_share_pct
FROM analytics.fct_orders
WHERE is_sale
GROUP BY 1
ORDER BY 1;


-- ---------------------------------------------------------------------
-- Q6. Are newer cohorts as loyal? 12-month repeat rate by quarterly cohort
--     (only cohorts with a full 12 months of history)
-- ---------------------------------------------------------------------
WITH cust AS (
    SELECT c.customer_id,
           DATE_TRUNC('quarter', c.first_order_date)::DATE AS cohort_quarter,
           EXISTS (SELECT 1 FROM analytics.fct_orders o
                   WHERE o.customer_id = c.customer_id AND o.is_sale
                     AND o.customer_order_number > 1
                     AND o.order_date <= c.first_order_date + 365) AS repeat_12m
    FROM analytics.dim_customers c
    WHERE c.is_buyer AND c.first_order_date <= DATE '2024-12-31'
)
SELECT TO_CHAR(cohort_quarter, 'YYYY-"Q"Q') AS cohort,
       COUNT(*)                            AS customers,
       ROUND(100 * AVG(repeat_12m::INT), 1) AS repeat_within_12m_pct
FROM cust
GROUP BY cohort_quarter
ORDER BY cohort_quarter;


-- ---------------------------------------------------------------------
-- Q7. THE DISCOUNT TRAP: does the first-order discount predict loyalty?
--     12-month repeat rate and 12-month value per customer
-- ---------------------------------------------------------------------
WITH cust AS (
    SELECT c.customer_id, c.first_order_discount_band, c.first_order_date
    FROM analytics.dim_customers c
    WHERE c.is_buyer AND c.first_order_date <= DATE '2024-12-31'
),
value_12m AS (
    SELECT cu.customer_id, cu.first_order_discount_band,
           COUNT(*) FILTER (WHERE o.customer_order_number > 1)               AS repeat_orders,
           SUM(o.net_after_returns_cad)                                       AS net_12m,
           SUM(o.gross_profit_cad)                                            AS gross_profit_12m
    FROM cust cu
    JOIN analytics.fct_orders o
      ON o.customer_id = cu.customer_id AND o.is_sale
     AND o.order_date <= cu.first_order_date + 365
    GROUP BY 1, 2
)
SELECT first_order_discount_band,
       COUNT(*)                                             AS customers,
       ROUND(100 * AVG((repeat_orders > 0)::INT), 1)        AS repeat_within_12m_pct,
       ROUND(AVG(net_12m), 2)                               AS avg_12m_net_revenue_cad,
       ROUND(AVG(gross_profit_12m), 2)                      AS avg_12m_gross_profit_cad
FROM value_12m
GROUP BY first_order_discount_band
ORDER BY first_order_discount_band;

-- Q7b. Which acquisition channels lean on deep discounts?
SELECT acquisition_channel,
       COUNT(*)                                                                   AS new_customers,
       ROUND(100 * AVG((first_order_discount_band = '30%+')::INT), 1)             AS pct_acquired_at_30_plus,
       ROUND(100 * AVG(is_repeat_buyer::INT), 1)                                  AS pct_repeat_ever
FROM analytics.dim_customers
WHERE is_buyer
GROUP BY acquisition_channel
ORDER BY pct_acquired_at_30_plus DESC;


-- ---------------------------------------------------------------------
-- Q8. Is paid acquisition getting more expensive? CAC by channel and year
-- ---------------------------------------------------------------------
SELECT channel,
       EXTRACT(YEAR FROM month)::INT                          AS year,
       ROUND(SUM(spend_cad))                                  AS spend_cad,
       SUM(new_customers)                                     AS new_customers,
       ROUND(SUM(spend_cad) / NULLIF(SUM(new_customers), 0), 2) AS cac_cad
FROM analytics.rpt_marketing_monthly
WHERE channel IN ('Paid Search', 'Paid Social', 'Affiliate')
GROUP BY channel, EXTRACT(YEAR FROM month)
ORDER BY channel, year;


-- ---------------------------------------------------------------------
-- Q9. Do paid channels pay back? 12-month gross profit per customer vs CAC
--     (2022-2024 cohorts)
-- ---------------------------------------------------------------------
WITH gp AS (
    SELECT c.acquisition_channel,
           c.customer_id,
           SUM(o.gross_profit_cad) AS gp_12m
    FROM analytics.dim_customers c
    JOIN analytics.fct_orders o
      ON o.customer_id = c.customer_id AND o.is_sale
     AND o.order_date <= c.first_order_date + 365
    WHERE c.is_buyer AND c.first_order_date BETWEEN DATE '2022-01-01' AND DATE '2024-12-31'
    GROUP BY 1, 2
),
cac AS (
    SELECT channel, SUM(spend_cad) / NULLIF(SUM(new_customers), 0) AS cac
    FROM analytics.rpt_marketing_monthly
    WHERE month BETWEEN DATE '2022-01-01' AND DATE '2024-12-01'
      AND channel IN ('Paid Search', 'Paid Social', 'Affiliate')
    GROUP BY channel
)
SELECT g.acquisition_channel,
       COUNT(*)                                   AS customers,
       ROUND(AVG(g.gp_12m), 2)                    AS avg_12m_gross_profit_cad,
       ROUND(c.cac, 2)                            AS cac_cad,
       ROUND(AVG(g.gp_12m) / NULLIF(c.cac, 0), 2) AS gp_to_cac_ratio
FROM gp g
LEFT JOIN cac c ON c.channel = g.acquisition_channel
GROUP BY g.acquisition_channel, c.cac
ORDER BY gp_to_cac_ratio DESC NULLS LAST;


-- ---------------------------------------------------------------------
-- Q10. Returns: rate by category, and products returned far above their
--      category norm (min. 300 units sold)
-- ---------------------------------------------------------------------
SELECT category,
       SUM(quantity)                                               AS units_sold,
       ROUND(100 * SUM(returned_qty)::NUMERIC / SUM(quantity), 1)  AS unit_return_rate_pct,
       ROUND(SUM(refund_cad))                                      AS refunds_cad
FROM analytics.fct_order_items
WHERE is_sale
GROUP BY category
ORDER BY unit_return_rate_pct DESC;

WITH prod AS (
    SELECT oi.sku, p.product_name, oi.category,
           SUM(oi.quantity)                                        AS units_sold,
           SUM(oi.returned_qty)::NUMERIC / SUM(oi.quantity)        AS return_rate
    FROM analytics.fct_order_items oi
    JOIN analytics.dim_products p USING (sku)
    WHERE oi.is_sale
    GROUP BY 1, 2, 3
),
cat AS (
    SELECT category, SUM(returned_qty)::NUMERIC / SUM(quantity) AS cat_rate
    FROM analytics.fct_order_items WHERE is_sale GROUP BY category
)
SELECT p.product_name, p.category, p.units_sold,
       ROUND(100 * p.return_rate, 1)          AS return_rate_pct,
       ROUND(100 * c.cat_rate, 1)             AS category_rate_pct,
       ROUND(p.return_rate / c.cat_rate, 1)   AS times_category_rate
FROM prod p JOIN cat c USING (category)
WHERE p.units_sold >= 300
ORDER BY times_category_rate DESC
LIMIT 10;

-- Q10b. Why is the Cirque jacket coming back? Reasons, v1 vs v2
SELECT CASE WHEN p.product_name LIKE '% v2' THEN 'Cirque v2 (Aug 2025)' ELSE 'Cirque v1 (Sep 2024)' END AS version,
       r.reason,
       COUNT(*)                                                     AS returns,
       ROUND(100.0 * COUNT(*) / SUM(COUNT(*)) OVER (PARTITION BY p.product_name LIKE '% v2'), 1) AS pct_of_version_returns
FROM analytics.fct_returns r
JOIN analytics.dim_products p USING (sku)
WHERE p.product_name LIKE 'Ridgeline Cirque%Insulated Jacket%'
GROUP BY 1, 2, p.product_name LIKE '% v2'
ORDER BY 1, returns DESC;


-- ---------------------------------------------------------------------
-- Q11. Carrier performance: average delivery days, Western Canada,
--      by carrier and quarter
-- ---------------------------------------------------------------------
SELECT TO_CHAR(DATE_TRUNC('quarter', order_date), 'YYYY-"Q"Q') AS quarter,
       ROUND(AVG(delivery_days) FILTER (WHERE carrier = 'Maple Freight'), 1)    AS maple_freight,
       ROUND(AVG(delivery_days) FILTER (WHERE carrier = 'NorthStar Parcel'), 1) AS northstar_parcel,
       ROUND(AVG(delivery_days) FILTER (WHERE carrier = 'SwiftShip'), 1)        AS swiftship,
       ROUND(100 * AVG(is_delayed::INT) FILTER (WHERE carrier = 'Maple Freight'), 1) AS maple_pct_9plus_days
FROM analytics.fct_orders
WHERE is_sale AND region_group = 'Western Canada' AND delivery_days IS NOT NULL
GROUP BY DATE_TRUNC('quarter', order_date)
ORDER BY DATE_TRUNC('quarter', order_date);

-- Q11b. Did the delays cost us customers?
--       Carriers are assigned at the warehouse, not chosen by the customer,
--       so comparing carriers in the same region and window is a fair
--       natural experiment. Take each customer's first Western-Canada order
--       in the incident window (14 Oct 2024 - 31 Jan 2025) and check whether
--       they ordered again within 180 days. Same window a year earlier = control.
WITH windows AS (
    SELECT 'Incident (Oct 2024-Jan 2025)' AS period, DATE '2024-10-14' AS d0, DATE '2025-01-31' AS d1
    UNION ALL SELECT 'Prior year (Oct 2023-Jan 2024)', DATE '2023-10-14', DATE '2024-01-31'
),
first_in_window AS (
    SELECT DISTINCT ON (w.period, o.customer_id)
           w.period, o.customer_id, o.order_date, o.carrier, o.delivery_days
    FROM windows w
    JOIN analytics.fct_orders o
      ON o.order_date BETWEEN w.d0 AND w.d1
     AND o.is_sale AND o.region_group = 'Western Canada'
    ORDER BY w.period, o.customer_id, o.order_date
)
SELECT f.period,
       CASE WHEN f.carrier = 'Maple Freight' THEN 'Maple Freight' ELSE 'Other carriers' END AS carrier_group,
       COUNT(*)                                                         AS customers,
       ROUND(AVG(f.delivery_days), 1)                                   AS avg_delivery_days,
       ROUND(100 * AVG((EXISTS (
           SELECT 1 FROM analytics.fct_orders o
           WHERE o.customer_id = f.customer_id AND o.is_sale
             AND o.order_date > f.order_date AND o.order_date <= f.order_date + 180))::INT), 1)
                                                                        AS reordered_within_180d_pct
FROM first_in_window f
GROUP BY 1, 2
ORDER BY 1 DESC, 2;


-- ---------------------------------------------------------------------
-- Q12. The 1 March 2024 price increase: before vs after
--      (same 3-month window one year earlier as a seasonal control)
-- ---------------------------------------------------------------------
WITH windows AS (
    SELECT 'Mar-May 2023 (control)' AS period, DATE '2023-03-01' AS d0, DATE '2023-05-31' AS d1
    UNION ALL SELECT 'Mar-May 2024 (after increase)', DATE '2024-03-01', DATE '2024-05-31'
    UNION ALL SELECT 'Dec 2023-Feb 2024 (before)',   DATE '2023-12-01', DATE '2024-02-29'
)
SELECT w.period,
       COUNT(*)                                                       AS orders,
       ROUND(COUNT(*)::NUMERIC / (w.d1 - w.d0 + 1), 1)                AS orders_per_day,
       ROUND(SUM(o.gross_cad) / SUM(o.units), 2)                      AS avg_unit_price_cad,
       ROUND(AVG(o.net_cad), 2)                                       AS aov_cad,
       ROUND(SUM(o.net_cad))                                          AS net_revenue_cad
FROM windows w
JOIN analytics.fct_orders o ON o.order_date BETWEEN w.d0 AND w.d1 AND o.is_sale
GROUP BY w.period, w.d0, w.d1
ORDER BY w.d0;


-- ---------------------------------------------------------------------
-- Q13. House brand vs third-party brands: margin after returns
-- ---------------------------------------------------------------------
SELECT CASE WHEN is_house_brand THEN 'Ridgeline (house brand)' ELSE 'Third-party brands' END AS brand_type,
       ROUND(SUM(net_cad))                                                  AS net_revenue_cad,
       ROUND(100 * SUM(net_cad) / SUM(SUM(net_cad)) OVER (), 1)             AS revenue_share_pct,
       ROUND(100 * SUM(gross_profit_cad) / NULLIF(SUM(net_cad) - SUM(refund_cad), 0), 1) AS gross_margin_after_returns_pct
FROM analytics.fct_order_items
WHERE is_sale
GROUP BY is_house_brand;
