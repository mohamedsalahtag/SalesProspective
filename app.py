"""Sales Prospective — interactive pivot UI for sales data."""
import io
import json
import time
from pathlib import Path

import openpyxl
import pandas as pd
import streamlit as st
import plotly.express as px
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

import engine

st.set_page_config(
    page_title="Sales Prospective",
    layout="wide",
    page_icon="📊",
    initial_sidebar_state="collapsed",
)

st.title("📊 Sales Prospective")

DATA_DIR         = Path(__file__).parent / "data"
SAP_CONFIG       = DATA_DIR / "sap_config.json"
SAP_PARQUET      = DATA_DIR / "sap_data.parquet"
PERSPECTIVES_FILE = DATA_DIR / "perspectives.json"
SAP_ACTIVE       = SAP_CONFIG.exists() and SAP_PARQUET.exists()


@st.cache_resource
def get_con():
    return engine.connect()


@st.cache_data(show_spinner="Loading data...")
def load(path: str, mtime: float):
    return engine.load_file(get_con(), path)


def load_perspectives() -> dict:
    if PERSPECTIVES_FILE.exists():
        try:
            return json.loads(PERSPECTIVES_FILE.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def save_perspectives(p: dict):
    DATA_DIR.mkdir(exist_ok=True)
    PERSPECTIVES_FILE.write_text(
        json.dumps(p, indent=2, ensure_ascii=False), encoding="utf-8"
    )


# ── Sidebar: data source ─────────────────────────────────────────────────────
with st.sidebar:
    st.header("Data source")

    if SAP_ACTIVE:
        sap_cfg = json.loads(SAP_CONFIG.read_text(encoding="utf-8"))
        st.success(f"SAP: {sap_cfg.get('entity_set', 'CDS view')}")
        st.caption(str(SAP_PARQUET))
        path = str(SAP_PARQUET)
        if st.button("Disconnect SAP / show all sources"):
            SAP_CONFIG.unlink(missing_ok=True)
            st.rerun()
    else:
        PRESETS = {}
        if (DATA_DIR / "sales.xlsx").exists():
            PRESETS["Demo — sales.xlsx (small)"] = str(DATA_DIR / "sales.xlsx")
        if (DATA_DIR / "sales_5m.parquet").exists():
            PRESETS["Stress test — 5 M rows (Parquet)"] = str(DATA_DIR / "sales_5m.parquet")
        PRESETS["Custom path..."] = "__custom__"

        preset = st.selectbox("Dataset", list(PRESETS.keys()))
        ppath  = PRESETS[preset]
        if ppath == "__custom__":
            path = st.text_input("File path (.xlsx or .parquet)")
        else:
            path = ppath
            st.caption(path)

    if not path:
        st.stop()
    if not Path(path).exists():
        st.error(f"File not found: {path}")
        st.stop()
    if not path.endswith((".xlsx", ".parquet")):
        st.error("Unsupported file type.")
        st.stop()

    schema, n_rows = load(path, Path(path).stat().st_mtime)
    st.success(f"{n_rows:,} rows loaded")
    with st.expander("Columns"):
        st.dataframe(schema, hide_index=True, width="stretch")

con        = get_con()
date_cols  = schema[schema['kind'] == 'date']['column_name'].tolist()
num_cols   = schema[schema['kind'] == 'num']['column_name'].tolist()
cat_cols   = schema[schema['kind'] == 'cat']['column_name'].tolist()
dim_cols   = cat_cols + date_cols
value_cols = engine.suggest_value_cols(schema) if SAP_ACTIVE else (num_cols or schema['column_name'].tolist())


# ── Apply saved perspective (before widgets render) ──────────────────────────
if "_apply_perspective" in st.session_state:
    p          = st.session_state.pop("_apply_perspective")
    valid_dims = set(dim_cols)
    valid_vals = set(value_cols)
    rd = [d for d in p.get("row_dims", []) if d in valid_dims]
    cd = [d for d in p.get("col_dims", []) if d in valid_dims and d not in rd]
    vc = p.get("value_col") if p.get("value_col") in valid_vals else None
    st.session_state["row_dims"] = rd
    st.session_state["col_dims"] = cd
    if vc:
        st.session_state["value_col_sel"] = vc
    st.session_state["agg_sel"] = p.get("agg", "SUM")
    for col, grain in p.get("date_grains", {}).items():
        st.session_state[f"grain_{col}"] = grain
    for col, vals in p.get("user_filters", {}).items():
        st.session_state[f"f_{col}"] = vals
    for col, val in p.get("drill_filters", {}).items():
        st.session_state[f"drill_{col}"] = val


# ── Configuration ─────────────────────────────────────────────────────────────
with st.expander("Pivot Configuration", expanded=True):
    cfg1, cfg2, cfg3 = st.columns([4, 4, 2])
    with cfg1:
        row_dims = st.multiselect(
            "Row dimensions  (each gets its own column)",
            options=dim_cols, default=[], key="row_dims",
            help="Each field becomes a separate row-group column. First = outermost level.",
        )
    with cfg2:
        col_dims = st.multiselect(
            "Column dimensions  (each gets its own header level)",
            options=[d for d in dim_cols if d not in row_dims],
            default=[], key="col_dims",
            help="Each field becomes a separate header level. First = outermost.",
        )
    with cfg3:
        value_col = st.selectbox("Value", value_cols, key="value_col_sel")
        agg       = st.selectbox("Aggregation", ["SUM", "AVG", "COUNT", "MIN", "MAX"],
                                 key="agg_sel")

    used_dates  = [d for d in set(row_dims + col_dims) if d in date_cols]
    date_grains = {}
    if used_dates:
        gcols = st.columns(len(used_dates))
        for i, d in enumerate(used_dates):
            with gcols[i]:
                date_grains[d] = st.selectbox(
                    f"{d} grouping", ["Day", "Month", "Quarter", "Year"],
                    index=1, key=f"grain_{d}",
                )


# ── Drill-down ────────────────────────────────────────────────────────────────
with st.expander("Drill-down  (OLAP slice)", expanded=False):
    st.caption("Pin any dimension to a single value to slice the cube.")
    drill_filters = {}
    if cat_cols:
        dcols = st.columns(min(5, len(cat_cols)))
        for i, col in enumerate(cat_cols):
            vals = engine.distinct_values(con, col, 200)
            with dcols[i % len(dcols)]:
                chosen = st.selectbox(col, ["(all)"] + [str(v) for v in vals],
                                      key=f"drill_{col}")
                if chosen != "(all)":
                    drill_filters[col] = [chosen]
    if drill_filters:
        crumbs = "  >  ".join(f"{k} = {v[0]}" for k, v in drill_filters.items())
        st.markdown(f"**Active drill:** {crumbs}")
        if st.button("Clear drill-down"):
            for col in cat_cols:
                st.session_state[f"drill_{col}"] = "(all)"
            st.rerun()


# ── Filters ───────────────────────────────────────────────────────────────────
with st.expander("Filters", expanded=False):
    user_filters = {}
    filterable = [c for c in cat_cols
                  if c not in drill_filters
                  and 1 < len(engine.distinct_values(con, c, 51)) <= 50]
    if filterable:
        fcols = st.columns(min(4, len(filterable)))
        for i, c in enumerate(filterable):
            vals = engine.distinct_values(con, c)
            with fcols[i % len(fcols)]:
                sel = st.multiselect(c, vals, default=vals, key=f"f_{c}")
                if sel and len(sel) < len(vals):
                    user_filters[c] = sel
    else:
        st.caption("No additional filterable columns.")

where = engine.build_where({**user_filters, **drill_filters})


# ── Perspectives ──────────────────────────────────────────────────────────────
with st.expander("Perspectives  (save & load views)", expanded=False):
    perspectives = load_perspectives()

    pa, pb = st.columns([3, 1])
    with pa:
        new_name = st.text_input("Save current view as", placeholder="e.g. Monthly by Region",
                                 key="_persp_name")
    with pb:
        st.write("")
        st.write("")
        if st.button("Save perspective", use_container_width=True):
            if not new_name.strip():
                st.warning("Enter a name before saving.")
            else:
                entry = {
                    "row_dims":    row_dims,
                    "col_dims":    col_dims,
                    "value_col":   value_col,
                    "agg":         agg,
                    "date_grains": date_grains,
                    "user_filters": user_filters,
                    "drill_filters": {k: v[0] for k, v in drill_filters.items()},
                }
                perspectives[new_name.strip()] = entry
                save_perspectives(perspectives)
                st.success(f"Saved: {new_name.strip()}")
                st.rerun()

    if perspectives:
        st.divider()
        lc, rc = st.columns([3, 1])
        with lc:
            chosen_p = st.selectbox("Saved perspectives", list(perspectives.keys()),
                                    key="_persp_sel")
        with rc:
            st.write("")
            st.write("")
            btn_load, btn_del = st.columns(2)
            if btn_load.button("Load", use_container_width=True):
                st.session_state["_apply_perspective"] = perspectives[chosen_p]
                st.rerun()
            if btn_del.button("Delete", use_container_width=True):
                del perspectives[chosen_p]
                save_perspectives(perspectives)
                st.rerun()

        with st.expander("View saved settings", expanded=False):
            if chosen_p in perspectives:
                st.json(perspectives[chosen_p])
    else:
        st.caption("No perspectives saved yet.")


# ── Run pivot ─────────────────────────────────────────────────────────────────
t0 = time.perf_counter()
pivot = engine.run_pivot(con, row_dims, col_dims, value_col, agg, where, date_grains)
elapsed_ms = (time.perf_counter() - t0) * 1000

perf_color = "green" if elapsed_ms < 100 else ("orange" if elapsed_ms < 200 else "red")
st.markdown(
    f"<div style='font-size:0.85em;color:{perf_color};margin-bottom:4px'>"
    f"<b>{elapsed_ms:.0f} ms</b>  |  {n_rows:,} rows"
    f"</div>",
    unsafe_allow_html=True,
)

if pivot.empty:
    st.warning("No data matches the current filters.")
    st.stop()


# ── Display helpers ───────────────────────────────────────────────────────────
def _is_cat(arr) -> bool:
    return isinstance(getattr(arr, "dtype", None), pd.CategoricalDtype)


def _cast_enum_index(idx):
    """Cast any Categorical/ENUM levels to str so Arrow can serialise them."""
    if isinstance(idx, pd.MultiIndex):
        return pd.MultiIndex.from_arrays(
            [
                idx.get_level_values(i).astype(str)
                if _is_cat(idx.get_level_values(i))
                else idx.get_level_values(i)
                for i in range(idx.nlevels)
            ],
            names=idx.names,
        )
    if _is_cat(idx):
        return pd.Index(idx.astype(str), name=idx.name)
    return idx


def prepare_display(df: pd.DataFrame) -> pd.DataFrame:
    """Keep MultiIndex intact; only cast ENUM/Categorical → str."""
    out = df.copy()
    out.index   = _cast_enum_index(out.index)
    out.columns = _cast_enum_index(out.columns)
    return out


def flatten_for_chart(df: pd.DataFrame) -> pd.DataFrame:
    """Flatten MultiIndex for Plotly: reset row index, flatten column tuples."""
    out = prepare_display(df)
    if isinstance(out.columns, pd.MultiIndex):
        out.columns = [" > ".join(str(x) for x in c) for c in out.columns]
    if isinstance(out.index, pd.MultiIndex) or out.index.name:
        out = out.reset_index()
    for col in out.columns:
        if _is_cat(out[col]):
            out[col] = out[col].astype(str)
    return out


# ── Excel export ──────────────────────────────────────────────────────────────
def build_excel(pivot_df: pd.DataFrame) -> bytes:
    """Write Excel with proper multi-level merged headers matching the pivot layout."""
    df = prepare_display(pivot_df)

    # ── Structure ──
    has_row_mi   = isinstance(df.index, pd.MultiIndex)
    has_col_mi   = isinstance(df.columns, pd.MultiIndex)

    if has_row_mi:
        row_lbls  = [df.index.get_level_values(i).tolist() for i in range(df.index.nlevels)]
        row_names = list(df.index.names)
    elif df.index.name:
        row_lbls  = [df.index.tolist()]
        row_names = [df.index.name]
    else:
        row_lbls  = []
        row_names = []

    if has_col_mi:
        col_tuples   = list(df.columns)
        n_col_levels = df.columns.nlevels
    else:
        col_tuples   = [(str(c),) for c in df.columns]
        n_col_levels = 1

    n_row_cols  = len(row_names)
    n_data_cols = len(col_tuples)
    total_cols  = n_row_cols + n_data_cols
    n_data_rows = len(df)

    # Row 1 = title, rows 2..1+n_col_levels = column headers, then data
    data_start_row = 2 + n_col_levels

    # ── Styles ──
    thin   = Side(style="thin", color="BBBBBB")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    fill_dim_hdr = PatternFill("solid", fgColor="2E5090")
    fill_val_hdr = PatternFill("solid", fgColor="1F3864")
    font_hdr     = Font(name="Calibri", bold=True, color="FFFFFF", size=10)
    align_ctr    = Alignment(horizontal="center", vertical="center", wrap_text=True)
    align_left   = Alignment(horizontal="left",   vertical="center")
    align_right  = Alignment(horizontal="right",  vertical="center")

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Pivot"

    # ── Title row ──
    title = f"{agg}({value_col})"
    if row_dims:      title += f"  |  Rows: {', '.join(row_dims)}"
    if col_dims:      title += f"  |  Cols: {', '.join(col_dims)}"
    if drill_filters: title += "  |  " + ",  ".join(f"{k}={v[0]}" for k, v in drill_filters.items())
    c = ws.cell(row=1, column=1, value=title)
    c.font = Font(name="Calibri", bold=True, size=13, color="1F3864")
    if total_cols > 1:
        ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=total_cols)

    # ── Column header rows (one per level) ──
    for level in range(n_col_levels):
        excel_row = 2 + level

        # Left-side cells (row dimension headers appear in the bottom header row only)
        for rc in range(n_row_cols):
            c = ws.cell(row=excel_row, column=rc + 1,
                        value=row_names[rc] if level == n_col_levels - 1 else None)
            c.fill      = fill_dim_hdr
            c.font      = font_hdr
            c.alignment = align_ctr
            c.border    = border

        # Data column headers — merge consecutive cells with same path up to this level
        dc = 0
        while dc < n_data_cols:
            val = col_tuples[dc][level] if level < len(col_tuples[dc]) else ""
            # Find run of columns with identical path from root to current level
            run_end = dc + 1
            while run_end < n_data_cols:
                if all(col_tuples[run_end][l] == col_tuples[dc][l]
                       for l in range(level + 1)):
                    run_end += 1
                else:
                    break

            start_col = n_row_cols + dc + 1
            end_col   = n_row_cols + run_end  # inclusive

            c = ws.cell(row=excel_row, column=start_col, value=str(val))
            c.fill      = fill_val_hdr
            c.font      = font_hdr
            c.alignment = align_ctr
            c.border    = border

            if end_col > start_col:
                ws.merge_cells(start_row=excel_row, start_column=start_col,
                               end_row=excel_row, end_column=end_col)
                for mc in range(start_col + 1, end_col + 1):
                    cell = ws.cell(row=excel_row, column=mc)
                    cell.fill   = fill_val_hdr
                    cell.border = border

            dc = run_end

        ws.row_dimensions[excel_row].height = 24

    # ── Data rows ──
    for ri in range(n_data_rows):
        excel_row = data_start_row + ri
        bg        = "F2F5FC" if ri % 2 == 0 else "FFFFFF"
        fill_row  = PatternFill("solid", fgColor=bg)

        for rc in range(n_row_cols):
            raw = row_lbls[rc][ri]
            c = ws.cell(row=excel_row, column=rc + 1,
                        value=str(raw) if raw is not None else "")
            c.fill      = fill_row
            c.font      = Font(name="Calibri", bold=True, size=10)
            c.alignment = align_left
            c.border    = border

        for dc, val in enumerate(df.iloc[ri].tolist()):
            c = ws.cell(row=excel_row, column=n_row_cols + dc + 1, value=val)
            c.fill   = fill_row
            c.border = border
            if isinstance(val, (int, float)):
                c.number_format = "#,##0.00"
                c.alignment     = align_right
                c.font          = Font(name="Calibri", size=10)
            else:
                c.alignment = align_left
                c.font      = Font(name="Calibri", size=10)

    # ── Auto-fit column widths ──
    for col_cells in ws.columns:
        w = max((len(str(c.value or "")) for c in col_cells if c.value is not None),
                default=8)
        ws.column_dimensions[get_column_letter(col_cells[0].column)].width = min(w + 3, 40)

    # ── Freeze panes ──
    ws.freeze_panes = ws.cell(row=data_start_row, column=max(n_row_cols, 1) + 1)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ── Pivot table ───────────────────────────────────────────────────────────────
ph, eh = st.columns([8, 1])
with ph:
    st.subheader("Pivot table")
with eh:
    st.download_button(
        "Export Excel",
        data=build_excel(pivot),
        file_name="pivot_export.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )

display_df = prepare_display(pivot)

# column_config keys must be strings — MultiIndex column tuples break JSON serialisation
if isinstance(display_df.columns, pd.MultiIndex):
    col_cfg = {}
else:
    col_cfg = {
        c: st.column_config.NumberColumn(format="%,.2f")
        for c in display_df.columns
        if pd.api.types.is_numeric_dtype(display_df[c])
    }

show_idx = bool(row_dims)
st.dataframe(display_df, hide_index=not show_idx, width="stretch", column_config=col_cfg)


# ── Chart ─────────────────────────────────────────────────────────────────────
st.subheader("Chart")

has_rows    = bool(row_dims)
has_cols    = bool(col_dims)
is_date_row = bool(row_dims and row_dims[0] in date_cols)
is_date_col = bool(col_dims and col_dims[0] in date_cols)
auto_type   = ("Heatmap" if (has_rows and has_cols)
               else "Line" if (is_date_row or is_date_col) else "Bar")

chart_choice = st.radio("Type", ["Auto", "Bar", "Line", "Area", "Heatmap"],
                        horizontal=True, index=0)
ctype = auto_type if chart_choice == "Auto" else chart_choice

PALETTE = px.colors.qualitative.Bold


def render_chart(p: pd.DataFrame, ctype: str):
    if not has_rows and not has_cols:
        st.metric(f"{agg}({value_col})", f"{p.iloc[0, 0]:,.2f}")
        return

    flat = flatten_for_chart(p)

    if ctype == "Heatmap":
        hmap = prepare_display(p)
        if isinstance(hmap.index, pd.MultiIndex):
            hmap.index = [" > ".join(str(x) for x in r) for r in hmap.index]
        hmap.index = hmap.index.astype(str)
        if isinstance(hmap.columns, pd.MultiIndex):
            hmap.columns = [" > ".join(str(x) for x in c) for c in hmap.columns]
        hmap.columns = hmap.columns.astype(str)
        fig = px.imshow(
            hmap, aspect="auto", color_continuous_scale="Blues",
            labels=dict(
                x=" > ".join(col_dims) if col_dims else "column",
                y=" > ".join(row_dims) if row_dims else "row",
                color=f"{agg}({value_col})",
            ),
            title=f"{agg}({value_col})",
        )
        fig.update_xaxes(tickangle=-35)
    else:
        if row_dims:
            x_col   = row_dims[0]
            grp_col = row_dims[1] if len(row_dims) > 1 else None
        elif col_dims:
            x_col   = col_dims[0]
            grp_col = col_dims[1] if len(col_dims) > 1 else None
        else:
            x_col   = flat.columns[0]
            grp_col = None

        all_dim    = set(row_dims + col_dims)
        val_cols_c = [c for c in flat.columns
                      if c not in all_dim and pd.api.types.is_numeric_dtype(flat[c])]
        if not val_cols_c:
            st.caption("No numeric columns to chart.")
            return

        id_vars = [x_col] + ([grp_col] if grp_col and grp_col in flat.columns else [])
        long = flat.melt(id_vars=id_vars, value_vars=val_cols_c,
                         var_name="_series", value_name="_value")
        long["_value"] = pd.to_numeric(long["_value"], errors="coerce")
        if grp_col and grp_col in flat.columns:
            long["_series"] = long[grp_col].astype(str) + " > " + long["_series"].astype(str)
        color_col = "_series" if long["_series"].nunique() > 1 else None

        title = (f"{agg}({value_col})"
                 + (f"  by  {' > '.join(row_dims)}" if row_dims else "")
                 + (f"  x  {' > '.join(col_dims)}" if col_dims else ""))
        kw = dict(x=x_col, y="_value", color=color_col,
                  color_discrete_sequence=PALETTE,
                  labels={"_value": f"{agg}({value_col})", "_series": "Series"},
                  title=title)
        if ctype == "Bar":
            fig = px.bar(long, **kw, barmode="group")
        elif ctype == "Line":
            fig = px.line(long, **kw, markers=True)
        else:
            fig = px.area(long, **kw)

        if long[x_col].nunique() > 10:
            fig.update_xaxes(tickangle=-40)

    fig.update_layout(
        height=530,
        margin=dict(l=50, r=40, t=65, b=110),
        legend=dict(orientation="h", yanchor="top", y=-0.22,
                    xanchor="center", x=0.5, title_text=""),
        plot_bgcolor="white", paper_bgcolor="white",
        font=dict(family="Calibri, Arial", size=12),
        title=dict(font=dict(size=14, color="#1F3864")),
        xaxis=dict(showgrid=False, linecolor="#CCCCCC"),
        yaxis=dict(gridcolor="#EEEEEE", linecolor="#CCCCCC", tickformat=",.0f"),
    )
    st.plotly_chart(fig, width="stretch")


render_chart(pivot, ctype)
