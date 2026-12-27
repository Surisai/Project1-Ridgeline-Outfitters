# Ridgeline Outfitters: E-commerce Growth & Customer Analytics

**An end-to-end analytics project: messy raw data → PostgreSQL cleaning and modeling → Python exploratory analysis → business recommendations.**

Ridgeline Outfitters is a fictional Canadian direct-to-consumer outdoor-gear retailer selling in Canada and the US. Revenue grew 77% in 2023 and then slowed to 6% by 2025. This project uses four years of order, customer, product, returns and marketing data (2022–2025) to work out why, and what to do about it.

> **Note:** the dataset is synthetic. I wrote [`scripts/generate_data.py`](scripts/generate_data.py) to simulate a realistic business with seasonality, customer heterogeneity, marketing dynamics and operational incidents. It also injects the kinds of data-quality problems found in real exports. All companies, brands, carriers and people are fictional.

![Monthly revenue](images/01_monthly_revenue.png)

---

## Key findings

| # | Finding | Evidence |
|---|---|---|
| 1 | **Growth has stalled because new-customer acquisition has stalled.** Repeat customers now generate 60% of revenue, but new customers fell for two years running. | Revenue +77% → +21% → +6%; new customers 12.2K (2023) → 11.1K (2025) |
| 2 | **Paid social is getting much less efficient.** Spend rose 3.9× since 2022; customers acquired rose only 1.8×. | Paid-social CAC $40 → $85 (annual) |
| 3 | **The discount trap.** Customers won with a 30%+ code are half as likely to buy again and earn a third of the gross profit of full-price buyers. Nearly half of paid-social customers arrive this way. | 12-month repeat rate 21% vs 43%; 12-month gross profit $74 vs $223 |
| 4 | **One product defect cost $226K in refunds.** The Cirque insulated jacket (Sep 2024) was returned 39% of the time, 72% of those as "too small". The v2 re-fit brought returns down to 9%. | 2.5× the outerwear return rate |
| 5 | **A carrier failure halved customer retention in Western Canada.** Maple Freight deliveries took 15 days instead of 7 for 3.5 months. Those customers reordered at half the rate of customers shipped by other carriers in the same weeks. | 180-day reorder rate 17% vs 35% |
| 6 | **The March 2024 price increase held.** Unit prices rose ~6% YoY and gross margin improved 4 points. Order growth stepped down at the same time, though it was already slowing. | Margin after returns 44.8% → 48.7% → 50.0% |

---

## Table of contents
1. [Business questions](#business-questions)
2. [Dataset](#dataset)
3. [Data cleaning (SQL)](#data-cleaning-sql)
4. [Data model (SQL)](#data-model-sql)
5. [Exploratory analysis & insights](#exploratory-analysis--insights)
6. [Recommendations](#recommendations)
7. [Limitations & next steps](#limitations--next-steps)
8. [How to run](#how-to-run)
9. [Repository structure](#repository-structure)

---

## Business questions

1. How fast is the business growing, and where is the growth coming from?
2. How seasonal is demand, and how important is Black Friday / Cyber Monday?
3. Are customers coming back, and are newer customers as loyal as older ones?
4. Do first-order discounts create loyal customers or one-time bargain hunters?
5. Which marketing channels acquire customers efficiently, and is that changing?
6. Which categories and products drive returns, and why?
7. Do delivery problems affect customer retention?
8. What happened after the March 2024 price increase?

---

## Dataset

Seven tables, about 320K rows of raw data, covering 1 January 2022 to 31 December 2025.

```mermaid
erDiagram
    CUSTOMERS ||--o{ ORDERS : places
    ORDERS ||--|{ ORDER_ITEMS : contains
    PRODUCTS ||--o{ ORDER_ITEMS : "sold as"
    ORDER_ITEMS ||--o| RETURNS : "may be returned"
    FX_RATES ||--o{ ORDERS : "converts USD"
    MARKETING_SPEND }o--o{ CUSTOMERS : "acquisition channel"
```

| Table | Raw rows | Grain | Key columns |
|---|---:|---|---|
| `customers` | 49,704 | one row per account | signup date, country, province/state, city, birth year, acquisition channel, marketing opt-in |
| `products` | 354 | one row per SKU | category, brand (house brand vs. 6 third-party brands), list price, unit cost, launch/discontinued dates |
| `orders` | 89,294 | one row per order | timestamp, device, currency, discount code, subtotal/discount/shipping/total, carrier, ship/delivery dates, status |
| `order_items` | 159,646 | one row per order line | SKU, quantity, unit price (in order currency), discount amount |
| `returns` | 15,179 | one row per returned line | return date, quantity, reason, refund amount, status |
| `marketing_spend` | 5,810 | one row per day per channel | spend (CAD), impressions, clicks for Paid Search, Paid Social, Affiliate and Email |
| `fx_rates` | 48 | one row per month | USD → CAD average rate |

**What makes the simulation realistic**

- **Demand** combines a growth curve with monthly seasonality, day-of-week effects, Black Friday / Cyber Monday and Boxing Week spikes, and sale windows.
- **Product mix** follows category-specific seasonality (outerwear in winter, camping in summer). Popularity within each category follows a long-tailed (Pareto) distribution, and new products ramp up after launch.
- **Each customer has their own repeat-purchase rate and churn date**, shaped by acquisition channel, first-order discount and delivery experience. Repeat orders are generated with a seasonality-weighted (thinned) Poisson process, and "deal seekers" concentrate their repeat orders in sale periods.
- **Marketing spend** is linked to the customers each channel acquires, through a cost per acquisition that changes over time.
- **Returns** depend on category, discount depth, country, delivery delays and product-level variation.

---

## Data cleaning (SQL)

The raw extracts are loaded as `TEXT` into a `raw` schema so nothing is silently coerced. [`03_profile_raw.sql`](sql/03_profile_raw.sql) then audits every table, and each issue it finds maps to a rule in [`04_clean.sql`](sql/04_clean.sql):

| Table | Issue found | Rows | Fix |
|---|---|---:|---|
| customers | Province/state written 5+ ways (`ON`, `Ontario`, `ontario`, ` on `, `Ont.`) | 14,427 | Normalise to a matching key, then join to a reference lookup |
| customers | Sign-up date in `MM/DD/YYYY` (legacy CRM migration) | 4,391 | Regex-detect the format and parse with `TO_DATE` |
| customers | Email with spaces or capitals | 2,136 | `LOWER(TRIM())` |
| customers | Country written as `Canada` / `USA` | 1,426 | Map to ISO codes |
| customers | **Duplicate accounts** (same person re-registered) | 821 | Keep the earliest sign-up; build a `customer_id_map` so their orders roll up to one customer |
| customers | Implausible birth year (1900, 2024) | 315 | Set to NULL |
| customers | QA test accounts (some with the email missing) | 25 | Flag and exclude |
| orders | Exact duplicate rows (ingestion retries) | 533 | `SELECT DISTINCT` |
| orders | Currency as `cad`, `CA$`, `US$` or blank | 9,017 | Standardise; blanks inferred from ship country (validated) |
| orders | Delivered but no delivery scan | 1,551 | Keep the order, flag it, and exclude it from delivery-time metrics |
| orders | Test orders ($0.01) | 140 | Exclude |
| order_items | Negative quantity (sign error) | 143 | `ABS()`, confirmed by reconciling against order subtotals |
| order_items | Price keyed in cents (100× too high) | 100 | Detect values >20× list price and divide by 100 |
| order_items | Discount NULL instead of 0 | 36,577 | `COALESCE` |
| returns | Orphans (no matching order line) | 40 | Drop |
| returns | Placeholder date `1970-01-01` | 25 | Set to NULL; keep the refund |
| returns | Reason as `TOO_SMALL` vs `Too small` | 776 | `INITCAP(REPLACE())` |
| marketing | Channel as `paid_social`, `Meta/IG`, `Google Ads` | 265 | Map to standard names |
| marketing | Missing days in the ad-platform export | 34 | Build a complete date × channel spine; fill gaps with the average of the neighbouring days (`LAG`/`LEAD`) |

**Validation.** The cleaning script ends with checks that must all return zero. Every order's subtotal reconciles with its lines, every currency matches its ship country, no order is lost beyond the expected duplicates and test orders, and no return exceeds the quantity purchased.

---

## Data model (SQL)

[`05_model.sql`](sql/05_model.sql) builds an analysis-ready star schema in an `analytics` schema. All money is converted to CAD at the monthly average rate.

| Table | Description |
|---|---|
| `dim_customers` | One row per real customer, with first-order date, cohort, first-order discount band, lifetime orders, revenue and gross profit, and merged duplicate accounts |
| `dim_products` | Product attributes and list margin |
| `fct_orders` | Order-level revenue, COGS, refunds, gross profit, delivery days, delayed flag, and the customer's order sequence number (`ROW_NUMBER`) |
| `fct_order_items` | Line-level revenue, discount, COGS, returned quantity, refund and gross profit |
| `fct_returns`, `fct_marketing_daily` | Returns and daily spend |
| `rpt_monthly_kpis`, `rpt_cohort_retention`, `rpt_marketing_monthly` | Reporting tables that feed the charts |

**Metric definitions**
- **Net revenue:** merchandise revenue after discounts, before returns, shipping and tax (CAD).
- **Gross profit:** net revenue − refunds − cost of units kept. Returned units are restocked.
- **CAC (customer acquisition cost):** channel spend ÷ customers whose first order came through that channel (last-touch attribution).

[`06_analysis.sql`](sql/06_analysis.sql) answers each business question with window functions (`LAG`, `ROW_NUMBER`, `FIRST_VALUE`, `SUM() OVER`), CTEs, `FILTER` aggregates, `DISTINCT ON`, correlated `EXISTS` and date arithmetic. The query output is saved in [`sql/output/`](sql/output).

---

## Exploratory analysis & insights

All charts are produced by [`python/eda.py`](python/eda.py) from the cleaned tables.

### 1. Growth is now carried by repeat customers

![New vs returning](images/02_new_vs_returning.png)

| Year | Net revenue | YoY | Orders | New customers | AOV | Gross margin after returns |
|---|---:|---:|---:|---:|---:|---:|
| 2022 | $3.30M | – | 12,584 | 9,363 | $262 | 44.1% |
| 2023 | $5.84M | +76.8% | 21,930 | 12,208 | $266 | 44.8% |
| 2024 | $7.04M | +20.6% | 25,512 | 11,784 | $276 | 48.7% |
| 2025 | $7.46M | +6.0% | 26,879 | 11,128 | $278 | 50.0% |

Revenue from repeat orders grew from 26% to 60% of the total. The customer base built in 2022–23 is still buying, which is good news. But new customers declined in both 2024 and 2025, so once that base matures, growth will stop unless acquisition recovers.

### 2. Two selling seasons, and Black Friday has plateaued

![Category seasonality](images/03_category_seasonality.png)

November revenue is 1.73× an average month and February only 0.52×. Outerwear earns 53% of its annual revenue in Q4, while camping earns 40% in Q2. Inventory and marketing calendars need to run on two different clocks.

![Black Friday](images/04_black_friday.png)

Black Friday to Cyber Monday revenue grew from $196K (2022) to $352K (2024), then **fell 4% in 2025** even though the discount was raised from 30% to 35% in 2024. Its share of annual revenue has slipped every year, from 5.9% to 4.5%.

### 3. Holiday cohorts are the least loyal

![Cohort retention](images/05_cohort_retention.png)

Customers acquired in Q4 come back strongly in their first month (gift returns and Boxing Week), then settle at the lowest repeat rates of any cohort. Their 12-month repeat rate averages 36.5%, compared with 40.1% for cohorts from other quarters. The Q4 2024 cohort is the weakest so far, at 34.6%.

### 4. The discount trap

![Discount trap](images/06_discount_trap.png)

| First-order discount | Customers | Repeat within 12 months | 12-month gross profit |
|---|---:|---:|---:|
| Full price | 17,199 | 42.9% | $222.63 |
| 1–14% | 6,670 | 42.4% | $196.77 |
| 15–29% | 4,557 | 37.5% | $131.87 |
| **30%+** | **4,929** | **20.8%** | **$73.91** |

A 10% welcome code costs almost nothing in loyalty. Codes of 30% or more do: these customers come back half as often and earn a third of the profit in their first year. **47% of paid-social customers were acquired with 30%+ influencer codes**, compared with about 7% for other channels. Across all channels, the share of customers acquired at 30%+ rose from 13% (2022–23) to 18% (2024–25).

### 5. Paid social is losing efficiency

![CAC by channel](images/07_cac_by_channel.png)
![Paid social efficiency](images/08_paid_social_efficiency.png)

| Channel | CAC 2022 | CAC 2025 | 12-month gross profit ÷ CAC (2022–24 cohorts) |
|---|---:|---:|---:|
| Affiliate | $28 | $33 | 5.0× |
| Paid Search | $42 | $61 | 3.9× |
| **Paid Social** | **$40** | **$85** | **2.2×** |

Paid social still pays back within 12 months, but it has the highest CAC and the least valuable customers, partly because of the discount trap above. Every extra dollar spent there buys fewer customers, and those customers are worth less.

### 6. Returns: fit-sensitive categories and one bad product

![Return rates](images/09_return_rates.png)

Footwear (16.1%) and outerwear (15.2%) are returned five times as often as accessories (3.1%). Outerwear alone accounts for $1.17M in refunds.

![Cirque jacket](images/10_cirque_jacket.png)

The **Ridgeline Cirque Insulated Jacket**, launched September 2024, became the best-selling outerwear style (men's and women's combined) and was returned **39% of the time**, 2.5× the outerwear norm. 72% of those returns were "Too small". It cost **$226K in refunds**. The re-fitted v2 (August 2025) is running at 9%. A simple monthly "return rate vs. category norm" alert would have caught this within weeks instead of a season.

### 7. A carrier incident cost customers, not just days

![Carrier delivery](images/11_carrier_delivery.png)

From 14 October 2024 to 31 January 2025, Maple Freight's deliveries in BC, Alberta, Saskatchewan and Manitoba averaged **14.6 days instead of ~7**, and 89% of its orders took 9+ days. Other carriers in the same region were unaffected.

![Carrier retention](images/12_carrier_retention.png)

Carriers are assigned at the warehouse, not chosen by the customer, so this works as a **natural experiment**. In the same region and the same weeks, customers shipped by Maple Freight reordered within 180 days at **16.7%**, compared with **34.7%** for those shipped by other carriers. A year earlier the two groups were identical (32.6% vs 33.7%). Given 1,106 affected customers, that works out to roughly 200 lost repeat customers.

### 8. The price increase held

![Price increase](images/13_price_increase.png)

| Window | Orders/day | Avg unit price | AOV |
|---|---:|---:|---:|
| Mar–May 2023 (control) | 47.0 | $150.64 | $271.94 |
| Mar–May 2024 (after +8% list prices) | 54.4 | $160.31 | $284.12 |

Unit prices rose 6.4% year over year (less than 8%, because of mix and discounts), and gross margin after returns improved from 44.8% to 50.0% over two years. Average year-over-year order growth fell from +50% (Sep 2023–Feb 2024) to +14% (Mar–Oct 2024), starting the month of the increase. The data cannot fully separate the price effect from the acquisition slowdown that was already under way. A holdout test would be needed to measure price elasticity directly.

**House brand vs. third-party:** Ridgeline-branded products earn 48% of revenue at a **58% margin after returns**, compared with 38% for third-party brands.

---

## Recommendations

1. **Cap first-order discounts at about 15% and move influencer codes to a fixed-dollar offer.** The 30%+ cohort earns $149 less gross profit per customer in its first year. At ~1,600 such customers a year, recovering even half of that gap is worth about **$120K of gross profit a year**.
2. **Rebalance paid social toward affiliate and search, and judge every channel on 12-month gross profit ÷ CAC, not CAC alone.** Set a floor, such as 3×.
3. **Treat Black Friday as a retention event, not an acquisition event.** Deeper discounts have stopped growing the weekend. Test early access for existing customers instead of a bigger public discount.
4. **Add a product return-rate monitor:** flag any SKU with 100+ units sold whose 30-day return rate exceeds 1.5× its category norm. The Cirque jacket would have been caught in October 2024.
5. **Add delivery-time SLAs by region and carrier, with automatic rerouting.** Contact customers affected by a delay with an apology offer. The incident analysis puts the cost of doing nothing at about half of those customers' repeat business.
6. **Grow the house brand.** It earns a 20-point higher margin. Prioritise it in Q4 outerwear, where most margin dollars are made, and fix fit before launch.

---

## Limitations & next steps

- **Synthetic data:** the effects are planted, so the point of this project is the method (cleaning, modeling, causal reasoning), not the specific numbers.
- **Attribution is last-touch** on the customer's acquisition channel. Spend from multi-touch journeys and brand halo effects isn't modeled.
- **Product cost is held constant** over time, so margin gains partly reflect the price increase not being matched by cost inflation.
- **Recent periods are right-censored:** Q4 2025 returns and v2 Cirque returns are still coming in, and 2025 cohorts have less than 12 months of history.
- **Next steps:** a customer lifetime value model (BG/NBD + Gamma-Gamma), a demand forecast for inventory planning, a churn model, and an interactive dashboard (Tableau / Power BI) on top of the `rpt_` tables.

---

## How to run

**Requirements:** Python 3.10+, PostgreSQL 14+ (tested on 16), and `psql` on your PATH.

```bash
git clone https://github.com/Surisai/ridgeline-outfitters.git
cd ridgeline-outfitters
pip install -r requirements.txt

# one command: generate data -> load -> clean -> model -> analyse -> charts
./run_pipeline.sh            # uses a database called "ridgeline" (created if missing)
DB=mydb ./run_pipeline.sh    # or choose your own
```

Or run each step by hand from the repository root:

```bash
python scripts/generate_data.py                       # writes data/raw/*.csv (seeded, reproducible)
psql -d ridgeline -f sql/01_create_raw.sql
psql -d ridgeline -f sql/02_load_raw.sql
psql -d ridgeline -f sql/03_profile_raw.sql           # data-quality audit
psql -d ridgeline -f sql/04_clean.sql                 # raw -> staging (+ validation checks)
psql -d ridgeline -f sql/05_model.sql                 # staging -> analytics
psql -d ridgeline -f sql/06_analysis.sql              # business questions
psql -d ridgeline -f sql/07_export.sql                # analytics -> data/clean/*.csv
python python/eda.py                                  # charts -> images/
```

The full pipeline takes about a minute.

---

## Repository structure

```
ridgeline-outfitters/
├── README.md
├── requirements.txt
├── run_pipeline.sh              # end-to-end build
├── scripts/
│   └── generate_data.py         # synthetic data generator (seeded)
├── data/
│   ├── raw/                     # messy source extracts (7 CSVs)
│   └── clean/                   # analytics tables exported from PostgreSQL (generated, git-ignored)
├── sql/
│   ├── 01_create_raw.sql        # landing schema (all TEXT)
│   ├── 02_load_raw.sql          # \copy CSVs into raw
│   ├── 03_profile_raw.sql       # data-quality audit
│   ├── 04_clean.sql             # cleaning + validation  -> staging
│   ├── 05_model.sql             # star schema + reporting tables -> analytics
│   ├── 06_analysis.sql          # 13 business questions
│   ├── 07_export.sql            # export for Python
│   └── output/                  # saved query results
├── python/
│   └── eda.py                   # exploratory charts
└── images/                      # chart PNGs used in this README
```

**Tools:** PostgreSQL · SQL (CTEs, window functions, regex, `generate_series`) · Python (pandas, NumPy, Matplotlib)
