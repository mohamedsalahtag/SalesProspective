"""DuckDB-backed pivot engine. Reads Excel, runs aggregations, reshapes results."""
import duckdb
import pandas as pd

NUMERIC_TYPES = {'BIGINT', 'INTEGER', 'DOUBLE', 'DECIMAL', 'FLOAT',
                 'HUGEINT', 'SMALLINT', 'TINYINT'}
DATE_TYPES = {'DATE', 'TIMESTAMP'}


def connect():
    """Open an in-memory DuckDB connection. Reuse via @st.cache_resource."""
    return duckdb.connect(":memory:")


_ENUM_CARDINALITY_LIMIT = 500

# Keywords that identify numeric columns as business measures rather than IDs/codes
_MEASURE_KEYWORDS = frozenset([
    'qty', 'quantity', 'amount', 'amt', 'value', 'val',
    'price', 'cost', 'revenue', 'rev', 'profit', 'total',
    'gross', 'net', 'tax', 'discount', 'sales', 'turnover',
    'count', 'num', 'number', 'volume', 'weight', 'units',
])


def suggest_value_cols(schema_df: pd.DataFrame) -> list:
    """Return numeric columns that look like measures, falling back to all numerics."""
    num_cols = schema_df[schema_df['kind'] == 'num']['column_name'].tolist()
    prioritized = [c for c in num_cols
                   if any(kw in c.lower() for kw in _MEASURE_KEYWORDS)]
    return prioritized if prioritized else num_cols


def load_file(con, path: str):
    """Load .xlsx or .parquet into the 'sales' table. Returns (schema_df, row_count)."""
    con.execute("DROP TABLE IF EXISTS sales")
    if path.endswith(".parquet"):
        con.execute(f"CREATE TABLE _raw AS SELECT * FROM read_parquet('{path}')")
    else:
        df = pd.read_excel(path)
        con.execute("CREATE TABLE _raw AS SELECT * FROM df")

    raw_schema = con.execute("DESCRIBE _raw").df()
    varchar_cols = raw_schema[
        raw_schema['column_type'].str.upper().isin(['VARCHAR', 'TEXT', 'STRING'])
    ]['column_name'].tolist()

    # Convert low-cardinality VARCHAR columns to ENUM for fast GROUP BY.
    enum_casts = {}
    for col in varchar_cols:
        n = con.execute(f'SELECT COUNT(DISTINCT "{col}") FROM _raw').fetchone()[0]
        if n <= _ENUM_CARDINALITY_LIMIT:
            enum_name = f"_enum_{col}".replace(" ", "_")
            con.execute(f"DROP TYPE IF EXISTS {enum_name}")
            con.execute(
                f"CREATE TYPE {enum_name} AS ENUM "
                f"(SELECT DISTINCT \"{col}\" FROM _raw WHERE \"{col}\" IS NOT NULL ORDER BY 1)"
            )
            enum_casts[col] = enum_name

    # Pre-compute date parts in one SELECT pass.
    date_cols = raw_schema[
        raw_schema['column_type'].str.upper().str.contains('DATE|TIMESTAMP')
    ]['column_name'].tolist()

    col_exprs = []
    for col, ctype in zip(raw_schema['column_name'], raw_schema['column_type']):
        if col in enum_casts:
            col_exprs.append(f'"{col}"::{enum_casts[col]} AS "{col}"')
        else:
            col_exprs.append(f'"{col}"')
    for col in date_cols:
        for part in ("year", "month", "quarter", "day"):
            col_exprs.append(f'{part}("{col}") AS "__{col}_{part}"')
        col_exprs.append(
            f"(CAST(year(\"{col}\") AS VARCHAR) || '-' || "
            f"lpad(CAST(month(\"{col}\") AS VARCHAR), 2, '0')) AS \"__{col}_ym\""
        )
        col_exprs.append(
            f"(CAST(year(\"{col}\") AS VARCHAR) || '-Q' || "
            f"CAST(quarter(\"{col}\") AS VARCHAR)) AS \"__{col}_yq\""
        )

    con.execute(f"CREATE TABLE sales AS SELECT {', '.join(col_exprs)} FROM _raw")
    con.execute("DROP TABLE _raw")

    schema = con.execute("DESCRIBE sales").df()[['column_name', 'column_type']]
    schema = schema[~schema['column_name'].str.startswith('__')]
    schema['kind'] = schema['column_type'].apply(_classify)
    n_rows = con.execute("SELECT COUNT(*) FROM sales").fetchone()[0]
    return schema, n_rows


def load_excel(con, path: str):
    return load_file(con, path)


def _classify(col_type: str) -> str:
    t = col_type.upper()
    if any(k in t for k in NUMERIC_TYPES):
        return 'num'
    if any(k in t for k in DATE_TYPES):
        return 'date'
    return 'cat'


def date_expr(col: str, grain: str) -> str:
    """Reference pre-computed columns for fast GROUP BY."""
    return {
        'Day':     f'"__{col}_day"',
        'Month':   f'"__{col}_ym"',
        'Quarter': f'"__{col}_yq"',
        'Year':    f'"__{col}_year"',
    }[grain]


def distinct_values(con, col: str, limit: int = 200):
    """Distinct non-null values for a column, sorted, capped at `limit`."""
    rows = con.execute(
        f'SELECT DISTINCT "{col}" FROM sales '
        f'WHERE "{col}" IS NOT NULL ORDER BY 1 LIMIT {limit}'
    ).fetchall()
    return [r[0] for r in rows]


def run_pivot(con, row_dims, col_dims, value_col, agg,
              where_clause="1=1", date_grains=None):
    """Multi-level pivot: row_dims and col_dims are lists of dimension names.

    Returns a DataFrame with a MultiIndex on rows and/or columns when
    multiple levels are given.
    """
    date_grains = date_grains or {}

    # Accept legacy single-string calls
    if isinstance(row_dims, str):
        row_dims = [row_dims] if row_dims else []
    if isinstance(col_dims, str):
        col_dims = [col_dims] if col_dims else []
    row_dims = [d for d in (row_dims or []) if d]
    col_dims = [d for d in (col_dims or []) if d]

    def dim_expr(d, alias):
        if d in date_grains:
            return f"{date_expr(d, date_grains[d])} AS {alias}"
        return f'"{d}" AS {alias}'

    select_parts, group_parts = [], []
    for i, d in enumerate(row_dims):
        select_parts.append(dim_expr(d, f"__r{i}"))
        group_parts.append(f"__r{i}")
    for i, d in enumerate(col_dims):
        select_parts.append(dim_expr(d, f"__c{i}"))
        group_parts.append(f"__c{i}")

    val_expr = "COUNT(*)" if agg == 'COUNT' else f'{agg}("{value_col}")'
    select_parts.append(f"{val_expr} AS __val")

    sql = f"SELECT {', '.join(select_parts)} FROM sales WHERE {where_clause}"
    if group_parts:
        sql += f" GROUP BY {', '.join(group_parts)} ORDER BY {', '.join(group_parts)}"

    df = con.execute(sql).df()

    row_keys = [f"__r{i}" for i in range(len(row_dims))]
    col_keys = [f"__c{i}" for i in range(len(col_dims))]

    if not row_dims and not col_dims:
        label = f"{agg}({value_col})"
        return df.rename(columns={"__val": label})

    if row_dims and col_dims:
        pivot = df.pivot_table(
            index=row_keys, columns=col_keys,
            values="__val", aggfunc="first", fill_value=0,
        )
        pivot.index.names = row_dims
        if isinstance(pivot.columns, pd.MultiIndex):
            pivot.columns.names = col_dims
        else:
            pivot.columns.name = col_dims[0]
        return pivot

    if row_dims:
        out = df.set_index(row_keys if len(row_keys) > 1 else row_keys[0])[["__val"]]
        out.index.names = row_dims if len(row_dims) > 1 else [row_dims[0]]
        return out.rename(columns={"__val": f"{agg}({value_col})"})

    # col_dims only
    out = df.set_index(col_keys if len(col_keys) > 1 else col_keys[0])[["__val"]].T
    out.columns.names = col_dims if len(col_dims) > 1 else [col_dims[0]]
    return out.rename(index={"__val": f"{agg}({value_col})"})


def build_where(filters: dict) -> str:
    """filters: {column: [allowed values]}. Returns SQL WHERE expression."""
    clauses = []
    for col, vals in filters.items():
        if not vals:
            continue
        quoted = ", ".join(_sql_literal(v) for v in vals)
        clauses.append(f'"{col}" IN ({quoted})')
    return " AND ".join(clauses) if clauses else "1=1"


def _sql_literal(v):
    if isinstance(v, str):
        return "'" + v.replace("'", "''") + "'"
    return str(v)
