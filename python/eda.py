"""
Ridgeline Outfitters - exploratory data analysis
================================================

Reads the cleaned analytics tables exported by sql/07_export.sql
(data/clean/*.csv) and writes 13 charts to images/.

    python python/eda.py

Requires: pandas, numpy, matplotlib
"""

from __future__ import annotations

from pathlib import Path

import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import matplotlib.ticker as mtick
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
CLEAN = ROOT / "data" / "clean"
IMG = ROOT / "images"
IMG.mkdir(exist_ok=True)

# ---------------------------------------------------------------------------
# Style: one restrained palette, recessive axes, thin marks
# ---------------------------------------------------------------------------
BLUE, ORANGE, AQUA, YELLOW = "#257de0", "#f47230", "#00b894", "#f2a600"
GRAY, LIGHT_GRAY = "#9c9c9c", "#d9d9d9"
TEXT, TEXT_2 = "#191919", "#666666"
SEQ_BLUE = ["#f4f8fd", "#cce3fd", "#9dc8f7", "#6aabf1", "#338ced", "#2370cd", "#1757ac", "#0e3d7e"]

plt.rcParams.update({
    "figure.dpi": 110, "savefig.dpi": 160, "savefig.bbox": "tight",
    "font.family": "DejaVu Sans", "font.size": 10,
    "axes.edgecolor": LIGHT_GRAY, "axes.labelcolor": TEXT_2, "axes.titlecolor": TEXT,
    "axes.titlesize": 13, "axes.titleweight": "bold", "axes.titlelocation": "left", "axes.titlepad": 24,
    "axes.spines.top": False, "axes.spines.right": False,
    "axes.grid": True, "grid.color": "#eeeeee", "grid.linewidth": .8, "axes.axisbelow": True,
    "xtick.color": TEXT_2, "ytick.color": TEXT_2, "xtick.major.size": 0, "ytick.major.size": 0,
    "lines.linewidth": 2, "legend.frameon": False, "legend.fontsize": 9,
})


def subtitle(ax, text):
    ax.text(0, 1.02, text, transform=ax.transAxes, color=TEXT_2, fontsize=9.5, va="bottom")


def save(fig, name):
    fig.savefig(IMG / name, facecolor="white")
    plt.close(fig)
    print(f"  images/{name}")


def cad_fmt(x, _=None):
    if abs(x) >= 1e6:
        return f"${x / 1e6:.1f}M"
    if abs(x) >= 1e3:
        return f"${x / 1e3:.0f}K"
    return f"${x:.0f}"


# ---------------------------------------------------------------------------
# Load
# ---------------------------------------------------------------------------
def load():
    d = {}
    d["orders"] = pd.read_csv(CLEAN / "fct_orders.csv", parse_dates=["order_ts", "order_date", "order_month",
                                                                       "delivered_date", "ship_date"])
    d["items"] = pd.read_csv(CLEAN / "fct_order_items.csv", parse_dates=["order_date"])
    d["cust"] = pd.read_csv(CLEAN / "dim_customers.csv", parse_dates=["first_order_date", "cohort_month", "last_order_date"])
    d["prod"] = pd.read_csv(CLEAN / "dim_products.csv")
    d["returns"] = pd.read_csv(CLEAN / "fct_returns.csv", parse_dates=["order_date", "return_date"])
    d["kpi"] = pd.read_csv(CLEAN / "rpt_monthly_kpis.csv", parse_dates=["month"])
    d["cohort"] = pd.read_csv(CLEAN / "rpt_cohort_retention.csv", parse_dates=["cohort_month"])
    d["mkt"] = pd.read_csv(CLEAN / "rpt_marketing_monthly.csv", parse_dates=["month"])
    # PostgreSQL exports booleans as t / f
    for df in d.values():
        for col in df.columns:
            if df[col].dtype == object or str(df[col].dtype) == "str":
                vals = set(df[col].dropna().unique())
                if vals and vals <= {"t", "f"}:
                    df[col] = df[col].map({"t": True, "f": False})
    d["sales"] = d["orders"][d["orders"].is_sale == True].copy()  # noqa: E712
    return d


# ---------------------------------------------------------------------------
# 1. Monthly revenue
# ---------------------------------------------------------------------------
def chart_monthly_revenue(d):
    k = d["kpi"]
    fig, ax = plt.subplots(figsize=(11, 4.6))
    ax.plot(k.month, k.net_revenue_cad, color=BLUE)
    ax.fill_between(k.month, k.net_revenue_cad, color=BLUE, alpha=.07)
    ax.yaxis.set_major_formatter(mtick.FuncFormatter(cad_fmt))
    ax.set_ylim(0, k.net_revenue_cad.max() * 1.22)
    yearly = d["sales"].groupby(d["sales"].order_date.dt.year).net_cad.sum()
    for y, v in yearly.items():
        prev = yearly.get(y - 1)
        g = f"  ({(v / prev - 1) * 100:+.0f}%)" if prev else ""
        ax.text(pd.Timestamp(f"{y}-07-01"), k.net_revenue_cad.max() * 1.13, f"{y}: {cad_fmt(v)}{g}",
                ha="center", color=TEXT, fontsize=9.5)
    for y in range(2022, 2026):
        nov = k[k.month == f"{y}-11-01"]
        ax.plot(nov.month, nov.net_revenue_cad, "o", ms=6, color=BLUE, mec="white", mew=1.5)
    ax.annotate("Black Friday / Cyber Monday\nmonth each year", xy=(pd.Timestamp("2023-11-01"),
                k.loc[k.month == "2023-11-01", "net_revenue_cad"].iloc[0]),
                xytext=(pd.Timestamp("2023-03-15"), k.net_revenue_cad.max() * .92), fontsize=9, color=TEXT_2,
                arrowprops=dict(arrowstyle="-", color=GRAY, lw=1))
    ax.xaxis.set_major_locator(mdates.MonthLocator(bymonth=[1, 7]))
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%b\n%Y"))
    g23, g25 = yearly[2023] / yearly[2022] - 1, yearly[2025] / yearly[2024] - 1
    ax.set_title(f"Revenue growth slowed from {g23 * 100:+.0f}% (2023) to {g25 * 100:+.0f}% (2025)")
    subtitle(ax, "Monthly net revenue (CAD, after discounts, before returns)")
    save(fig, "01_monthly_revenue.png")


# ---------------------------------------------------------------------------
# 2. New vs returning revenue
# ---------------------------------------------------------------------------
def chart_new_vs_returning(d):
    s = d["sales"]
    t = s.groupby([s.order_date.dt.year, "is_first_order"]).net_cad.sum().unstack()
    nc = s[s.is_first_order].groupby(s.order_date.dt.year).size()
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.3), gridspec_kw=dict(width_ratios=[1.5, 1], wspace=.3))
    ax = axes[0]
    years = t.index.astype(str)
    ax.bar(years, t[True], color=BLUE, width=.6, label="First orders (new customers)")
    ax.bar(years, t[False], bottom=t[True] + 30000, color=AQUA, width=.6, label="Repeat orders")
    for i, y in enumerate(t.index):
        ax.text(i, t.loc[y, True] / 2, cad_fmt(t.loc[y, True]), ha="center", color="white", fontsize=9, weight="bold")
        ax.text(i, t.loc[y, True] + t.loc[y, False] / 2, cad_fmt(t.loc[y, False]), ha="center", color=TEXT, fontsize=9, weight="bold")
    ax.yaxis.set_major_formatter(mtick.FuncFormatter(cad_fmt))
    ax.legend(loc="upper left")
    ax.set_title("Repeat customers now carry the business")
    subtitle(ax, "Net revenue by order type (CAD)")
    ax.grid(axis="x", visible=False)
    ax = axes[1]
    ax.bar(nc.index.astype(str), nc.values, color=BLUE, width=.6)
    for i, v in enumerate(nc.values):
        ax.text(i, v + 150, f"{v:,}", ha="center", fontsize=9, color=TEXT)
    ax.set_title("New customers have peaked")
    subtitle(ax, "Customers placing their first order")
    ax.grid(axis="x", visible=False)
    save(fig, "02_new_vs_returning.png")


# ---------------------------------------------------------------------------
# 3. Category seasonality heatmap
# ---------------------------------------------------------------------------
def chart_category_seasonality(d):
    it = d["items"][d["items"].is_sale]
    t = it.groupby([it.category, it.order_date.dt.month]).net_cad.sum().unstack()
    idx = t.div(t.mean(axis=1), axis=0)        # 1.0 = that category's average month
    idx = idx.loc[idx.max(axis=1).sort_values(ascending=False).index]
    order = ["Outerwear", "Base Layers", "Fleece & Midlayers", "Accessories", "Footwear", "Packs & Bags", "Camping"]
    idx = idx.loc[order]
    from matplotlib.colors import LinearSegmentedColormap
    cmap = LinearSegmentedColormap.from_list("seq", SEQ_BLUE)
    fig, ax = plt.subplots(figsize=(11, 4.4))
    im = ax.imshow(idx.values, cmap=cmap, aspect="auto", vmin=0, vmax=idx.values.max())
    ax.set_xticks(range(12), ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"])
    ax.set_yticks(range(len(idx)), idx.index)
    ax.grid(False)
    for s in ax.spines.values():
        s.set_visible(False)
    for i in range(idx.shape[0]):
        for j in range(12):
            v = idx.values[i, j]
            ax.text(j, i, f"{v:.1f}", ha="center", va="center", fontsize=8.5,
                    color="white" if v > idx.values.max() * .55 else TEXT)
    cb = fig.colorbar(im, ax=ax, fraction=.025, pad=.01)
    cb.outline.set_visible(False)
    cb.set_label("Seasonality index (1.0 = average month)", color=TEXT_2)
    ax.set_title("Two selling seasons: cold-weather gear in Q4, camping in early summer")
    subtitle(ax, "Revenue in each month relative to the category's own monthly average, 2022-2025")
    save(fig, "03_category_seasonality.png")


# ---------------------------------------------------------------------------
# 4. BFCM: daily revenue around Black Friday, by year
# ---------------------------------------------------------------------------
def chart_bfcm(d):
    s = d["sales"]
    bfs = {2022: "2022-11-25", 2023: "2023-11-24", 2024: "2024-11-29", 2025: "2025-11-28"}
    colors = {2022: LIGHT_GRAY, 2023: GRAY, 2024: BLUE, 2025: ORANGE}
    daily = s.groupby("order_date").net_cad.sum()
    fig, ax = plt.subplots(figsize=(11, 4.5))
    for y, bf in bfs.items():
        bf = pd.Timestamp(bf)
        win = daily.loc[bf - pd.Timedelta(days=14): bf + pd.Timedelta(days=14)]
        x = (win.index - bf).days
        ax.plot(x, win.values, color=colors[y], label=str(y), lw=2.2 if y >= 2024 else 1.6)
    ax.axvspan(-.5, 3.5, color=YELLOW, alpha=.12, lw=0)
    ax.text(1.5, ax.get_ylim()[1] * .97, "Fri - Mon", ha="center", va="top", fontsize=9, color=TEXT_2)
    ax.set_xticks(range(-14, 15, 2))
    ax.set_xlabel("Days from Black Friday")
    ax.yaxis.set_major_formatter(mtick.FuncFormatter(cad_fmt))
    ax.legend(loc="upper left", ncol=4)
    tot = {y: daily.loc[pd.Timestamp(b): pd.Timestamp(b) + pd.Timedelta(days=3)].sum() for y, b in bfs.items()}
    ax.set_title(f"Black Friday weekend revenue fell {abs(tot[2025] / tot[2024] - 1) * 100:.0f}% in 2025, "
                 f"despite 35% off since 2024")
    subtitle(ax, "Daily net revenue (CAD), two weeks either side of Black Friday")
    save(fig, "04_black_friday.png")


# ---------------------------------------------------------------------------
# 5. Cohort retention heatmap
# ---------------------------------------------------------------------------
def chart_cohorts(d):
    c = d["cohort"]
    c = c[(c.month_number.between(1, 12))]
    c = c.assign(cq=c.cohort_month.dt.to_period("Q"))
    # aggregate monthly cohorts to quarterly cohorts, weighted by size
    sizes = d["cust"][d["cust"].is_buyer].groupby(d["cust"].cohort_month.dt.to_period("Q")).size()
    act = c.groupby(["cq", "month_number"]).active_customers.sum().unstack()
    rate = act.div(sizes.reindex(act.index), axis=0)
    # mask cells that are not yet observable (cohort + months > Dec 2025)
    last = pd.Period("2025-12", "M")
    for q in rate.index:
        for m in rate.columns:
            if (q.asfreq("M", "end") + m) > last:
                rate.loc[q, m] = np.nan
    from matplotlib.colors import LinearSegmentedColormap
    cmap = LinearSegmentedColormap.from_list("seq", SEQ_BLUE)
    cmap.set_bad("#f7f7f7")
    fig, ax = plt.subplots(figsize=(11, 6.2))
    im = ax.imshow(rate.values * 100, cmap=cmap, aspect="auto", vmin=0, vmax=12)
    ax.set_xticks(range(12), [str(i) for i in range(1, 13)])
    ax.set_yticks(range(len(rate)), [f"{p.year} Q{p.quarter}  (n={sizes[p]:,})" for p in rate.index])
    ax.set_xlabel("Months after first purchase")
    ax.grid(False)
    for s in ax.spines.values():
        s.set_visible(False)
    for i in range(rate.shape[0]):
        for j in range(12):
            v = rate.values[i, j]
            if not np.isnan(v):
                ax.text(j, i, f"{v * 100:.1f}", ha="center", va="center", fontsize=8,
                        color="white" if v * 100 > 6.5 else TEXT)
    cb = fig.colorbar(im, ax=ax, fraction=.025, pad=.01)
    cb.outline.set_visible(False)
    cb.set_label("% of cohort ordering that month", color=TEXT_2)
    ax.set_title("Holiday (Q4) cohorts are the biggest, but fade fastest after their first month")
    subtitle(ax, "Share of each quarterly first-purchase cohort that ordered again N months later")
    save(fig, "05_cohort_retention.png")


# ---------------------------------------------------------------------------
# 6. Discount trap
# ---------------------------------------------------------------------------
def first_year_value(d):
    cu = d["cust"]
    cu = cu[cu.is_buyer & (cu.first_order_date <= "2024-12-31")][["customer_id", "first_order_date",
                                                                   "first_order_discount_band", "acquisition_channel"]]
    s = d["sales"].merge(cu, on="customer_id")
    s = s[s.order_date <= s.first_order_date + pd.Timedelta(days=365)]
    g = s.groupby("customer_id").agg(repeat=("customer_order_number", lambda x: (x > 1).any()),
                                     gp=("gross_profit_cad", "sum"))
    return cu.merge(g, left_on="customer_id", right_index=True)


def chart_discount_trap(d):
    v = first_year_value(d)
    order = ["0% (full price)", "1-14%", "15-29%", "30%+"]
    t = v.groupby("first_order_discount_band").agg(rep=("repeat", "mean"), gp=("gp", "mean"), n=("repeat", "size")).loc[order]
    labels = ["Full price", "1-14% off", "15-29% off", "30%+ off"]
    cols = [BLUE, BLUE, BLUE, ORANGE]
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.3), gridspec_kw=dict(wspace=.28))
    for ax, col, fmt, title in [(axes[0], "rep", lambda x: f"{x * 100:.0f}%", "Bought again within 12 months"),
                                (axes[1], "gp", lambda x: f"${x:.0f}", "Gross profit per customer, first 12 months")]:
        ax.bar(labels, t[col], color=cols, width=.6)
        for i, x in enumerate(t[col]):
            ax.text(i, x * 1.02, fmt(x), ha="center", va="bottom", fontsize=10, color=TEXT, weight="bold")
        ax.set_ylim(0, t[col].max() * 1.18)
        ax.set_yticks([])
        ax.spines["left"].set_visible(False)
        ax.grid(False)
        ax.set_title(title, fontsize=11)
    axes[0].yaxis.set_major_formatter(mtick.PercentFormatter(1))
    ratio = t.loc["30%+", "gp"] / t.loc["0% (full price)", "gp"]
    fig.suptitle(f"The discount trap: customers won with 30%+ off earn {ratio:.0%} of a full-price buyer's profit",
                 x=.125, ha="left", fontsize=13, weight="bold", color=TEXT, y=1.12)
    fig.text(.125, 1.04, f"By discount on the customer's first order; customers acquired 2022-2024 (n={len(v):,})",
             fontsize=9.5, color=TEXT_2)
    save(fig, "06_discount_trap.png")


# ---------------------------------------------------------------------------
# 7. CAC by channel
# ---------------------------------------------------------------------------
def chart_cac(d):
    m = d["mkt"][d["mkt"].channel.isin(["Paid Search", "Paid Social", "Affiliate"])].copy()
    m["q"] = m.month.dt.to_period("Q").dt.start_time
    q = m.groupby(["q", "channel"]).agg(spend=("spend_cad", "sum"), n=("new_customers", "sum"))
    q["cac"] = q.spend / q.n
    q = q.cac.unstack()
    colors = {"Paid Social": ORANGE, "Paid Search": BLUE, "Affiliate": AQUA}
    fig, ax = plt.subplots(figsize=(11, 4.5))
    for ch in ["Paid Social", "Paid Search", "Affiliate"]:
        ax.plot(q.index, q[ch], color=colors[ch], marker="o", ms=4.5, mec="white", mew=1, label=ch)
        ax.text(q.index[-1] + pd.Timedelta(days=25), q[ch].iloc[-1], f"{ch}  ${q[ch].iloc[-1]:.0f}",
                va="center", fontsize=9.5, color=TEXT)
        ax.text(q.index[0] - pd.Timedelta(days=25), q[ch].iloc[0], f"${q[ch].iloc[0]:.0f}",
                va="center", ha="right", fontsize=9, color=TEXT_2)
    ax.yaxis.set_major_formatter(mtick.FuncFormatter(lambda x, _: f"${x:.0f}"))
    ax.set_ylim(0, q.max().max() * 1.15)
    ax.set_xlim(q.index[0] - pd.Timedelta(days=80), q.index[-1] + pd.Timedelta(days=260))
    ax.legend(loc="upper left")
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%b\n%Y"))
    mult = q["Paid Social"].iloc[-1] / q["Paid Social"].iloc[0]
    ax.set_title(f"Paid social now costs {mult:.1f}x as much per new customer as in early 2022")
    subtitle(ax, "Customer acquisition cost (spend / new customers acquired), CAD, by quarter")
    save(fig, "07_cac_by_channel.png")


# ---------------------------------------------------------------------------
# 8. Paid social: spend vs customers, indexed
# ---------------------------------------------------------------------------
def chart_paid_social_index(d):
    m = d["mkt"][d["mkt"].channel == "Paid Social"].copy()
    y = m.groupby(m.month.dt.year).agg(spend=("spend_cad", "sum"), n=("new_customers", "sum"))
    idx = y / y.iloc[0] * 100
    fig, ax = plt.subplots(figsize=(8, 4.3))
    yrs = idx.index.astype(str)
    ax.plot(yrs, idx.spend, color=ORANGE, marker="o", ms=7, mec="white", mew=1.5, label="Paid-social spend")
    ax.plot(yrs, idx.n, color=BLUE, marker="o", ms=7, mec="white", mew=1.5, label="New customers from paid social")
    for i, (s, n) in enumerate(zip(idx.spend, idx.n)):
        ax.text(i, s + 12, f"{s:.0f}", ha="center", fontsize=9, color=TEXT)
        ax.text(i, n - 22, f"{n:.0f}", ha="center", fontsize=9, color=TEXT)
    ax.text(3.22, idx.spend.iloc[-1], f"Spend\n{cad_fmt(y.spend.iloc[-1])} in 2025", va="center", fontsize=9, color=TEXT_2)
    ax.text(3.22, idx.n.iloc[-1], f"Customers\n{int(y.n.iloc[-1]):,} in 2025", va="center", fontsize=9, color=TEXT_2)
    ax.set_xlim(-.3, 4.0)
    ax.set_ylim(0, idx.max().max() * 1.15)
    ax.legend(loc="upper left")
    ax.set_title(f"{idx.spend.iloc[-1] / 100:.1f}x the paid-social budget for {idx.n.iloc[-1] / 100:.1f}x the customers")
    subtitle(ax, "Indexed to 2022 = 100")
    save(fig, "08_paid_social_efficiency.png")


# ---------------------------------------------------------------------------
# 9. Return rates by category
# ---------------------------------------------------------------------------
def chart_return_rates(d):
    it = d["items"][d["items"].is_sale]
    r = it.groupby("category").agg(units=("quantity", "sum"), ret=("returned_qty", "sum"), refund=("refund_cad", "sum"))
    r["rate"] = r.ret / r.units
    r = r.sort_values("rate")
    fig, ax = plt.subplots(figsize=(10, 4.2))
    colors = [ORANGE if c in ("Footwear", "Outerwear") else BLUE for c in r.index]
    ax.barh(r.index, r.rate, color=colors, height=.6)
    for i, (rate, ref) in enumerate(zip(r.rate, r.refund)):
        ax.text(rate + .003, i, f"{rate * 100:.1f}%   ({cad_fmt(ref)} refunded)", va="center", fontsize=9.5, color=TEXT)
    ax.xaxis.set_major_formatter(mtick.PercentFormatter(1, decimals=0))
    ax.set_xlim(0, r.rate.max() * 1.45)
    ax.grid(axis="y", visible=False)
    ax.set_title("Fit-sensitive categories drive returns")
    subtitle(ax, "Share of units returned, 2022-2025 (refunds in CAD)")
    save(fig, "09_return_rates.png")


# ---------------------------------------------------------------------------
# 10. The Cirque jacket
# ---------------------------------------------------------------------------
def chart_cirque(d):
    it = d["items"][d["items"].is_sale].merge(d["prod"][["sku", "product_name"]], on="sku")
    it["group"] = np.select(
        [it.product_name.str.contains("Cirque") & it.product_name.str.endswith("v2"),
         it.product_name.str.contains("Cirque")],
        ["Cirque v2 (Aug 2025)", "Cirque v1 (Sep 2024)"], "Other outerwear")
    it = it[(it.category == "Outerwear") & (it.order_date >= "2024-09-01")]
    g = it.groupby("group").agg(units=("quantity", "sum"), ret=("returned_qty", "sum"))
    g["rate"] = g.ret / g.units
    small = it[it.return_reason == "Too Small"].groupby("group").returned_qty.sum()
    g["too_small"] = small / g.units
    g = g.loc[["Cirque v1 (Sep 2024)", "Cirque v2 (Aug 2025)", "Other outerwear"]]
    fig, ax = plt.subplots(figsize=(10, 4.2))
    y = np.arange(len(g))[::-1]
    ax.barh(y, g.too_small, color=ORANGE, height=.55, label='Returned as "Too small"')
    ax.barh(y, g.rate - g.too_small, left=g.too_small + .003, color=LIGHT_GRAY, height=.55, label="Other return reasons")
    for yi, (rate, ts, u) in zip(y, zip(g.rate, g.too_small, g.units)):
        ax.text(rate + .008, yi, f"{rate * 100:.0f}% returned  (n={u:,} units)", va="center", fontsize=9.5, color=TEXT)
    ax.set_yticks(y, g.index)
    ax.xaxis.set_major_formatter(mtick.PercentFormatter(1, decimals=0))
    ax.set_xlim(0, g.rate.max() * 1.6)
    ax.grid(axis="y", visible=False)
    ax.legend(loc="lower right")
    ax.set_title("The Cirque jacket ran small; the v2 fit fixed it")
    subtitle(ax, "Outerwear units sold since Sep 2024: share returned, by reason")
    save(fig, "10_cirque_jacket.png")


# ---------------------------------------------------------------------------
# 11. Carrier delivery times, Western Canada
# ---------------------------------------------------------------------------
def chart_carrier(d):
    s = d["sales"]
    # stop mid-December 2025: later orders are mostly still in transit at extract time
    s = s[(s.region_group == "Western Canada") & s.delivery_days.notna()
          & s.order_date.between("2024-01-01", "2025-12-14")]
    w = s.groupby([pd.Grouper(key="order_date", freq="W-MON"), "carrier"]).delivery_days.mean().unstack()
    fig, ax = plt.subplots(figsize=(11, 4.5))
    ax.axvspan(pd.Timestamp("2024-10-14"), pd.Timestamp("2025-01-31"), color=YELLOW, alpha=.12, lw=0)
    ax.text(pd.Timestamp("2024-12-07"), 18.6, "Incident window\n14 Oct 2024 - 31 Jan 2025", ha="center", va="top",
            fontsize=9, color=TEXT_2)
    for c, col, lw in [("NorthStar Parcel", GRAY, 1.6), ("SwiftShip", LIGHT_GRAY, 1.6), ("Maple Freight", ORANGE, 2.2)]:
        ax.plot(w.index, w[c], color=col, lw=lw, label=c)
    ax.set_ylim(0, 19)
    ax.set_xlim(w.index[0], w.index[-1] + pd.Timedelta(days=10))
    ax.set_ylabel("Avg days from order to delivery")
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %Y"))
    ax.legend(loc="upper left")
    ax.set_title("Maple Freight's delivery times more than doubled in Western Canada for 3.5 months")
    subtitle(ax, "Weekly average days from order to delivery, BC / AB / SK / MB, by carrier")
    save(fig, "11_carrier_delivery.png")


# ---------------------------------------------------------------------------
# 12. Did the delays cost customers?
# ---------------------------------------------------------------------------
def chart_carrier_retention(d):
    s = d["sales"]
    windows = {"Same period a year earlier\n(Oct 2023 - Jan 2024)": ("2023-10-14", "2024-01-31"),
               "Incident window\n(Oct 2024 - Jan 2025)": ("2024-10-14", "2025-01-31")}
    rows = []
    for label, (a, b) in windows.items():
        w = s[(s.region_group == "Western Canada") & s.order_date.between(a, b)].sort_values("order_ts")
        first = w.drop_duplicates("customer_id")
        later = s[s.customer_id.isin(first.customer_id)][["customer_id", "order_date"]]
        m = first[["customer_id", "order_date", "carrier"]].merge(later, on="customer_id", suffixes=("", "_next"))
        m = m[(m.order_date_next > m.order_date) & (m.order_date_next <= m.order_date + pd.Timedelta(days=180))]
        first = first.assign(reorder=first.customer_id.isin(m.customer_id),
                             grp=np.where(first.carrier == "Maple Freight", "Maple Freight", "Other carriers"))
        for grp, x in first.groupby("grp"):
            rows.append(dict(window=label, grp=grp, rate=x.reorder.mean(), n=len(x)))
    t = pd.DataFrame(rows)
    fig, ax = plt.subplots(figsize=(9, 4.3))
    xs = np.arange(2)
    for k, (grp, col) in enumerate([("Maple Freight", ORANGE), ("Other carriers", GRAY)]):
        sub = t[t.grp == grp]
        ax.bar(xs + (k - .5) * .34, sub.rate, width=.32, color=col, label=grp)
        for x, r, n in zip(xs + (k - .5) * .34, sub.rate, sub.n):
            ax.text(x, r + .006, f"{r * 100:.0f}%", ha="center", fontsize=10, weight="bold", color=TEXT)
    ax.set_xticks(xs, list(windows))
    ax.yaxis.set_major_formatter(mtick.PercentFormatter(1, decimals=0))
    ax.set_ylim(0, t.rate.max() * 1.25)
    ax.grid(axis="x", visible=False)
    ax.legend(loc="upper right")
    inc = t[t.window.str.startswith("Incident")].set_index("grp").rate
    ax.set_title(f"Customers shipped by Maple Freight during the incident came back "
                 f"{inc['Maple Freight'] / inc['Other carriers']:.0%} as often")
    subtitle(ax, "Western Canada customers who ordered again within 180 days, by carrier of their order")
    save(fig, "12_carrier_retention.png")


# ---------------------------------------------------------------------------
# 13. Price increase (two panels, same x-axis, one y-scale each)
# ---------------------------------------------------------------------------
def chart_price_increase(d):
    k = d["kpi"].set_index("month")
    yoy_orders = (k.orders / k.orders.shift(12) - 1).loc["2023-01-01":]
    yoy_price = (k.avg_unit_price_cad / k.avg_unit_price_cad.shift(12) - 1).loc["2023-01-01":]
    fig, axes = plt.subplots(2, 1, figsize=(11, 6.4), sharex=True, gridspec_kw=dict(hspace=.35))
    for ax, ser, col, ttl in [(axes[0], yoy_price, ORANGE, "Average selling price per unit, change vs. same month last year"),
                              (axes[1], yoy_orders, BLUE, "Orders, change vs. same month last year")]:
        ax.axhline(0, color=GRAY, lw=1)
        ax.axvline(pd.Timestamp("2024-03-01"), color=TEXT_2, lw=1, ls=(0, (3, 3)))
        ax.plot(ser.index, ser.values, color=col, marker="o", ms=4, mec="white", mew=1)
        ax.yaxis.set_major_formatter(mtick.PercentFormatter(1, decimals=0))
        ax.yaxis.set_major_locator(mtick.MaxNLocator(nbins=6, steps=[1, 2, 5, 10]))
        ax.set_title(ttl, fontsize=10.5, weight="normal", color=TEXT)
    axes[0].text(pd.Timestamp("2024-03-10"), axes[0].get_ylim()[1] * .85, "List prices +8%\n1 Mar 2024", fontsize=9, color=TEXT_2)
    pre = yoy_orders.loc["2023-09-01":"2024-02-01"].mean()
    post = yoy_orders.loc["2024-03-01":"2024-10-01"].mean()
    axes[1].hlines(pre, pd.Timestamp("2023-09-01"), pd.Timestamp("2024-02-01"), color=TEXT, lw=1.2)
    axes[1].hlines(post, pd.Timestamp("2024-03-01"), pd.Timestamp("2024-10-01"), color=TEXT, lw=1.2)
    axes[1].text(pd.Timestamp("2023-09-01"), pre + .05, f"Sep-Feb avg {pre * 100:+.0f}%", fontsize=9, color=TEXT)
    axes[1].text(pd.Timestamp("2024-03-15"), post + .05, f"Mar-Oct avg {post * 100:+.0f}%", fontsize=9, color=TEXT)
    axes[1].xaxis.set_major_formatter(mdates.DateFormatter("%b\n%Y"))
    fig.suptitle("Prices stuck after the March 2024 increase, and order growth stepped down at the same time",
                 x=.125, ha="left", fontsize=13, weight="bold", color=TEXT, y=1.0)
    save(fig, "13_price_increase.png")
    return pre, post


def main():
    d = load()
    print("Writing charts:")
    chart_monthly_revenue(d)
    chart_new_vs_returning(d)
    chart_category_seasonality(d)
    chart_bfcm(d)
    chart_cohorts(d)
    chart_discount_trap(d)
    chart_cac(d)
    chart_paid_social_index(d)
    chart_return_rates(d)
    chart_cirque(d)
    chart_carrier(d)
    chart_carrier_retention(d)
    chart_price_increase(d)


if __name__ == "__main__":
    main()
