"""Generate 5M-row synthetic sales dataset as Parquet for Phase 2 stress test."""
import numpy as np
import pandas as pd
from pathlib import Path

RNG = np.random.default_rng(42)
N = 5_000_000

REGIONS    = ["North", "South", "East", "West", "Central"]
COUNTRIES  = ["USA", "UK", "Germany", "France", "Canada", "Australia", "Japan", "Brazil"]
CATEGORIES = ["Electronics", "Clothing", "Food & Beverage", "Home & Garden",
               "Sports", "Automotive", "Health & Beauty", "Books & Media"]
CHANNELS   = ["Online", "Retail", "Wholesale", "Direct"]
SALESPEOPLE = [f"Rep_{i:03d}" for i in range(1, 51)]

PRODUCTS = {
    "Electronics":      ["Laptop", "Phone", "Tablet", "Monitor", "Headphones"],
    "Clothing":         ["Shirt", "Jacket", "Trousers", "Shoes", "Hat"],
    "Food & Beverage":  ["Coffee", "Tea", "Snacks", "Beverages", "Dairy"],
    "Home & Garden":    ["Furniture", "Tools", "Lighting", "Decor", "Plants"],
    "Sports":           ["Equipment", "Apparel", "Footwear", "Accessories", "Nutrition"],
    "Automotive":       ["Parts", "Accessories", "Fluids", "Tools", "Electronics"],
    "Health & Beauty":  ["Skincare", "Supplements", "Haircare", "Makeup", "Wellness"],
    "Books & Media":    ["Books", "Music", "Movies", "Games", "Software"],
}

BASE_PRICES = {
    "Electronics": (200, 1500), "Clothing": (20, 200),
    "Food & Beverage": (5, 50),  "Home & Garden": (30, 500),
    "Sports": (15, 300),         "Automotive": (10, 400),
    "Health & Beauty": (8, 120), "Books & Media": (5, 80),
}

print(f"Generating {N:,} rows...")

cat_idx   = RNG.integers(0, len(CATEGORIES), N)
categories = np.array(CATEGORIES)[cat_idx]

products = np.array([
    PRODUCTS[CATEGORIES[c]][RNG.integers(0, 5)]
    for c in cat_idx
])

lo = np.array([BASE_PRICES[CATEGORIES[c]][0] for c in cat_idx], dtype=float)
hi = np.array([BASE_PRICES[CATEGORIES[c]][1] for c in cat_idx], dtype=float)
unit_price = np.round(lo + RNG.random(N) * (hi - lo), 2)
units_sold = RNG.integers(1, 50, N)
revenue    = np.round(unit_price * units_sold, 2)
cost       = np.round(revenue * (0.4 + RNG.random(N) * 0.3), 2)
profit     = np.round(revenue - cost, 2)

dates = pd.date_range("2020-01-01", "2025-12-31", periods=N)
dates = dates[RNG.integers(0, len(dates), N)]

df = pd.DataFrame({
    "date":             dates,
    "region":           np.array(REGIONS)[RNG.integers(0, len(REGIONS), N)],
    "country":          np.array(COUNTRIES)[RNG.integers(0, len(COUNTRIES), N)],
    "product_category": categories,
    "product":          products,
    "channel":          np.array(CHANNELS)[RNG.integers(0, len(CHANNELS), N)],
    "salesperson":      np.array(SALESPEOPLE)[RNG.integers(0, len(SALESPEOPLE), N)],
    "units_sold":       units_sold,
    "unit_price":       unit_price,
    "revenue":          revenue,
    "cost":             cost,
    "profit":           profit,
})

out = Path(__file__).parent / "data" / "sales_5m.parquet"
df.to_parquet(out, index=False, engine="pyarrow", compression="snappy")
print(f"Saved {out}  ({out.stat().st_size / 1e6:.1f} MB)")
print(df.dtypes)
