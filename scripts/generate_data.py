"""
Ridgeline Outfitters - synthetic e-commerce dataset generator
=============================================================

Builds a realistic, deliberately messy dataset for a fictional Canadian
direct-to-consumer outdoor gear retailer that sells in Canada and the US.

Period : 2022-01-01 -> 2025-12-31 (data extract taken 2025-12-31 23:59)
Tables : customers, products, orders, order_items, returns,
         marketing_spend, fx_rates

The data contains planted business stories (seasonality, a growth stall,
rising paid-social acquisition cost, a "discount trap", a product sizing
defect, a regional carrier failure and a price increase), plus the kinds
of data-quality problems found in real exports (duplicates, test records,
inconsistent labels, mixed date formats, unit errors, orphans, gaps).

Usage:
    python scripts/generate_data.py            # writes to data/raw/
    python scripts/generate_data.py --seed 7 --out some/dir
"""

from __future__ import annotations

import argparse
import csv
import math
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

START = date(2022, 1, 1)
END = date(2025, 12, 31)
N_DAYS = (END - START).days + 1
PRICE_INCREASE_DATE = date(2024, 3, 1)
PRICE_INCREASE = 1.08

BLACK_FRIDAYS = {2022: date(2022, 11, 25), 2023: date(2023, 11, 24),
                 2024: date(2024, 11, 29), 2025: date(2025, 11, 28)}

# Carrier incident: Maple Freight, western Canada
INCIDENT_START, INCIDENT_END = date(2024, 10, 14), date(2025, 1, 31)
WEST_CA = {"BC", "AB", "SK", "MB"}

# ---------------------------------------------------------------------------
# Reference data
# ---------------------------------------------------------------------------
CA_REGIONS = {  # code: (name, weight, [cities])
    "ON": ("Ontario", .385, ["Toronto", "Ottawa", "Mississauga", "Hamilton", "London", "Kitchener", "Barrie", "Sudbury"]),
    "QC": ("Quebec", .135, ["Montreal", "Quebec City", "Gatineau", "Sherbrooke"]),
    "BC": ("British Columbia", .150, ["Vancouver", "Victoria", "Kelowna", "Burnaby", "Squamish", "Kamloops"]),
    "AB": ("Alberta", .135, ["Calgary", "Edmonton", "Canmore", "Red Deer", "Lethbridge"]),
    "MB": ("Manitoba", .036, ["Winnipeg", "Brandon"]),
    "SK": ("Saskatchewan", .031, ["Saskatoon", "Regina"]),
    "NS": ("Nova Scotia", .030, ["Halifax", "Dartmouth", "Truro"]),
    "NB": ("New Brunswick", .022, ["Moncton", "Fredericton", "Saint John"]),
    "NL": ("Newfoundland and Labrador", .014, ["St. John's", "Corner Brook"]),
    "PE": ("Prince Edward Island", .005, ["Charlottetown"]),
    "YT": ("Yukon", .002, ["Whitehorse"]),
}
US_REGIONS = {
    "WA": ("Washington", .12, ["Seattle", "Spokane", "Tacoma", "Bellingham"]),
    "CA": ("California", .13, ["San Francisco", "Los Angeles", "San Diego", "Sacramento"]),
    "CO": ("Colorado", .10, ["Denver", "Boulder", "Fort Collins"]),
    "OR": ("Oregon", .07, ["Portland", "Bend", "Eugene"]),
    "NY": ("New York", .09, ["New York", "Buffalo", "Rochester"]),
    "MA": ("Massachusetts", .06, ["Boston", "Cambridge", "Worcester"]),
    "MN": ("Minnesota", .06, ["Minneapolis", "St. Paul", "Duluth"]),
    "MI": ("Michigan", .05, ["Detroit", "Grand Rapids", "Ann Arbor"]),
    "IL": ("Illinois", .05, ["Chicago", "Naperville"]),
    "UT": ("Utah", .05, ["Salt Lake City", "Park City", "Provo"]),
    "PA": ("Pennsylvania", .05, ["Philadelphia", "Pittsburgh"]),
    "VT": ("Vermont", .02, ["Burlington"]),
    "ME": ("Maine", .02, ["Portland", "Bangor"]),
    "MT": ("Montana", .03, ["Bozeman", "Missoula"]),
    "ID": ("Idaho", .03, ["Boise"]),
    "WI": ("Wisconsin", .04, ["Madison", "Milwaukee"]),
}

FIRST_NAMES = ("Liam Noah Oliver Lucas Ethan Benjamin Jack Logan Owen William James Leo Nathan Samuel "
               "Henry Jacob Daniel Ryan Matthew Thomas Gabriel Felix Isaac Arjun Wei Mohammed Ali "
               "Olivia Emma Charlotte Amelia Sophia Ava Chloe Mia Emily Isla Harper Abigail Hannah "
               "Zoe Lily Grace Ella Maya Sarah Julia Priya Mei Fatima Aisha Leah Nora Claire Rachel "
               "Megan Jessica Lauren Kaitlyn Tyler Brandon Kyle Justin Dylan Connor Evan Marie Sophie").split()
LAST_NAMES = ("Smith Brown Tremblay Martin Roy Wilson MacDonald Gagnon Johnson Taylor Campbell Anderson "
              "Lee Leblanc Cote Wong Bouchard Gauthier Morin Lavoie Fortin Thompson White Young Clark "
              "Patel Singh Nguyen Chen Kim Garcia Miller Davis Moore Jackson Harris Lewis Walker Hall "
              "Allen King Wright Scott Green Baker Adams Nelson Hill Mitchell Roberts Carter Phillips "
              "Evans Turner Parker Collins Edwards Stewart Morris Murphy Cook Rogers Reid Fraser Ross "
              "Kelly Graham Murray Hamilton Sullivan Bell Ward Hughes Grant Cameron Ahmed Khan Sharma").split()
EMAIL_DOMAINS = ["gmail.com"] * 9 + ["outlook.com"] * 3 + ["hotmail.com"] * 3 + ["yahoo.ca", "yahoo.com",
                 "icloud.com", "icloud.com", "shaw.ca", "rogers.com", "sympatico.ca", "proton.me"]

ACQ_CHANNELS = ["Organic Search", "Direct", "Paid Search", "Paid Social", "Affiliate", "Referral"]
# channel share of new customers at start (2022-01) and end (2025-12)
ACQ_SHARE_START = np.array([.29, .16, .22, .15, .07, .11])
ACQ_SHARE_END = np.array([.23, .13, .20, .26, .09, .09])
# Cost per acquired customer (CAD) by year for paid channels (linear between mid-years)
CAC = {"Paid Search": [42, 47, 54, 58], "Paid Social": [36, 49, 71, 84], "Affiliate": [27, 29, 31, 33]}

CATEGORIES = {
    # name: (n_products, (price_lo, price_hi), base_return_rate, monthly seasonality Jan..Dec)
    "Outerwear":       (60, (129, 449), .115, [1.5, .9, .7, .55, .4, .3, .3, .45, .9, 1.5, 2.0, 2.1]),
    "Fleece & Midlayers": (45, (59, 169), .085, [1.2, .9, .8, .7, .55, .45, .45, .65, 1.1, 1.4, 1.6, 1.7]),
    "Base Layers":     (40, (39, 119), .065, [1.5, 1.1, .8, .55, .4, .3, .3, .4, .7, 1.2, 1.6, 1.8]),
    "Footwear":        (55, (109, 279), .145, [.6, .6, .9, 1.3, 1.5, 1.3, 1.1, 1.1, 1.3, 1.1, 1.0, 1.0]),
    "Camping":         (65, (39, 699), .050, [.35, .4, .7, 1.2, 1.9, 2.2, 1.9, 1.3, .8, .5, .7, .9]),
    "Packs & Bags":    (40, (45, 299), .060, [.6, .6, .8, 1.1, 1.4, 1.4, 1.3, 1.3, 1.1, .8, 1.1, 1.2]),
    "Accessories":     (45, (12, 79), .030, [.9, .7, .7, .8, .9, .9, .9, .9, .9, 1.0, 1.7, 2.3]),
}
PRODUCT_TYPES = {
    "Outerwear": ["Insulated Jacket", "Rain Shell", "Down Parka", "Softshell Jacket", "Synthetic Vest", "3-in-1 Jacket", "Down Hoody"],
    "Fleece & Midlayers": ["Fleece Pullover", "Grid Fleece Hoody", "Quarter-Zip", "High-Pile Fleece", "Merino Hoody"],
    "Base Layers": ["Merino Crew", "Merino Bottoms", "Synthetic Tee", "Midweight Zip-Neck", "Lightweight Tights"],
    "Footwear": ["Hiking Boot", "Trail Runner", "Approach Shoe", "Winter Boot", "Camp Sandal", "Mid Hiker GTX"],
    "Camping": ["2P Tent", "3P Tent", "Sleeping Bag -7C", "Sleeping Bag 0C", "Sleeping Pad", "Camp Stove", "Camp Chair", "Cookset", "Water Filter", "Hammock"],
    "Packs & Bags": ["Daypack 22L", "Daypack 30L", "Backpacking Pack 55L", "Backpacking Pack 65L", "Duffel 70L", "Hip Pack", "Travel Pack 40L"],
    "Accessories": ["Merino Socks", "Toque", "Insulated Gloves", "Sun Hoody", "Headlamp", "Trekking Poles", "Buff", "Water Bottle 1L"],
}
MODELS = ("Talon Basin Ridgecrest Tundra Kestrel Aspen Cascade Sentinel Granite Alpine Driftwood "
          "Summit Larch Hollow Fjord Bluebird Sawtooth Corrie Switchback Ptarmigan Moraine Scree Cairn "
          "Tamarack Selkirk Nahanni Kootenay Bugaboo Lynx Osprey Raven Glacier Torngat Muskoka Algonquin").split()
BRANDS = {"Ridgeline": .40, "Talus Gear": .12, "Summitcraft": .11, "Northbound": .10,
          "Cedar & Pine": .09, "Glacier Line": .09, "Boreal Works": .09}
COLORS = ["Black", "Forest", "Slate", "Rust", "Navy", "Sand", "Glacier Blue", "Ember", "Moss", "Charcoal"]

RETURN_REASONS_APPAREL = (["Too small", "Too large", "Not as described", "Defective", "Changed mind"], [.30, .25, .13, .07, .25])
RETURN_REASONS_GEAR = (["Not as described", "Defective", "Changed mind", "Too small", "Too large"], [.22, .26, .44, .04, .04])

PROMOS = []  # (start, end, code, pct)
for y in range(2022, 2026):
    bf = BLACK_FRIDAYS[y]
    PROMOS += [
        (date(y, 1, 10), date(y, 1, 31), f"WINTER25", .25),
        (date(y, 4, 20), date(y, 4, 30), "SPRING20", .20),
        (date(y, 8, 15), date(y, 8, 31), "SUMMER25", .25),
        (bf - timedelta(days=3), bf + timedelta(days=3), "BFCM30" if y < 2024 else "BFCM35", .30 if y < 2024 else .35),
        (date(y, 12, 26), date(y, 12, 31), "BOXING30", .30),
    ]
INFLUENCER_CODES = [("TRAILFAM35", .35), ("PEAKPACK40", .40), ("SENDIT30", .30), ("WILDER35", .35)]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def d2i(d: date) -> int:
    return (d - START).days


def i2d(i: int) -> date:
    return START + timedelta(days=int(i))


def lerp_by_date(points: list[tuple[date, float]], d: date) -> float:
    """Piecewise-linear interpolation over (date, value) points."""
    if d <= points[0][0]:
        return points[0][1]
    for (d0, v0), (d1, v1) in zip(points, points[1:]):
        if d0 <= d <= d1:
            t = (d - d0).days / max((d1 - d0).days, 1)
            return v0 + t * (v1 - v0)
    return points[-1][1]


def promo_on(d: date):
    for s, e, code, pct in PROMOS:
        if s <= d <= e:
            return code, pct
    return None


def price_ending(x: float) -> float:
    """Retail-style price ending (.99 / .95 / .00 for big tickets)."""
    if x >= 300:
        return float(round(x / 5) * 5 - 0.01)
    return float(math.floor(x) + (0.99 if x >= 20 else 0.95))


# ---------------------------------------------------------------------------
# Generator
# ---------------------------------------------------------------------------
class Generator:
    def __init__(self, seed: int):
        self.rng = np.random.default_rng(seed)
        self.days = [i2d(i) for i in range(N_DAYS)]
        self._build_day_multipliers()

    # ---- calendar -------------------------------------------------------
    def _build_day_multipliers(self):
        month_season = np.array([.85, .68, .78, .90, 1.02, 1.05, .95, .88, .92, 1.05, 1.30, 1.25])
        weekday = np.array([1.08, 1.06, 1.02, 1.00, .97, .92, .95])  # Mon..Sun
        m = np.empty(N_DAYS)
        promo_m = np.ones(N_DAYS)
        for i, d in enumerate(self.days):
            v = month_season[d.month - 1] * weekday[d.weekday()]
            bf = BLACK_FRIDAYS[d.year]
            off = (d - bf).days
            if off == 0:
                v *= 4.6
            elif off == 3:
                v *= 3.6          # Cyber Monday
            elif off in (1, 2):
                v *= 2.6
            elif -3 <= off <= -1:
                v *= 1.7          # early-access days
            elif 4 <= off <= 6:
                v *= 1.3
            if d.month == 12 and d.day in (24, 25):
                v *= .45
            if d.month == 12 and 26 <= d.day <= 31:
                v *= 1.6          # Boxing Week
            if d.month == 12 and 15 <= d.day <= 20:
                v *= 1.2          # last-chance gift shipping
            p = promo_on(d)
            if p and p[0] in ("SPRING20", "SUMMER25", "WINTER25"):
                v *= 1.35
            if p:
                promo_m[i] = 2.6  # deal-seeker boost
            m[i] = v
        self.day_mult = m / m.mean()
        self.promo_mult = promo_m
        # price-increase shock: Mar-May 2024 demand dip that fades
        shock = np.ones(N_DAYS)
        for i, d in enumerate(self.days):
            if PRICE_INCREASE_DATE <= d <= date(2024, 6, 15):
                k = (d - PRICE_INCREASE_DATE).days / 106
                shock[i] = 0.80 + 0.20 * k
        self.price_shock = shock

    # ---- products -------------------------------------------------------
    def make_products(self) -> pd.DataFrame:
        rng = self.rng
        rows, sku_n = [], 1
        brand_names, brand_w = list(BRANDS), np.array(list(BRANDS.values()))
        for cat, (n, (lo, hi), _, _) in CATEGORIES.items():
            for _ in range(n):
                brand = rng.choice(brand_names, p=brand_w / brand_w.sum())
                ptype = rng.choice(PRODUCT_TYPES[cat])
                model = rng.choice(MODELS)
                gender = rng.choice(["Men's", "Women's", "Unisex"], p=[.42, .40, .18]) \
                    if cat not in ("Camping", "Packs & Bags") else "Unisex"
                # log-uniform price within the category band
                price = price_ending(math.exp(rng.uniform(math.log(lo), math.log(hi))))
                margin = rng.uniform(.58, .66) if brand == "Ridgeline" else rng.uniform(.40, .48)
                launch = i2d(rng.integers(-900, N_DAYS - 120)) if rng.random() < .45 else date(2019, 1, 1) + timedelta(days=int(rng.integers(0, 1000)))
                if launch < date(2019, 1, 1):
                    launch = date(2019, 1, 1) + timedelta(days=int(rng.integers(0, 1000)))
                disc = None
                if rng.random() < .15:
                    disc = launch + timedelta(days=int(rng.integers(400, 1200)))
                    if disc > END:
                        disc = None
                rows.append(dict(
                    sku=f"RO-{cat[:3].upper()}-{sku_n:04d}",
                    product_name=f"{brand} {model} {gender + ' ' if gender != 'Unisex' else ''}{ptype}",
                    category=cat, brand=brand, gender=gender, color=rng.choice(COLORS),
                    list_price_cad=price, unit_cost_cad=round(price * (1 - margin), 2),
                    launch_date=launch, discontinued_date=disc,
                    popularity=float(rng.pareto(1.6) + .2), return_mult=float(rng.lognormal(0, .25)),
                ))
                sku_n += 1
        # The problem product (sizing defect) and its fixed v2
        for g in ("Men's", "Women's"):
            for v2 in (False, True):
                rows.append(dict(
                    sku=f"RO-OUT-{sku_n:04d}",
                    product_name=f"Ridgeline Cirque {g} Insulated Jacket{' v2' if v2 else ''}",
                    category="Outerwear", brand="Ridgeline", gender=g, color="Black" if g == "Men's" else "Glacier Blue",
                    list_price_cad=299.99 if not v2 else 309.99, unit_cost_cad=112.40 if not v2 else 118.10,
                    launch_date=date(2024, 9, 3) if not v2 else date(2025, 8, 18),
                    discontinued_date=date(2025, 8, 17) if not v2 else None,
                    popularity=9.0, return_mult=1.0,
                ))
                sku_n += 1
        p = pd.DataFrame(rows)
        p["is_cirque_v1"] = p.product_name.str.contains("Cirque") & ~p.product_name.str.endswith("v2")
        self.products = p
        return p

    def _catalog_index(self):
        """Per month: for each category, active product indices + weights."""
        p = self.products
        cats = list(CATEGORIES)
        self.cat_names = cats
        self.cat_season = np.array([CATEGORIES[c][3] for c in cats])  # (7,12)
        cat_share = np.array([.20, .14, .10, .17, .17, .10, .12])
        self.cat_share = cat_share
        self.month_catalog = {}
        months = pd.period_range("2022-01", "2025-12", freq="M")
        for mi, per in enumerate(months):
            mstart, mend = per.start_time.date(), per.end_time.date()
            per_cat = []
            for c in cats:
                mask = (p.category == c) & (p.launch_date <= mend) & (p.discontinued_date.isna() | (p.discontinued_date >= mstart))
                idx = np.flatnonzero(mask.values)
                w = p.popularity.values[idx].copy()
                # new launches ramp up over ~60 days
                age = np.array([(mend - p.launch_date.values[j]).days for j in idx])
                w *= np.clip(age / 60, .15, 1)
                per_cat.append((idx, w / w.sum()))
            self.month_catalog[mi] = per_cat

    def unit_price_cad(self, prod_idx: int, d: date) -> float:
        lp = self.products.list_price_cad.values[prod_idx]
        launch = self.products.launch_date.values[prod_idx]
        if d < PRICE_INCREASE_DATE and launch < PRICE_INCREASE_DATE:
            return price_ending(lp / PRICE_INCREASE)
        return float(lp)

    # ---- customers + orders --------------------------------------------
    def simulate(self):
        rng = self.rng
        self._catalog_index()
        base_points = [(date(2022, 1, 1), 610), (date(2022, 9, 1), 830), (date(2023, 6, 1), 1060),
                       (date(2024, 1, 1), 1070), (date(2024, 12, 1), 985), (date(2025, 12, 31), 900)]
        us_share_points = [(date(2022, 1, 1), .22), (date(2025, 12, 31), .34)]
        fx_points = [(date(2022, 1, 1), 1.265), (date(2022, 10, 15), 1.372), (date(2023, 7, 1), 1.322),
                     (date(2024, 1, 1), 1.345), (date(2024, 8, 1), 1.370), (date(2025, 1, 15), 1.438),
                     (date(2025, 6, 15), 1.369), (date(2025, 12, 31), 1.392)]
        self.fx_points = fx_points
        ca_codes = list(CA_REGIONS); ca_w = np.array([CA_REGIONS[c][1] for c in ca_codes]); ca_w /= ca_w.sum()
        us_codes = list(US_REGIONS); us_w = np.array([US_REGIONS[c][1] for c in us_codes]); us_w /= us_w.sum()

        customers, orders, items = [], [], []
        exp_new_by_channel = np.zeros((N_DAYS, len(ACQ_CHANNELS)))
        cust_id = 10001
        order_seq = 1000001
        mean_mult = self.day_mult.mean()
        m_max = (self.day_mult * self.promo_mult).max()

        for di, d in enumerate(self.days):
            t = di / (N_DAYS - 1)
            shares = ACQ_SHARE_START + t * (ACQ_SHARE_END - ACQ_SHARE_START)
            expected = lerp_by_date(base_points, d) / 30.4 * self.day_mult[di] * self.price_shock[di]
            exp_new_by_channel[di] = expected * shares
            n_new = rng.poisson(expected)
            for _ in range(n_new):
                ch = ACQ_CHANNELS[rng.choice(6, p=shares)]
                is_us = rng.random() < lerp_by_date(us_share_points, d)
                if is_us:
                    reg = us_codes[rng.choice(len(us_codes), p=us_w)]; country = "US"
                    city = rng.choice(US_REGIONS[reg][2])
                else:
                    reg = ca_codes[rng.choice(len(ca_codes), p=ca_w)]; country = "CA"
                    city = rng.choice(CA_REGIONS[reg][2])
                fn, ln = rng.choice(FIRST_NAMES), rng.choice(LAST_NAMES)
                birth_year = int(np.clip(rng.normal(1986, 11.5), 1945, 2006))
                cust = dict(customer_id=cust_id, first_name=fn, last_name=ln,
                            email=f"{fn.lower()}.{ln.lower()}{rng.integers(1, 999)}@{rng.choice(EMAIL_DOMAINS)}",
                            country=country, region=reg, city=city, birth_year=birth_year,
                            acquisition_channel=ch, marketing_opt_in=bool(rng.random() < .62),
                            first_order_day=di)
                # account may have been created before first purchase
                cust["signup_day"] = di - int(rng.integers(1, 75)) if rng.random() < .3 else di
                customers.append(cust)
                order_seq = self._customer_orders(cust, di, order_seq, orders, items, m_max, mean_mult)
                cust_id += 1

        # Registered-but-never-purchased accounts (~8%)
        n_browse = int(len(customers) * .085)
        for _ in range(n_browse):
            di = int(rng.integers(0, N_DAYS))
            d = self.days[di]
            is_us = rng.random() < lerp_by_date(us_share_points, d)
            if is_us:
                reg = us_codes[rng.choice(len(us_codes), p=us_w)]; country = "US"; city = rng.choice(US_REGIONS[reg][2])
            else:
                reg = ca_codes[rng.choice(len(ca_codes), p=ca_w)]; country = "CA"; city = rng.choice(CA_REGIONS[reg][2])
            fn, ln = rng.choice(FIRST_NAMES), rng.choice(LAST_NAMES)
            customers.append(dict(customer_id=cust_id, first_name=fn, last_name=ln,
                                  email=f"{fn.lower()}.{ln.lower()}{rng.integers(1, 999)}@{rng.choice(EMAIL_DOMAINS)}",
                                  country=country, region=reg, city=city,
                                  birth_year=int(np.clip(rng.normal(1986, 11.5), 1945, 2006)),
                                  acquisition_channel=rng.choice(ACQ_CHANNELS, p=[.35, .2, .15, .2, .05, .05]),
                                  marketing_opt_in=bool(rng.random() < .5), first_order_day=None, signup_day=di))
            cust_id += 1

        self.customers = customers
        self.orders = orders
        self.items = items
        self.exp_new_by_channel = exp_new_by_channel

    def _pick_items(self, di: int, n_items: int, deal: bool):
        rng = self.rng
        d = self.days[di]
        mi = (d.year - 2022) * 12 + d.month - 1
        cat_p = self.cat_share * self.cat_season[:, d.month - 1]
        cat_p = cat_p / cat_p.sum()
        out = []
        for _ in range(n_items):
            ci = rng.choice(len(cat_p), p=cat_p)
            idx, w = self.month_catalog[mi][ci]
            pi = int(idx[rng.choice(len(idx), p=w)])
            cat = self.cat_names[ci]
            if cat == "Accessories":
                qty = int(rng.choice([1, 2, 3, 4], p=[.68, .2, .08, .04]))
            elif cat == "Base Layers":
                qty = int(rng.choice([1, 2], p=[.85, .15]))
            else:
                qty = 1
            out.append((pi, qty))
        return out

    def _ship(self, di: int, country: str, region: str):
        """Return (carrier, ship_day, delivery_day, delayed_flag)."""
        rng = self.rng
        d = self.days[di]
        bf = BLACK_FRIDAYS[d.year]
        peak = 0 <= (d - bf).days <= 10 or (d.month == 12 and d.day <= 22)
        ship_lag = int(rng.choice([0, 1, 1, 2, 2, 3])) + (int(rng.integers(1, 4)) if peak else 0)
        if country == "CA":
            carrier = rng.choice(["Maple Freight", "NorthStar Parcel", "SwiftShip"], p=[.46, .38, .16])
            if region in WEST_CA:
                transit = rng.integers(3, 7)
            elif region in ("ON", "QC"):
                transit = rng.integers(1, 4)
            else:
                transit = rng.integers(3, 8)
            if carrier == "Maple Freight" and region in WEST_CA and INCIDENT_START <= d <= INCIDENT_END:
                transit = int(rng.integers(8, 19))   # the incident
        else:
            carrier = rng.choice(["SwiftShip", "Coastal Express"], p=[.62, .38])
            transit = rng.integers(4, 10)
        transit = int(transit) + (int(rng.integers(0, 3)) if peak else 0)
        ship_day = di + ship_lag
        deliver_day = ship_day + transit
        return carrier, ship_day, deliver_day, transit >= 9

    def _customer_orders(self, cust, first_di, order_seq, orders, items, m_max, mean_mult):
        rng = self.rng
        ch = cust["acquisition_channel"]
        d0 = self.days[first_di]
        # --- first-order discount ---
        promo = promo_on(d0)
        code, pct = (None, 0.0)
        if ch == "Paid Social" and rng.random() < (.32 if d0.year < 2024 else .50):
            code, pct = INFLUENCER_CODES[rng.integers(len(INFLUENCER_CODES))]
        elif ch == "Affiliate" and rng.random() < .40:
            code, pct = ("AFFILIATE20", .20)
        elif promo and rng.random() < .80:
            code, pct = promo
        elif rng.random() < .28:
            code, pct = ("WELCOME10", .10)
        deep = pct >= .30
        # --- latent repeat behaviour ---
        lam = rng.gamma(0.9, 1.0) * 1.15                    # repeat orders / year while active
        lam *= {"Organic Search": 1.15, "Direct": 1.35, "Paid Search": 1.0, "Paid Social": .80,
                "Affiliate": .80, "Referral": 1.25}[ch]
        churn_mean = 2.6
        if deep:
            lam *= .42; churn_mean = 1.15
        elif pct >= .20:
            lam *= .80; churn_mean = 2.0
        deal_seeker = deep or (pct >= .20 and rng.random() < .5)
        churn_day = first_di + int(rng.exponential(churn_mean * 365)) + 30

        di = first_di
        is_first = True
        while True:
            if not is_first:
                p = promo_on(self.days[di])
                code, pct = (None, 0.0)
                if p and rng.random() < (.85 if deal_seeker else .45):
                    code, pct = p
                elif cust["marketing_opt_in"] and rng.random() < .06:
                    code, pct = ("LOYALTY15", .15)
            order_seq, delayed = self._emit_order(cust, di, code, pct, is_first, order_seq, orders, items)
            if delayed:
                # a badly delayed order damages the relationship
                lam *= .40
                if rng.random() < .45:
                    churn_day = min(churn_day, di + int(rng.exponential(90)) + 10)
            is_first = False
            # --- next order via thinned Poisson process ---
            rate = lam / 365 * m_max / mean_mult
            while True:
                gap = int(rng.exponential(1 / max(rate, 1e-6))) + 1
                di = di + max(gap, 6)
                if di >= N_DAYS or di > churn_day:
                    return order_seq
                accept = self.day_mult[di] * (self.promo_mult[di] if deal_seeker else 1.0) \
                    * (0.6 if deal_seeker and self.promo_mult[di] == 1 else 1.0) * self.price_shock[di] / m_max
                if rng.random() < accept:
                    break

    def _emit_order(self, cust, di, code, pct, is_first, order_seq, orders, items):
        rng = self.rng
        d = self.days[di]
        hour = int(rng.choice(24, p=self._hour_p()))
        ts = datetime(d.year, d.month, d.day, hour, int(rng.integers(0, 60)), int(rng.integers(0, 60)))
        bfcm = 0 <= (d - BLACK_FRIDAYS[d.year]).days <= 3
        n_items = int(rng.choice([1, 2, 3, 4, 5], p=[.52, .28, .12, .05, .03] if not bfcm else [.40, .30, .17, .08, .05]))
        picks = self._pick_items(di, n_items, bool(code))
        country = cust["country"]
        fx = lerp_by_date(self.fx_points, d) * (1 + rng.normal(0, .002))
        carrier, ship_day, deliver_day, delayed = self._ship(di, country, cust["region"])
        t = di / N_DAYS
        device = rng.choice(["Web Desktop", "Web Mobile", "Mobile App"], p=[.52 - .17 * t, .38 + .05 * t, .10 + .12 * t])

        status = "Delivered"
        if rng.random() < .019:
            status = "Cancelled"
        oid = f"RO{order_seq}"
        subtotal = disc_total = 0.0
        for line, (pi, qty) in enumerate(picks, start=1):
            price_cad = self.unit_price_cad(pi, d)
            unit = price_cad if country == "CA" else price_ending(price_cad / 1.36 * 1.04)
            disc = round(unit * qty * pct, 2)
            subtotal += unit * qty; disc_total += disc
            items.append(dict(order_id=oid, line_number=line, product_idx=pi, quantity=qty,
                              unit_price=unit, discount_amount=disc, order_day=di,
                              deliver_day=deliver_day, status=status, delayed=delayed,
                              discount_pct=pct, country=country))
        free_ship_threshold = 99 if country == "CA" else 75
        ship_fee = 0.0 if (subtotal - disc_total) >= free_ship_threshold else (9.95 if country == "CA" else 7.95)
        if status == "Cancelled":
            ship_day = deliver_day = None
        elif deliver_day is not None and deliver_day >= N_DAYS:
            status = "Shipped" if ship_day < N_DAYS else "Processing"
            deliver_day = None
            if ship_day >= N_DAYS:
                ship_day = None
        orders.append(dict(order_id=oid, customer_id=cust["customer_id"], order_ts=ts, device=device,
                           currency="CAD" if country == "CA" else "USD", discount_code=code,
                           subtotal=round(subtotal, 2), discount_total=round(disc_total, 2), shipping_fee=ship_fee,
                           order_total=round(subtotal - disc_total + ship_fee, 2), carrier=carrier if status != "Cancelled" else None,
                           ship_day=ship_day, deliver_day=deliver_day, status=status,
                           ship_country=country, ship_region=cust["region"], is_first=is_first, fx=fx))
        return order_seq + 1, (delayed and status != "Cancelled")

    _hp = None

    def _hour_p(self):
        if self._hp is None:
            h = np.array([.8, .5, .3, .2, .2, .3, .8, 1.5, 2.4, 3.0, 3.4, 3.8, 4.3, 4.1, 3.7, 3.5, 3.5, 3.7,
                          4.2, 5.0, 5.6, 5.4, 4.0, 2.1])
            Generator._hp = h / h.sum()
        return self._hp

    # ---- returns ----------------------------------------------------------
    def make_returns(self):
        rng = self.rng
        p = self.products
        cat_base = {c: v[2] for c, v in CATEGORIES.items()}
        rows = []
        rid = 500001
        apparel = {"Outerwear", "Fleece & Midlayers", "Base Layers", "Footwear"}
        for it in self.items:
            if it["status"] != "Delivered" or it["deliver_day"] is None:
                continue
            pi = it["product_idx"]
            cat = p.category.values[pi]
            rate = cat_base[cat] * p.return_mult.values[pi]
            if it["discount_pct"] >= .30:
                rate *= 1.25           # impulse buys come back more often
            if it["country"] == "US":
                rate *= 1.1
            cirque = p.is_cirque_v1.values[pi]
            if cirque:
                rate = .36
            if it["delayed"]:
                rate *= 1.5
            if rng.random() >= rate:
                continue
            if cirque:
                reason = rng.choice(["Too small", "Too large", "Changed mind", "Defective"], p=[.72, .04, .16, .08])
            elif it["delayed"] and rng.random() < .45:
                reason = "Arrived too late"
            else:
                opts, w = RETURN_REASONS_APPAREL if cat in apparel else RETURN_REASONS_GEAR
                reason = rng.choice(opts, p=w)
            ret_day = it["deliver_day"] + int(np.clip(rng.lognormal(2.3, .55), 2, 45))
            if ret_day >= N_DAYS:
                continue
            qty = it["quantity"] if it["quantity"] == 1 or rng.random() < .7 else int(rng.integers(1, it["quantity"]))
            paid_per_unit = it["unit_price"] - it["discount_amount"] / it["quantity"]
            refund = round(paid_per_unit * qty, 2)
            status = "Refunded" if ret_day < N_DAYS - 10 or rng.random() < .4 else "Pending"
            rows.append(dict(return_id=f"RT{rid}", order_id=it["order_id"], line_number=it["line_number"],
                             return_day=ret_day, quantity_returned=qty, reason=reason,
                             refund_amount=refund if status == "Refunded" else None, return_status=status))
            rid += 1
        self.returns = rows

    # ---- marketing ------------------------------------------------------
    def make_marketing(self):
        rng = self.rng
        rows = []
        cpm = {"Paid Search": 24, "Paid Social": 9.5, "Affiliate": 6.0, "Email": 0.0}
        ctr = {"Paid Search": .042, "Paid Social": .009, "Affiliate": .006, "Email": 0.0}
        for di, d in enumerate(self.days):
            yr = d.year - 2022
            for ch in ("Paid Search", "Paid Social", "Affiliate"):
                k = ACQ_CHANNELS.index(ch)
                # cost per acquisition interpolated between mid-year anchor points
                pts = [(date(2022 + i, 7, 1), v) for i, v in enumerate(CAC[ch])]
                cac = lerp_by_date(pts, d)
                spend = self.exp_new_by_channel[di, k] * cac * rng.lognormal(0, .12)
                if ch == "Paid Social" and d.year >= 2024:
                    cpm_t = cpm[ch] * (1 + .18 * (yr - 1))
                else:
                    cpm_t = cpm[ch] * (1 + .06 * yr)
                impressions = int(spend / cpm_t * 1000 * rng.lognormal(0, .05))
                clicks = int(impressions * ctr[ch] * rng.lognormal(0, .08))
                rows.append(dict(spend_date=d, channel=ch, spend=round(spend, 2), impressions=impressions, clicks=clicks))
            # email: platform + agency cost, sends spike around promos
            sends = int((18000 + 9000 * di / N_DAYS) * (2.5 if promo_on(d) else 1) * (0 if d.weekday() == 6 else 1))
            rows.append(dict(spend_date=d, channel="Email", spend=round(95 + 30 * di / N_DAYS + sends * .0012, 2),
                             impressions=sends, clicks=int(sends * rng.uniform(.018, .028))))
        self.marketing = rows


# ---------------------------------------------------------------------------
# Messy export layer: turn clean simulation into realistic raw extracts
# ---------------------------------------------------------------------------
def messy_region(rng, code: str, country: str) -> str:
    name = (CA_REGIONS if country == "CA" else US_REGIONS)[code][0]
    r = rng.random()
    if r < .70:
        return code
    if r < .88:
        return name
    if r < .93:
        return name.lower()
    if r < .97:
        return f" {code.lower()} "
    return {"ON": "Ont.", "QC": "Que.", "BC": "B.C.", "AB": "Alta.", "NS": "N.S.", "MB": "Man.",
            "SK": "Sask.", "CA": "Calif.", "WA": "Wash.", "CO": "Colo."}.get(code, code)


def write_outputs(g: Generator, out: Path, rng):
    out.mkdir(parents=True, exist_ok=True)
    p = g.products

    # Order IDs are issued chronologically by the order system: renumber them
    ordered = sorted(g.orders, key=lambda r: r["order_ts"])
    remap = {r["order_id"]: f"RO{1000001 + i}" for i, r in enumerate(ordered)}
    for coll in (g.orders, g.items, g.returns):
        for r in coll:
            r["order_id"] = remap[r["order_id"]]

    # ---------------- products ----------------
    prod = p[["sku", "product_name", "category", "brand", "gender", "color", "list_price_cad",
              "unit_cost_cad", "launch_date", "discontinued_date"]].copy()
    m = rng.random(len(prod))
    prod.loc[m < .04, "category"] = prod.loc[m < .04, "category"].str.upper()
    prod.loc[(m >= .04) & (m < .07), "category"] = prod.loc[(m >= .04) & (m < .07), "category"] + " "
    prod.loc[(m >= .07) & (m < .10), "product_name"] = "  " + prod.loc[(m >= .07) & (m < .10), "product_name"]
    prod.to_csv(out / "products.csv", index=False)
    sku_of = p.sku.values

    # ---------------- customers ----------------
    cust = pd.DataFrame(g.customers)
    cust["signup_date"] = [i2d(max(s, -60)) for s in cust.signup_day]
    # duplicate accounts: same person re-registered later with different email casing
    dup_src = cust[cust.first_order_day.notna()].sample(frac=.018, random_state=1)
    dups = dup_src.copy()
    next_id = cust.customer_id.max() + 1
    dups["customer_id"] = range(next_id, next_id + len(dups))
    dups["signup_date"] = [i2d(min(int(f) + int(rng.integers(30, 500)), N_DAYS - 1)) for f in dups.first_order_day]
    dups["email"] = [e.upper() if rng.random() < .5 else e.capitalize() + " " for e in dups.email]
    dup_map = dict(zip(dup_src.customer_id, zip(dups.customer_id, dups.signup_date)))
    # QA / test accounts
    test = pd.DataFrame([dict(customer_id=next_id + len(dups) + i, first_name="Test", last_name=f"User{i}",
                              email=f"qa+{i}@test.ridgelineoutfitters.com", country="CA", region="ON", city="Toronto",
                              birth_year=None, acquisition_channel="Direct", marketing_opt_in=False,
                              signup_date=i2d(int(rng.integers(0, N_DAYS)))) for i in range(25)])
    cust = pd.concat([cust, dups, test], ignore_index=True)
    cust["province_state"] = [messy_region(rng, r, c) for r, c in zip(cust.region, cust.country)]
    cust.loc[cust.first_name == "Test", "province_state"] = "ON"
    # email issues
    e = rng.random(len(cust))
    cust.loc[e < .022, "email"] = None
    cust.loc[(e >= .022) & (e < .05), "email"] = "  " + cust.loc[(e >= .022) & (e < .05), "email"].astype(str)
    # birth year issues
    b = rng.random(len(cust))
    cust["birth_year"] = cust.birth_year.astype("Int64")
    cust.loc[b < .21, "birth_year"] = pd.NA
    cust.loc[(b >= .21) & (b < .214), "birth_year"] = 1900
    cust.loc[(b >= .214) & (b < .216), "birth_year"] = 2024
    # mixed date formats from a legacy CRM migration (accounts created before 2023-03)
    def fmt_signup(d):
        if d < date(2023, 3, 1) and rng.random() < .35:
            return d.strftime("%m/%d/%Y")
        return d.isoformat()
    cust["signup_date"] = [fmt_signup(d) for d in cust.signup_date]
    cust["country"] = [c if rng.random() > .03 else {"CA": "Canada", "US": "USA"}[c] for c in cust.country]
    cust = cust[["customer_id", "first_name", "last_name", "email", "signup_date", "country", "province_state",
                 "city", "birth_year", "acquisition_channel", "marketing_opt_in"]]
    cust = cust.sample(frac=1, random_state=3).sort_values("customer_id")
    cust.to_csv(out / "customers.csv", index=False)

    # ---------------- orders ----------------
    o = pd.DataFrame(g.orders)
    # route some later orders of duplicated customers to their duplicate account
    for src, (dup_id, dup_signup) in dup_map.items():
        ds = pd.Timestamp(dup_signup)
        mask = (o.customer_id == src) & (o.order_ts >= ds)
        sel = o.index[mask]
        if len(sel):
            take = sel[rng.random(len(sel)) < .7]
            o.loc[take, "customer_id"] = dup_id
    o["ship_date"] = [i2d(x).isoformat() if pd.notna(x) else None for x in o.ship_day]
    o["delivered_date"] = [i2d(x).isoformat() if pd.notna(x) else None for x in o.deliver_day]
    # missing delivery scans on delivered orders
    miss = (o.status == "Delivered") & (rng.random(len(o)) < .018)
    o.loc[miss, "delivered_date"] = None
    # currency label chaos
    def cur(c):
        r = rng.random()
        if r < .9:
            return c
        if r < .95:
            return c.lower()
        if r < .98:
            return {"CAD": "CA$", "USD": "US$"}[c]
        return None if c == "CAD" else "usd"   # blanks are almost always CAD (legacy default)
    o["currency"] = [cur(c) for c in o.currency]
    o.loc[rng.random(len(o)) < .008, "device"] = None
    o["order_ts"] = o.order_ts.dt.strftime("%Y-%m-%d %H:%M:%S")
    o["order_status"] = o.status
    # test orders
    test_ids = test.customer_id.values
    tests = []
    for i in range(140):
        di = int(rng.integers(0, N_DAYS))
        tests.append(dict(order_id=f"RO{9000000 + i}", customer_id=int(rng.choice(test_ids)),
                          order_ts=f"{i2d(di).isoformat()} {rng.integers(9, 17):02d}:{rng.integers(0, 60):02d}:00",
                          device="Web Desktop", currency="CAD", discount_code=rng.choice(["QA100", None]),
                          subtotal=0.01, discount_total=0.0, shipping_fee=0.0, order_total=0.01, carrier=None,
                          ship_date=None, delivered_date=None, order_status="Delivered", ship_country="CA", ship_region="ON"))
    cols = ["order_id", "customer_id", "order_ts", "device", "currency", "discount_code", "subtotal",
            "discount_total", "shipping_fee", "order_total", "carrier", "ship_date", "delivered_date",
            "order_status", "ship_country", "ship_region"]
    o = pd.concat([o[cols], pd.DataFrame(tests)[cols]], ignore_index=True)
    # ingestion retries create exact duplicate rows
    dup_rows = o.sample(frac=.006, random_state=5)
    o = pd.concat([o, dup_rows]).sort_values("order_ts", kind="stable").reset_index(drop=True)
    o.to_csv(out / "orders.csv", index=False)

    # ---------------- order_items ----------------
    it = pd.DataFrame(g.items)
    it["sku"] = sku_of[it.product_idx.values]
    it["unit_price"] = it.unit_price.round(2)
    r = rng.random(len(it))
    it.loc[r < .0006, "unit_price"] = (it.loc[r < .0006, "unit_price"] * 100).round(2)  # cents entered as dollars
    it.loc[(r >= .0006) & (r < .0016), "quantity"] = -it.loc[(r >= .0006) & (r < .0016), "quantity"]
    it["discount_amount"] = it.discount_amount.astype(object)
    nodisc = (it.discount_pct == 0) & (rng.random(len(it)) < .35)
    it.loc[nodisc, "discount_amount"] = None       # null instead of 0 when no code used
    test_items = pd.DataFrame([dict(order_id=x["order_id"], line_number=1, sku=sku_of[int(rng.integers(len(sku_of)))],
                                    quantity=1, unit_price=0.01, discount_amount=0) for x in tests])
    it = pd.concat([it[["order_id", "line_number", "sku", "quantity", "unit_price", "discount_amount"]], test_items],
                   ignore_index=True)
    it = it.sort_values(["order_id", "line_number"], kind="stable").reset_index(drop=True)
    it.insert(0, "order_item_id", range(1, len(it) + 1))
    it.to_csv(out / "order_items.csv", index=False)

    # ---------------- returns ----------------
    rt = pd.DataFrame(g.returns)
    rt = rt.sort_values(["return_day", "order_id"], kind="stable").reset_index(drop=True)
    rt["return_id"] = [f"RT{500001 + i}" for i in range(len(rt))]
    rt["return_date"] = [i2d(x).isoformat() for x in rt.return_day]
    # a few orphans (returns for orders not in this extract) and bad dates
    orphan = rt.sample(n=40, random_state=7).copy()
    orphan["order_id"] = [f"RO{x}" for x in rng.integers(500000, 900000, 40)]
    orphan["return_id"] = [f"RT{900001 + i}" for i in range(40)]
    rt = pd.concat([rt, orphan], ignore_index=True)
    bad = rt.sample(n=25, random_state=8).index
    rt.loc[bad, "return_date"] = "1970-01-01"
    rt["reason"] = [x if rng.random() > .05 else x.upper().replace(" ", "_") for x in rt.reason]
    rt = rt[["return_id", "order_id", "line_number", "return_date", "quantity_returned", "reason",
             "refund_amount", "return_status"]]
    rt.to_csv(out / "returns.csv", index=False)

    # ---------------- marketing_spend ----------------
    mk = pd.DataFrame(g.marketing)
    variants = {"Paid Social": ["Paid Social", "paid_social", "Meta/IG"], "Paid Search": ["Paid Search", "paid_search", "Google Ads"],
                "Affiliate": ["Affiliate"], "Email": ["Email", "email"]}
    mk["channel"] = [ch if rng.random() < .9 else rng.choice(variants[ch]) for ch in mk.channel]
    # reporting gaps: a few days missing from the ad-platform export
    gaps = rng.random(len(mk)) < .006
    mk = mk[~gaps]
    mk.to_csv(out / "marketing_spend.csv", index=False)

    # ---------------- fx_rates (monthly avg USD->CAD) ----------------
    months = pd.period_range("2022-01", "2025-12", freq="M")
    fx = [dict(month=per.start_time.date().isoformat(), currency="USD",
               rate_to_cad=round(lerp_by_date(g.fx_points, per.start_time.date() + timedelta(days=14)), 4)) for per in months]
    pd.DataFrame(fx).to_csv(out / "fx_rates.csv", index=False)

    return {f.name: sum(1 for _ in open(f)) - 1 for f in sorted(out.glob("*.csv"))}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--out", type=Path, default=Path(__file__).resolve().parents[1] / "data" / "raw")
    args = ap.parse_args()
    g = Generator(args.seed)
    g.make_products()
    g.simulate()
    g.make_returns()
    g.make_marketing()
    counts = write_outputs(g, args.out, np.random.default_rng(args.seed + 1))
    for k, v in counts.items():
        print(f"{k:<22}{v:>10,} rows")


if __name__ == "__main__":
    main()
