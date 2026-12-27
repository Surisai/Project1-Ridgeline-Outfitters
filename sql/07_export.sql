-- =====================================================================
-- 07_export.sql
-- Export the analytics layer to data/clean/ for the Python EDA.
-- Customer names and emails are deliberately left out of the export.
-- Run from the repository root:  psql -d ridgeline -f sql/07_export.sql
-- =====================================================================

\copy (SELECT customer_id, signup_date, country, province_state, city, age_band, acquisition_channel, marketing_opt_in, first_order_date, cohort_month, first_order_code, first_order_discount_pct, first_order_discount_band, first_order_net_cad, first_order_delayed, lifetime_orders, lifetime_net_cad, lifetime_gross_profit_cad, last_order_date, ever_delayed, is_buyer, is_repeat_buyer, merged_duplicate_accounts FROM analytics.dim_customers ORDER BY customer_id) TO 'data/clean/dim_customers.csv' WITH (FORMAT csv, HEADER true)
\copy (SELECT * FROM analytics.dim_products ORDER BY sku)                     TO 'data/clean/dim_products.csv'         WITH (FORMAT csv, HEADER true)
\copy (SELECT * FROM analytics.fct_orders ORDER BY order_ts)                  TO 'data/clean/fct_orders.csv'           WITH (FORMAT csv, HEADER true)
\copy (SELECT * FROM analytics.fct_order_items ORDER BY order_item_id)        TO 'data/clean/fct_order_items.csv'      WITH (FORMAT csv, HEADER true)
\copy (SELECT * FROM analytics.fct_returns ORDER BY return_id)                TO 'data/clean/fct_returns.csv'          WITH (FORMAT csv, HEADER true)
\copy (SELECT * FROM analytics.fct_marketing_daily ORDER BY spend_date, channel) TO 'data/clean/fct_marketing_daily.csv' WITH (FORMAT csv, HEADER true)
\copy (SELECT * FROM analytics.rpt_monthly_kpis ORDER BY month)               TO 'data/clean/rpt_monthly_kpis.csv'     WITH (FORMAT csv, HEADER true)
\copy (SELECT * FROM analytics.rpt_cohort_retention ORDER BY cohort_month, month_number) TO 'data/clean/rpt_cohort_retention.csv' WITH (FORMAT csv, HEADER true)
\copy (SELECT * FROM analytics.rpt_marketing_monthly ORDER BY month, channel) TO 'data/clean/rpt_marketing_monthly.csv' WITH (FORMAT csv, HEADER true)
