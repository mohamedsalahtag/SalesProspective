# Sales Prospective

Interactive pivot-table & dashboard app for sales data. DuckDB-backed,
designed to handle millions of rows on a laptop and serve many concurrent
users when deployed.

---

## Phase 1 — Quick Start (Windows)

### Step 1 — Install Python (one-time, ~5 minutes)

Download from <https://www.python.org/downloads/>. **Tick "Add Python to PATH"** during install.

### Step 2 — Double-click `run.bat`

That's it. The first run auto-installs everything (creates an isolated
virtual environment, downloads dependencies, then launches the app).
Subsequent double-clicks just launch the app — no install repeats.

Your browser opens at <http://localhost:8501>.

### Your data

`sales.xlsx` is already in `data/` as a starter. Replace it with your own
file at any time — the app picks up file changes automatically. You can
also point at any other path from the sidebar.

### Manual run (optional)

If you'd rather skip the batch files:

```cmd
.venv\Scripts\streamlit run app.py
```

---

## What you can do

- **Rows / Columns / Value / Aggregation** — drag-and-drop-like pivot configuration
- **Filters** — multi-select on any low-cardinality column
- **Date granularity** — group dates by Day / Month / Quarter / Year
- **Auto chart** — bar / line / area / heatmap chosen from your pivot shape
- **Live response time** — every query shows its DuckDB latency in ms

When `sales.xlsx` changes on disk, the app reloads automatically on the
next interaction.

---

## Architecture

```
┌──────────────┐    SQL     ┌──────────┐    Excel/SQL    ┌────────────┐
│  Streamlit   │  ───────►  │  DuckDB  │  ────────────►  │   Source   │
│     UI       │            │ (engine) │                 │ xlsx / DB  │
└──────┬───────┘            └──────────┘                 └────────────┘
       │ Plotly
       ▼
   Interactive
   pivot + chart
```

- **DuckDB** is an embedded columnar OLAP engine — same family as Power BI's
  VertiPaq. Pivots on millions of rows finish in tens of milliseconds.
- **Streamlit** is the UI layer. Easy to extend, easy to swap for a React
  frontend later when going production-grade.
- **Plotly** renders the charts; works in both Streamlit and any future
  React frontend without rewriting chart code.

---

## Roadmap

| Phase | Goal | Status |
|-------|------|--------|
| 1 | Local MVP — Excel input, pivot UI, charts | ✅ Done |
| 2 | Stress test at 5M rows — confirm <200 ms pivots | ⏭ Next |
| 3 | SQL Server / Postgres source — swappable via config | Planned |
| 4 | Multi-user deployment — FastAPI + React + Docker + auth | Planned |

---

## File layout

```
SalesProspective/
├── app.py              # Streamlit UI
├── engine.py           # DuckDB connection + pivot logic
├── requirements.txt
├── setup.bat           # One-time installer (auto-called by run.bat)
├── run.bat             # Windows launcher (double-click to start)
├── README.md
└── data/
    └── sales.xlsx      # Your source file
```

---

## Troubleshooting

- **`setup.bat` says "Python is not installed or not on PATH"** → install
  Python from python.org and tick "Add Python to PATH" during install.
- **"streamlit is not recognized"** → run `setup.bat` first; it creates the
  isolated environment that holds streamlit.
- **"File not found" in the sidebar** → check the path. The default is
  `<project>/data/sales.xlsx`.
- **App is slow on a very large file** → first load reads the whole xlsx
  into DuckDB; subsequent pivots are instant. For files > 1M rows, move to
  Parquet or a database (Phase 3).
- **Re-install dependencies** → delete the `.venv` folder, then double-click
  `run.bat` again.
