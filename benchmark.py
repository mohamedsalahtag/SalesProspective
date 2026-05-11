"""Phase 2 benchmark â€” pivot latency on 5M rows."""
import time
import engine

PARQUET = "data/sales_5m.parquet"

con = engine.connect()
print("Loading 5M rows into DuckDB...")
t0 = time.perf_counter()
schema, n_rows = engine.load_file(con, PARQUET)
load_ms = (time.perf_counter() - t0) * 1000
print(f"  Loaded {n_rows:,} rows in {load_ms:.0f} ms\n")

# (label, rows_dim, cols_dim, value_col, agg, filters, date_grains)
TESTS = [
    ("Revenue by region",          "region",           None,               "revenue",   "SUM",   {},                 {}),
    ("Revenue by category",        "product_category", None,               "revenue",   "SUM",   {},                 {}),
    ("Revenue by channel",         "channel",          None,               "revenue",   "SUM",   {},                 {}),
    ("Revenue: region أ— category", "region",           "product_category", "revenue",   "SUM",   {},                 {}),
    ("Avg price: category أ— chan", "product_category", "channel",          "unit_price","AVG",   {},                 {}),
    ("Count by country",           "country",          None,               "revenue",   "COUNT", {},                 {}),
    ("Revenue by year",            "date",             None,               "revenue",   "SUM",   {},                 {"date": "Year"}),
    ("Revenue: year أ— region",     "date",             "region",           "revenue",   "SUM",   {},                 {"date": "Year"}),
    ("Revenue: month أ— category",  "date",             "product_category", "revenue",   "SUM",   {},                 {"date": "Month"}),
    ("Filtered: USA rev by cat",   "product_category", None,               "revenue",   "SUM",   {"country":["USA"]},{}),
]


def run_all(label_prefix=""):
    results = []
    for label, rd, cd, val, agg, filt, grains in TESTS:
        where = engine.build_where(filt)
        t0 = time.perf_counter()
        pivot = engine.run_pivot(con, rd, cd, val, agg, where, grains)
        ms = (time.perf_counter() - t0) * 1000
        cells = pivot.shape[0] * pivot.shape[1]
        results.append((label, ms, cells))
    return results


print("Warm-up run (results discarded)...")
run_all()

print("\nBenchmark run:")
print(f"  {'Test':<35} {'ms':>8}  {'cells out':>10}  {'target':>8}")
print("  " + "-" * 68)
results = run_all()
for label, ms, cells in results:
    status = "âœ“" if ms < 200 else "âœ—"
    print(f"  {label:<35} {ms:>8.1f}  {cells:>10,}  {status}")

all_ms = [ms for _, ms, _ in results]
print("  " + "-" * 68)
print(f"  {'Median':<35} {sorted(all_ms)[len(all_ms)//2]:>8.1f}")
print(f"  {'Max':<35} {max(all_ms):>8.1f}")
passed = sum(1 for ms in all_ms if ms < 200)
print(f"\n  {passed}/{len(all_ms)} queries under 200 ms  "
      f"({'PASS' if passed == len(all_ms) else 'PARTIAL â€” see above'})")
print(f"\n  Initial load time: {load_ms:.0f} ms  (one-time, then cached)")

