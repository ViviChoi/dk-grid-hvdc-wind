"""Shared data loaders, theming, XSS-safe helpers, and layout chrome for the DK Grid cockpit."""

from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

REPO_ROOT = Path(__file__).resolve().parent.parent
PROCESSED_DIR = REPO_ROOT / "data" / "processed"

ALLOWED_PARQUET_TABLES: frozenset[str] = frozenset(
    {
        "ac_bus_voltage_summary",
        "ac_physics_audit_168h",
        "dk_storm_week_2025",
        "dk_year_2025_hourly",
        "great_belt_contingency",
        "hourly_dispatch_168h",
        "hypotheses_verdicts",
        "mode_a_hvdc_valve_sweep",
        "mode_a_topology_edges",
        "mode_a_topology_nodes",
        "scenario_summary",
    }
)

# Okabe-Ito colorblind-safe palette + neutral light-mode surfaces.
PALETTE: dict[str, str] = {
    "navy": "#0F4C81",
    "blue": "#0072B2",
    "sky": "#56B4E9",
    "orange": "#E69F00",
    "green": "#009E73",
    "vermilion": "#D55E00",
    "purple": "#CC79A7",
    "slate": "#6B7280",
    "ink": "#1F2937",
    "surface": "#F6F8FA",
    "border": "#D1D5DB",
    "crimson": "#B91C1C",
}

_ALLOWED_CARD_COLORS: frozenset[str] = frozenset(
    {
        "#0F4C81",
        "#0072B2",
        "#009E73",
        "#E69F00",
        "#D55E00",
        "#CC79A7",
        "#6B7280",
        "#B91C1C",
        "#ECFDF5",
        "#FFFBEB",
        "#FEF2F2",
        "#EFF6FF",
        "#F6F8FA",
        "#F3F4F6",
        "#FFFFFF",
        "#065F46",
        "#92400E",
        "#991B1B",
        "#1E3A8A",
        "#374151",
    }
)

VERBATIM_FOOTER = (
    "Data: Energinet Energi Data Service (DK1 & DK2). "
    "Engine: PyPSA (Dual-Island SCLOPF & AC PF) & HiGHS. MIT License"
)

SCENARIO_ORDER: list[str] = [
    "s1_rigid_hvdc_baseline",
    "s2_dynamic_hvdc_valve",
    "s3a_dynamic_hvdc_bess_deg20",
    "s3b_dynamic_hvdc_bess_deg0",
    "s4_gb300_no_bess",
    "s4_gb300_bess_deg20",
    "s4_gb0_no_bess",
    "s4_gb0_bess_deg20",
]

SHORT_SCENARIO_LABELS: dict[str, str] = {
    "s1_rigid_hvdc_baseline": "S1 Rigid<br>HVDC",
    "s2_dynamic_hvdc_valve": "S2 Dynamic<br>HVDC",
    "s3a_dynamic_hvdc_bess_deg20": "S3a +BESS<br>20 €/MWh",
    "s3b_dynamic_hvdc_bess_deg0": "S3b +BESS<br>0 €/MWh",
    "s4_gb300_no_bess": "S4 GB 300<br>No BESS",
    "s4_gb300_bess_deg20": "S4 GB 300<br>+BESS 20",
    "s4_gb0_no_bess": "S4 GB 0<br>No BESS",
    "s4_gb0_bess_deg20": "S4 GB 0<br>+BESS 20",
}


def safe_text(value: object) -> str:
    """Escape dynamic text before inserting into HTML or hover templates."""
    return html.escape(str(value), quote=True)


def safe_color(value: str, fallback: str = "#6B7280") -> str:
    """Return color only if present in the strict UI allowlist."""
    candidate = str(value).strip().upper()
    if candidate in _ALLOWED_CARD_COLORS:
        return candidate
    return fallback


def verdict_colors(verdict: str) -> tuple[str, str, str]:
    """Return (border_hex, badge_bg_hex, badge_fg_hex) for H1-H4 verdict badges."""
    v = str(verdict).strip().upper()
    if v == "PASS":
        return (safe_color("#009E73"), safe_color("#ECFDF5"), safe_color("#065F46"))
    if v == "MIXED":
        return (safe_color("#E69F00"), safe_color("#FFFBEB"), safe_color("#92400E"))
    if v == "FAIL":
        return (safe_color("#D55E00"), safe_color("#FEF2F2"), safe_color("#991B1B"))
    return (safe_color("#6B7280"), safe_color("#F3F4F6"), safe_color("#374151"))


def filter_float_eq(df: pd.DataFrame, col: str, target: float, tol: float = 1e-9) -> pd.DataFrame:
    """Filter a float64 column using explicit floating-point tolerance."""
    vals = df[col].to_numpy(dtype=np.float64)
    return df.loc[np.abs(vals - float(target)) < tol].copy()


def nearest_float(values: list[float], target: float) -> float:
    """Return the element in values closest to target."""
    if not values:
        raise ValueError("Cannot snap to an empty float list")
    return float(min(values, key=lambda x: abs(float(x) - float(target))))


@st.cache_data(show_spinner=False)
def load_kpis() -> dict[str, Any]:
    """Load precomputed summary KPIs, H1-H4 verdicts, extreme days, and metadata."""
    path = PROCESSED_DIR / "kpis_summary.json"
    with path.open("r", encoding="utf-8") as fh:
        data: dict[str, Any] = json.load(fh)
    return data


@st.cache_data(show_spinner=False)
def load_table(name: str) -> pd.DataFrame:
    """Load an allowlisted precomputed Parquet artifact from data/processed/."""
    if name not in ALLOWED_PARQUET_TABLES:
        raise ValueError(f"Disallowed table name: {name}")
    path = PROCESSED_DIR / f"{name}.parquet"
    return pd.read_parquet(path)


def format_eur(value: float, decimals: int = 0) -> str:
    """Format an EUR amount with thousands separators."""
    return f"€{value:,.{decimals}f}"


def format_mwh(value: float, decimals: int = 1) -> str:
    """Format energy in MWh with thousands separators."""
    return f"{value:,.{decimals}f} MWh"


def format_mw(value: float, decimals: int = 1, signed: bool = False) -> str:
    """Format power in MW with optional explicit sign."""
    fmt = f"{value:+,.{decimals}f} MW" if signed else f"{value:,.{decimals}f} MW"
    return fmt


def ordered_scenarios(summary_df: pd.DataFrame) -> pd.DataFrame:
    """Return scenario_summary ordered consistently from S1 through S4."""
    rank = {sid: idx for idx, sid in enumerate(SCENARIO_ORDER)}
    out = summary_df.copy()
    out["_sort_rank"] = out["scenario_id"].map(lambda s: rank.get(str(s), 99))
    return out.sort_values("_sort_rank").drop(columns=["_sort_rank"]).reset_index(drop=True)


def scenario_label_map(summary_df: pd.DataFrame) -> dict[str, str]:
    """Build {scenario_id: human_label} mapping from scenario_summary."""
    ordered = ordered_scenarios(summary_df)
    return {str(row["scenario_id"]): str(row["label"]) for _, row in ordered.iterrows()}


def apply_plotly_defaults(
    fig: go.Figure,
    height: int = 380,
    title: str | None = None,
    margin: dict[str, int] | None = None,
) -> go.Figure:
    """Apply consistent light-mode plotly_white typography and Okabe-Ito colorway."""
    layout_kwargs: dict[str, Any] = {
        "template": "plotly_white",
        "height": height,
        "paper_bgcolor": "#FFFFFF",
        "plot_bgcolor": "#FFFFFF",
        "font": {"family": "sans-serif", "color": PALETTE["ink"], "size": 12},
        "colorway": [
            PALETTE["navy"],
            PALETTE["orange"],
            PALETTE["green"],
            PALETTE["blue"],
            PALETTE["vermilion"],
            PALETTE["sky"],
            PALETTE["purple"],
            PALETTE["slate"],
        ],
        "hoverlabel": {"bgcolor": "#FFFFFF", "bordercolor": PALETTE["border"], "font": {"size": 12, "color": PALETTE["ink"]}},
        "margin": margin or {"l": 56, "r": 24, "t": 44 if title else 24, "b": 48},
    }
    if title:
        layout_kwargs["title"] = {
            "text": title,
            "font": {"size": 13.5, "color": PALETTE["ink"]},
            "x": 0.0,
            "xanchor": "left",
            "y": 0.96,
            "yanchor": "top",
        }
    fig.update_layout(**layout_kwargs)
    return fig


def _inject_styles() -> None:
    css = (
        "<style>"
        '[data-testid="stMainBlockContainer"]{'
        "padding-top:4.5rem!important;padding-bottom:2.0rem!important;max-width:1420px;}"
        ".dk-title{font-size:1.85rem;font-weight:700;line-height:1.2;color:#1F2937;"
        "margin:0 0 0.25rem 0;letter-spacing:-0.02em;}"
        ".dk-subtitle{font-size:0.96rem;color:#4B5563;margin:0 0 0.85rem 0;}"
        ".dk-banner{background:#EFF6FF;border:1px solid #BFDBFE;border-left:4px solid #0F4C81;"
        "border-radius:8px;padding:0.65rem 0.95rem;margin:0 0 1.05rem 0;"
        "font-size:0.84rem;line-height:1.45;color:#1E3A8A;}"
        ".dk-banner-meta{color:#374151;font-size:0.79rem;margin-top:0.2rem;}"
        ".dk-card-grid{display:grid;gap:0.85rem;margin:0.35rem 0 0.95rem 0;}"
        ".dk-card-grid-4{grid-template-columns:repeat(4,minmax(0,1fr));}"
        ".dk-card-grid-3{grid-template-columns:repeat(3,minmax(0,1fr));}"
        ".dk-card-grid-2{grid-template-columns:repeat(2,minmax(0,1fr));}"
        "@media (max-width:1100px){"
        ".dk-card-grid-4{grid-template-columns:repeat(2,minmax(0,1fr));}"
        ".dk-card-grid-3{grid-template-columns:1fr;}}"
        ".dk-card{background:#FFFFFF;border:1px solid #E5E7EB;border-radius:10px;"
        "padding:0.9rem 1.0rem;display:flex;flex-direction:column;"
        "justify-content:space-between;height:100%;box-sizing:border-box;}"
        ".dk-card-head{display:flex;align-items:center;justify-content:space-between;"
        "gap:0.5rem;margin-bottom:0.4rem;}"
        ".dk-badge{display:inline-block;padding:0.14rem 0.55rem;border-radius:999px;"
        "font-size:0.72rem;font-weight:700;letter-spacing:0.04em;white-space:nowrap;}"
        ".dk-card-title{font-size:0.91rem;font-weight:700;color:#1F2937;"
        "margin:0 0 0.35rem 0;line-height:1.3;}"
        ".dk-card-metric{font-size:0.83rem;font-weight:600;color:#0F4C81;"
        "background:#F6F8FA;border-radius:6px;padding:0.32rem 0.55rem;margin:0 0 0.45rem 0;}"
        ".dk-card-body{font-size:0.81rem;line-height:1.44;color:#374151;margin:0 0 0.5rem 0;}"
        ".dk-card-caveat{font-size:0.75rem;line-height:1.4;color:#4B5563;"
        "border-top:1px solid #F3F4F6;padding-top:0.45rem;margin-top:auto;}"
        ".dk-legend-strip{display:flex;flex-wrap:wrap;gap:0.65rem;align-items:center;"
        "font-size:0.75rem;color:#374151;background:#F6F8FA;border:1px solid #E5E7EB;"
        "border-radius:8px;padding:0.42rem 0.78rem;margin-top:0.35rem;margin-bottom:0.85rem;}"
        ".dk-table-wrap{width:100%;overflow-x:auto;border:1px solid #E5E7EB;border-radius:8px;"
        "background:#FFFFFF;margin:0.3rem 0 0.75rem 0;}"
        ".dk-table{width:100%;border-collapse:collapse;font-size:0.80rem;color:#1F2937;}"
        ".dk-table th{background:#F6F8FA;color:#374151;font-weight:700;text-align:left;"
        "padding:0.48rem 0.58rem;border-bottom:1px solid #D1D5DB;white-space:nowrap;}"
        ".dk-table td{padding:0.44rem 0.58rem;border-bottom:1px solid #F3F4F6;vertical-align:top;line-height:1.38;}"
        ".dk-table tr:last-child td{border-bottom:none;}"
        ".dk-table th.num,.dk-table td.num{text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums;}"
        ".dk-swatch{display:inline-block;width:14px;height:4px;vertical-align:middle;"
        "margin-right:0.32rem;border-radius:2px;}"
        ".dk-callout{background:#F6F8FA;border:1px solid #E5E7EB;border-left:3px solid #E69F00;"
        "border-radius:8px;padding:0.6rem 0.9rem;font-size:0.82rem;line-height:1.45;"
        "color:#374151;margin:0.5rem 0 0.85rem 0;}"
        ".dk-footer{margin-top:1.8rem;padding-top:0.75rem;border-top:1px solid #E5E7EB;"
        "font-size:0.78rem;color:#4B5563;text-align:center;}"
        '[data-testid="stMetric"]{background:#F6F8FA;border:1px solid #E5E7EB;'
        "border-radius:10px;padding:0.65rem 0.78rem;}"
        '[data-testid="stMetricLabel"]{font-size:0.78rem!important;color:#374151!important;}'
        '[data-testid="stMetricValue"]{font-size:1.30rem!important;color:#1F2937!important;}'
        '[data-testid="stMetricDelta"]{font-size:0.74rem!important;}'
        '[data-testid="stMetricDelta"] svg{width:0.85rem!important;height:0.85rem!important;}'
        "</style>"
    )
    st.markdown(css, unsafe_allow_html=True)


def apply_page_chrome(title: str, subtitle: str) -> dict[str, Any]:
    """Render shared styles, page heading, honesty disclosure banner, and return KPIs."""
    _inject_styles()
    kpis = load_kpis()
    meta = kpis["metadata"]

    banner_text = safe_text(meta["honesty_banner"])
    storm_start = safe_text(str(meta["storm_week_start"])[:16])
    storm_end = safe_text(str(meta["storm_week_end"])[:16])
    storm_hours = safe_text(meta["storm_week_hours"])
    peak_ts = safe_text(str(meta["peak_stress_timestamp_dk"])[:16])
    peak_idx = safe_text(meta["peak_stress_hour_idx"])
    gb_cap = safe_text(f"{float(meta['gb_utilization_denominator_mw']):.0f}")
    loss_pct = safe_text(f"{(1.0 - float(meta['gb_efficiency'])) * 100.0:.1f}")
    solver_name = safe_text(str(meta["solver"]).upper())

    st.markdown(f'<h1 class="dk-title">{safe_text(title)}</h1>', unsafe_allow_html=True)
    st.markdown(f'<p class="dk-subtitle">{safe_text(subtitle)}</p>', unsafe_allow_html=True)
    st.markdown(
        (
            '<div class="dk-banner">'
            f'<strong>Benchmark Disclosure:</strong> {banner_text}'
            '<div class="dk-banner-meta">'
            f'Storm window: <strong>{storm_start}</strong> to <strong>{storm_end} DK</strong> ({storm_hours} h)'
            f' &nbsp;·&nbsp; Mode A peak stress: <strong>{peak_ts} DK</strong> (hour idx {peak_idx})'
            f' &nbsp;·&nbsp; Great Belt HVDC: <strong>{gb_cap} MW</strong> ({loss_pct}% loss)'
            f' &nbsp;·&nbsp; Engine: <strong>{solver_name}</strong> precomputed artifacts'
            '</div></div>'
        ),
        unsafe_allow_html=True,
    )
    return kpis


def render_html_table(
    headers: list[str],
    rows: list[list[str]],
    numeric_cols: set[int] | None = None,
) -> None:
    """Render a crisp, zero-clipping responsive HTML table with strict safe_text escaping."""
    nums = numeric_cols or set()
    parts = ['<div class="dk-table-wrap"><table class="dk-table"><thead><tr>']
    for idx, hdr in enumerate(headers):
        cls = ' class="num"' if idx in nums else ""
        parts.append(f"<th{cls}>{safe_text(hdr)}</th>")
    parts.append("</tr></thead><tbody>")
    for r in rows:
        parts.append("<tr>")
        for idx, val in enumerate(r):
            cls = ' class="num"' if idx in nums else ""
            parts.append(f"<td{cls}>{safe_text(val)}</td>")
        parts.append("</tr>")
    parts.append("</tbody></table></div>")
    st.markdown("".join(parts), unsafe_allow_html=True)


def render_footer() -> None:
    """Render the verbatim required attribution footer on every page."""
    st.markdown(f'<div class="dk-footer">{safe_text(VERBATIM_FOOTER)}</div>', unsafe_allow_html=True)
