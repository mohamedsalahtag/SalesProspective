"""SAP OData V4 / CDS connection setup page."""
import json
import time
from pathlib import Path

import pandas as pd
import requests
import streamlit as st

st.set_page_config(page_title="SAP Connection", layout="wide", page_icon="S",
                   initial_sidebar_state="collapsed")

DATA_DIR    = Path(__file__).parent.parent / "data"
CONFIG_FILE = DATA_DIR / "sap_config.json"


# ---------- helpers ----------
def load_config() -> dict:
    if CONFIG_FILE.exists():
        try:
            return json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}


def save_config(cfg: dict):
    DATA_DIR.mkdir(exist_ok=True)
    CONFIG_FILE.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")


def make_session(username: str, password: str, skip_ssl: bool) -> requests.Session:
    s = requests.Session()
    if username:
        s.auth = (username, password)
    s.verify = not skip_ssl
    s.headers.update({"Accept": "application/json;odata.metadata=minimal"})
    return s


def odata_url(base: str, *parts: str) -> str:
    return "/".join([base.rstrip("/")] + list(parts))


def fetch_metadata_xml(session, base_url: str, sap_client: str) -> tuple[int, str]:
    params = {"sap-client": sap_client} if sap_client else {}
    r = session.get(odata_url(base_url, "$metadata"), params=params,
                    headers={"Accept": "application/xml"}, timeout=20)
    r.raise_for_status()
    return r.status_code, r.text


def fetch_entity_sets(session, base_url: str, sap_client: str) -> list[str]:
    """Try to parse entity set names from $metadata."""
    import xml.etree.ElementTree as ET
    _, xml_text = fetch_metadata_xml(session, base_url, sap_client)
    root = ET.fromstring(xml_text)
    sets = [es.get("Name") for es in root.iter("{http://docs.oasis-open.org/odata/ns/edm}EntitySet")]
    return sorted(sets) if sets else []


def fetch_data(session, base_url: str, entity_set: str,
               sap_client: str, top: int, select_cols: list[str]) -> pd.DataFrame:
    params: dict = {"$top": top, "$format": "json"}
    if sap_client:
        params["sap-client"] = sap_client
    if select_cols:
        params["$select"] = ",".join(select_cols)
    r = session.get(odata_url(base_url, entity_set), params=params, timeout=60)
    r.raise_for_status()
    payload = r.json()
    records = payload.get("value", payload)
    return pd.DataFrame(records) if records else pd.DataFrame()


# ---------- UI ----------
st.title("SAP OData V4 Connection")
st.caption("Connect to an SAP CDS view exposed as OData V4. Data loaded here becomes available in the Analysis page.")

cfg = load_config()

# -- Connection parameters --------------------------------------------------
st.subheader("Connection parameters")

c1, c2 = st.columns([3, 2])
with c1:
    base_url = st.text_input(
        "OData V4 Base URL",
        value=cfg.get("base_url", ""),
        placeholder="https://your-sap-host/sap/opu/odata4/sap/api_salesorder/srvd/sap/salesorder/0001",
        help="URL up to (but not including) the entity set name.",
    )
    entity_set = st.text_input(
        "Entity Set / CDS View name",
        value=cfg.get("entity_set", ""),
        placeholder="SalesOrderItem",
        help="Name of the OData entity set that maps to your CDS view.",
    )

with c2:
    username   = st.text_input("Username",   value=cfg.get("username", ""))
    password   = st.text_input("Password",   type="password", value=cfg.get("password", ""))
    sap_client = st.text_input("SAP Client", value=cfg.get("sap_client", ""), placeholder="100")
    skip_ssl   = st.checkbox("Skip SSL verification (self-signed cert)",
                             value=cfg.get("skip_ssl", False))

st.divider()

# -- Load options (shown always so Save & Load is a single click) -----------
max_rows = st.number_input(
    "Max rows to load when saving  (0 = all rows — use carefully on large datasets)",
    min_value=0, max_value=10_000_000, value=100_000, step=10_000,
)

# -- Action buttons ---------------------------------------------------------
btn1, btn2, btn3, btn4 = st.columns(4)

test_clicked    = btn1.button("Test Connection",    use_container_width=True)
browse_clicked  = btn2.button("Browse Entity Sets", use_container_width=True)
preview_clicked = btn3.button("Preview Data",       use_container_width=True)
save_clicked    = btn4.button("Save & Load Data",   use_container_width=True, type="primary")

# -- Test connection ---------------------------------------------------------
if test_clicked:
    if not base_url:
        st.error("Please enter a Base URL.")
    else:
        with st.spinner("Connecting..."):
            try:
                session = make_session(username, password, skip_ssl)
                t0 = time.perf_counter()
                status, xml = fetch_metadata_xml(session, base_url, sap_client)
                ms = (time.perf_counter() - t0) * 1000
                st.success(f"Connection OK  (HTTP {status}  |  {ms:.0f} ms)")
                with st.expander("Raw $metadata (XML)"):
                    st.code(xml[:4000] + (" ..." if len(xml) > 4000 else ""), language="xml")
            except requests.exceptions.SSLError:
                st.error("SSL error. Try enabling 'Skip SSL verification' above.")
            except requests.exceptions.ConnectionError as e:
                st.error(f"Cannot reach host: {e}")
            except requests.exceptions.HTTPError as e:
                st.error(f"HTTP {e.response.status_code}: {e.response.text[:500]}")
            except Exception as e:
                st.error(f"Unexpected error: {e}")

# -- Browse entity sets ------------------------------------------------------
if browse_clicked:
    if not base_url:
        st.error("Please enter a Base URL.")
    else:
        with st.spinner("Reading $metadata..."):
            try:
                session = make_session(username, password, skip_ssl)
                sets    = fetch_entity_sets(session, base_url, sap_client)
                if sets:
                    st.success(f"Found {len(sets)} entity set(s):")
                    chosen = st.selectbox("Select to auto-fill Entity Set field", sets)
                    if st.button("Use this entity set"):
                        st.session_state["_entity_set_fill"] = chosen
                        st.rerun()
                else:
                    st.warning("No entity sets found in $metadata.")
            except Exception as e:
                st.error(f"Could not parse entity sets: {e}")

# Auto-fill from browse
if "_entity_set_fill" in st.session_state:
    entity_set = st.session_state.pop("_entity_set_fill")

# -- Preview data ------------------------------------------------------------
if preview_clicked:
    if not base_url or not entity_set:
        st.error("Please enter Base URL and Entity Set.")
    else:
        with st.spinner(f"Fetching 50 rows from {entity_set}..."):
            try:
                session = make_session(username, password, skip_ssl)
                t0 = time.perf_counter()
                df = fetch_data(session, base_url, entity_set, sap_client, 50, [])
                ms = (time.perf_counter() - t0) * 1000
                if df.empty:
                    st.warning("No records returned.")
                else:
                    st.success(f"{len(df)} rows  |  {len(df.columns)} columns  |  {ms:.0f} ms")
                    st.dataframe(df, width="stretch")
                    with st.expander("Column types"):
                        st.dataframe(df.dtypes.reset_index().rename(
                            columns={"index": "Column", 0: "Type"}))
            except Exception as e:
                st.error(f"Error fetching data: {e}")

# -- Save & load -------------------------------------------------------------
if save_clicked:
    if not base_url or not entity_set:
        st.error("Please enter Base URL and Entity Set.")
    else:
        new_cfg = {
            "base_url":   base_url,
            "entity_set": entity_set,
            "username":   username,
            "password":   password,
            "sap_client": sap_client,
            "skip_ssl":   skip_ssl,
        }
        with st.spinner(f"Fetching data from {entity_set}..."):
            try:
                session = make_session(username, password, skip_ssl)
                top     = max_rows if max_rows > 0 else 999_999_999
                df      = fetch_data(session, base_url, entity_set, sap_client, top, [])

                if df.empty:
                    st.warning("No data returned. Configuration saved but nothing loaded.")
                else:
                    out_path = DATA_DIR / "sap_data.parquet"
                    DATA_DIR.mkdir(exist_ok=True)
                    df.to_parquet(out_path, index=False, engine="pyarrow", compression="snappy")
                    st.success(
                        f"Loaded {len(df):,} rows x {len(df.columns)} columns  ->  data/sap_data.parquet"
                    )
                    st.info("Go to the Analysis page — SAP OData data is now the active data source.")
                    st.dataframe(df.head(20), width="stretch")

                save_config(new_cfg)

            except Exception as e:
                st.error(f"Failed to load data: {e}")
                save_config(new_cfg)
                st.info("Connection parameters saved even though data load failed.")

# -- Saved config preview ----------------------------------------------------
st.divider()
with st.expander("Saved configuration", expanded=False):
    if CONFIG_FILE.exists():
        display_cfg = load_config().copy()
        if display_cfg.get("password"):
            display_cfg["password"] = "********"
        st.json(display_cfg)
        if (DATA_DIR / "sap_data.parquet").exists():
            p = DATA_DIR / "sap_data.parquet"
            st.caption(
                f"sap_data.parquet  --  {p.stat().st_size / 1e6:.1f} MB  "
                f"last updated {time.strftime('%Y-%m-%d %H:%M', time.localtime(p.stat().st_mtime))}"
            )
    else:
        st.caption("No configuration saved yet.")
