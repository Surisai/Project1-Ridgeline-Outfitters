-- =====================================================================
-- 02_load_raw.sql
-- Load the CSV extracts. Run with psql from the repository root:
--     psql -d ridgeline -f sql/02_load_raw.sql
-- (\copy reads files on the client, so no superuser rights are needed.)
-- =====================================================================

TRUNCATE raw.customers, raw.products, raw.orders, raw.order_items,
         raw.returns, raw.marketing_spend, raw.fx_rates;

\copy raw.customers       FROM 'data/raw/customers.csv'       WITH (FORMAT csv, HEADER true)
\copy raw.products        FROM 'data/raw/products.csv'        WITH (FORMAT csv, HEADER true)
\copy raw.orders          FROM 'data/raw/orders.csv'          WITH (FORMAT csv, HEADER true)
\copy raw.order_items     FROM 'data/raw/order_items.csv'     WITH (FORMAT csv, HEADER true)
\copy raw.returns         FROM 'data/raw/returns.csv'         WITH (FORMAT csv, HEADER true)
\copy raw.marketing_spend FROM 'data/raw/marketing_spend.csv' WITH (FORMAT csv, HEADER true)
\copy raw.fx_rates        FROM 'data/raw/fx_rates.csv'        WITH (FORMAT csv, HEADER true)

SELECT 'customers' AS table_name, COUNT(*) AS row_count FROM raw.customers
UNION ALL SELECT 'products',        COUNT(*) FROM raw.products
UNION ALL SELECT 'orders',          COUNT(*) FROM raw.orders
UNION ALL SELECT 'order_items',     COUNT(*) FROM raw.order_items
UNION ALL SELECT 'returns',         COUNT(*) FROM raw.returns
UNION ALL SELECT 'marketing_spend', COUNT(*) FROM raw.marketing_spend
UNION ALL SELECT 'fx_rates',        COUNT(*) FROM raw.fx_rates;
