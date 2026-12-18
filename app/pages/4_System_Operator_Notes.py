"""Page 5: System Operator's Notes & Extreme Storm-Day Post-Mortems."""

from __future__ import annotations

import re
import sys
from pathlib import Path

import plotly.graph_objects as go
import streamlit as st

_APP_DIR = str(Path(__file__).resolve().parent.parent)
if _APP_DIR not in sys.path:
    sys.path.insert(0, _APP_DIR)

import utils  # noqa: E402

st.set_page_config(
    page_title="System Operator's Notes · DK Grid",
    page_icon="📋",
    layout="wide",
    initial_sidebar_state="expanded",
)

kpis = utils.apply_page_chrome(
    title="System Operator's Notes & Extreme Storm-Day Post-Mortems",
    subtitle=(
        "Dual-island operating architecture, ADR-006 external corridor caveats, "
        "three extreme storm-day briefings, and realistic engineering boundaries."
    ),
)

meta = kpis["metadata"]
extreme_days = kpis["extreme_days"]
hourly_df = utils.load_table("hourly_dispatch_168h")
summary_df = utils.load_table("scenario_summary").set_index("scenario_id")
raw_h1_caveat = str(
    next(h["caveat"] for h in kpis["hypotheses"] if h["hypothesis_id"] == "H1")
)
h1_caveat = utils.safe_text(
    re.sub(r"^\s*ADR-006\s+transit-corridor\s+caveat\s*:\s*", "", raw_h1_caveat, flags=re.IGNORECASE)
)

# Operational Architecture & Provenance (equal-height CSS 2-column grid)
gb_cap = float(meta["gb_utilization_denominator_mw"])
loss_pct = (1.0 - float(meta["gb_efficiency"])) * 100.0
bess_rte = float(meta["bess_round_trip_efficiency"]) * 100.0
bess_total = float(summary_df.loc["s3a_dynamic_hvdc_bess_deg20", "bess_total_e_nom_mwh"])
bess_cdeg = float(summary_df.loc["s3a_dynamic_hvdc_bess_deg20", "bess_c_deg_eur_mwh"])
n_scenarios = len(summary_df)
storm_hours = int(meta["storm_week_hours"])
mode_a_pts = int(kpis["mode_a_summary"]["total_sweep_points"])
mode_b_wall = utils.safe_text(f"{float(meta['mode_b_wall_time_s']):.2f}")
mode_b_opt = utils.safe_text(f"{float(meta['mode_b_total_opt_time_s']):.2f}")
mode_b_pf = utils.safe_text(f"{float(meta['mode_b_total_pf_time_s']):.2f}")
mode_a_wall = utils.safe_text(f"{float(meta['mode_a_wall_time_s']):.2f}")
pipe_wall = utils.safe_text(f"{float(meta['pipeline_wall_time_s']):.2f}")
bundle_mib = utils.safe_text(f"{int(kpis['total_processed_bytes']) / (1024 * 1024):.2f}")
n_artifacts = len(kpis["artifact_sizes_bytes"])

st.markdown(
    (
        '<div class="dk-card-grid dk-card-grid-2">'
        f'<div class="dk-card" style="border-top:4px solid {utils.safe_color("#0F4C81")};">'
        '<div>'
        '<div class="dk-card-title" style="font-size:1.05rem;margin-bottom:0.55rem;">'
        'Dual-Island Operational Architecture</div>'
        '<div class="dk-card-body" style="font-size:0.85rem;line-height:1.58;">'
        '<strong>• Two Asynchronous 50 Hz Grids:</strong> '
        '<code>DK1</code> (Western Denmark — Continental Europe / RGCE) and '
        '<code>DK2</code> (Eastern Denmark — Nordic Synchronous Area) share zero AC tie lines. '
        'Modeling each island as its own IEEE 14-bus network with a dedicated AC slack bus '
        'prevents singular Jacobian matrices in full AC power flow.<br>'
        '<strong>• Storebælt Great Belt HVDC Bridge:</strong> Stylized as a bidirectional complementary '
        f'<code>{utils.safe_text(f"{gb_cap:.0f}")} MW</code> LCC link pair with '
        f'<strong>{utils.safe_text(f"{loss_pct:.1f}")}%</strong> converter/cable loss '
        'connecting HV buses <code>DK1_b3</code> ↔ <code>DK2_b3</code>.<br>'
        f'<strong>• Landing-Node BESS:</strong> <code>{utils.safe_text(f"{bess_total:.0f}")} MWh</code> '
        f'total storage ({utils.safe_text(f"{bess_rte:.0f}")}% round-trip efficiency, '
        f'€{utils.safe_text(f"{bess_cdeg:.0f}")}/MWh wear hurdle) sited directly at the HVDC landing hubs '
        'to absorb surplus wind, relieve local thermal limits, and buffer bipolar HVDC trips.<br>'
        f'<strong>• ADR-006 External Transit-Corridor Caveat:</strong> {h1_caveat}'
        '</div></div></div>'
        f'<div class="dk-card" style="border-top:4px solid {utils.safe_color("#009E73")};">'
        '<div>'
        '<div class="dk-card-title" style="font-size:1.05rem;margin-bottom:0.55rem;">'
        'Compute &amp; Artifact Provenance</div>'
        '<div class="dk-card-body" style="font-size:0.85rem;line-height:1.64;">'
        f'<strong>Solver:</strong> {utils.safe_text(str(meta["solver"]).upper())} '
        f'{utils.safe_text(meta["highs_version"])}<br>'
        f'<strong>PyPSA:</strong> {utils.safe_text(meta["pypsa_version"])} '
        f'&nbsp;|&nbsp; <strong>pandas:</strong> {utils.safe_text(meta["pandas_version"])}<br>'
        f'<strong>Mode B ({n_scenarios}×{storm_hours}h SCLOPF + AC PF):</strong> {mode_b_wall} s wall '
        f'({mode_b_opt} s opt, {mode_b_pf} s PF)<br>'
        f'<strong>Mode A ({mode_a_pts}-pt Sweep + AC PF):</strong> {mode_a_wall} s wall<br>'
        f'<strong>Total Pipeline Wall Time:</strong> {pipe_wall} s<br>'
        f'<strong>Processed Bundle Size:</strong> {bundle_mib} MiB '
        f'({n_artifacts} read-only files)<br>'
        f'<strong>Schema Version:</strong> {utils.safe_text(kpis["schema_version"])}<br>'
        '<strong>Cloud Runtime:</strong> 5-package allowlist '
        '(<code>numpy</code>, <code>pandas</code>, <code>plotly</code>, '
        '<code>pyarrow</code>, <code>streamlit</code>)'
        '</div></div></div>'
        '</div>'
    ),
    unsafe_allow_html=True,
)

# Three Extreme Storm-Day Post-Mortem Cards (equal-height CSS grid, strict escaping)
st.markdown("### Three Extreme Storm-Day Post-Mortem Briefings")
accent_palette = [
    utils.safe_color("#0F4C81"),
    utils.safe_color("#D55E00"),
    utils.safe_color("#009E73"),
]
bg_palette = [
    utils.safe_color("#EFF6FF"),
    utils.safe_color("#FEF2F2"),
    utils.safe_color("#ECFDF5"),
]
fg_palette = [
    utils.safe_color("#1E3A8A"),
    utils.safe_color("#991B1B"),
    utils.safe_color("#065F46"),
]

card_html: list[str] = ['<div class="dk-card-grid dk-card-grid-3">']
for idx, day in enumerate(extreme_days):
    border_c = accent_palette[idx % len(accent_palette)]
    badge_bg = bg_palette[idx % len(bg_palette)]
    badge_fg = fg_palette[idx % len(fg_palette)]

    rank_s = utils.safe_text(f"DAY #{day['rank']}")
    date_s = utils.safe_text(day["date"])
    arch_s = utils.safe_text(day["archetype"])
    headline_s = utils.safe_text(day["headline"])
    takeaway_s = utils.safe_text(day["takeaway"])

    pen_s = utils.safe_text(f"{float(day['dk1_peak_penetration_pct']):.1f}%")
    gb_range_s = utils.safe_text(
        f"{float(day['gb_min_flow_mw']):+.0f} to {float(day['gb_max_flow_mw']):+.0f} MW"
    )
    min_imb_s = utils.safe_text(
        f"DK1 €{float(day['dk1_min_imb_eur_mwh']):,.1f} / DK2 €{float(day['dk2_min_imb_eur_mwh']):,.1f}"
    )
    neg_h_s = utils.safe_text(f"{int(day['neg_imb_hours_either'])} h")
    peak_load_s = utils.safe_text(f"{float(day['peak_total_load_mw']):,.0f} MW")
    cost_prog_s = utils.safe_text(
        f"€{float(day['s1_cost_eur']):,.0f} → €{float(day['s2_cost_eur']):,.0f} → €{float(day['s3a_cost_eur']):,.0f}"
    )
    curt_prog_s = utils.safe_text(
        f"{float(day['s1_curtailment_mwh']):,.0f} → {float(day['s2_curtailment_mwh']):,.0f} → {float(day['s3a_curtailment_mwh']):,.0f} MWh"
    )
    bess_s = utils.safe_text(
        f"Chg {float(day['s3a_bess_charge_mwh']):,.1f} / Dis {float(day['s3a_bess_discharge_mwh']):,.1f} MWh"
    )
    ac_s = utils.safe_text(
        f"S1 {float(day['max_ac_line_loading_pct_s1']):.1f}% · S2 {float(day['max_ac_line_loading_pct_s2']):.1f}%"
    )

    card_html.append(
        f'<div class="dk-card" style="border-top: 4px solid {border_c};">'
        f'<div>'
        f'<div class="dk-card-head">'
        f'<span class="dk-badge" style="background:{badge_bg};color:{badge_fg};">{rank_s}</span>'
        f'<span style="font-size:0.86rem;font-weight:700;color:{utils.safe_color("#374151")};">{date_s}</span>'
        f'</div>'
        f'<div class="dk-card-title">{arch_s}</div>'
        f'<div class="dk-card-metric">{headline_s}</div>'
        f'<div class="dk-card-body">'
        f'<strong>DK1 Peak Wind Pen.:</strong> {pen_s} &nbsp;·&nbsp; <strong>Peak Load:</strong> {peak_load_s}<br>'
        f'<strong>Historical GB Flow:</strong> {gb_range_s}<br>'
        f'<strong>Min Imb. Price:</strong> {min_imb_s} ({neg_h_s} &lt; €0)<br>'
        f'<strong>Cost (S1→S2→S3a):</strong> {cost_prog_s}<br>'
        f'<strong>Curt. (S1→S2→S3a):</strong> {curt_prog_s}<br>'
        f'<strong>S3a BESS:</strong> {bess_s}<br>'
        f'<strong>Max AC Line:</strong> {ac_s}'
        f'</div>'
        f'</div>'
        f'<div class="dk-card-caveat"><strong>Operator Takeaway:</strong> {takeaway_s}</div>'
        f'</div>'
    )
card_html.append("</div>")
st.markdown("".join(card_html), unsafe_allow_html=True)

# Daily Storm-Week Comparison Chart (aggregated directly from hourly_dispatch_168h.parquet)
st.markdown("### Daily Storm-Week Progression (S1 vs S2 vs S3a)")
core_sids = ["s1_rigid_hvdc_baseline", "s2_dynamic_hvdc_valve", "s3a_dynamic_hvdc_bess_deg20"]
core_h = hourly_df.loc[hourly_df["scenario_id"].isin(core_sids)].copy()
core_h["date"] = core_h["timestamp_dk"].dt.strftime("%Y-%m-%d")
core_h["total_curt_mw"] = core_h["dk1_wind_curtail_mw"] + core_h["dk2_wind_curtail_mw"]
daily = (
    core_h.groupby(["date", "scenario_id"], as_index=False)
    .agg(daily_cost_eur=("hourly_system_cost_eur", "sum"), daily_curt_mwh=("total_curt_mw", "sum"))
    .sort_values("date")
)
extreme_dates = {str(d["date"]) for d in extreme_days}

all_dates = sorted(daily["date"].unique().tolist())
date_labels = [f"{d[5:]}*" if d in extreme_dates else d[5:] for d in all_dates]

col_d1, col_d2 = st.columns(2)
series_meta = [
    ("s1_rigid_hvdc_baseline", "S1 Rigid HVDC", utils.PALETTE["slate"]),
    ("s2_dynamic_hvdc_valve", "S2 Dynamic HVDC", utils.PALETTE["navy"]),
    ("s3a_dynamic_hvdc_bess_deg20", f"S3a +BESS ({bess_cdeg:.0f} €/MWh)", utils.PALETTE["green"]),
]
with col_d1:
    fig_dc = go.Figure()
    for sid, lbl, clr in series_meta:
        s_d = daily.loc[daily["scenario_id"] == sid].sort_values("date")
        fig_dc.add_trace(
            go.Bar(
                name=lbl,
                x=s_d["date"],
                y=s_d["daily_curt_mwh"],
                marker_color=clr,
                hovertemplate=f"{lbl}<br>%{{x}}: %{{y:,.0f}} MWh<extra></extra>",
            )
        )
    fig_dc.update_layout(barmode="group", legend={"orientation": "h", "yanchor": "bottom", "y": 1.02, "x": 0.0})
    utils.apply_plotly_defaults(
        fig_dc,
        height=335,
        title="Daily Wind Curtailment by Scenario (MWh)",
        margin={"l": 56, "r": 16, "t": 80, "b": 48},
    )
    fig_dc.update_yaxes(title_text="Curtailment (MWh)", tickformat=",.0f")
    fig_dc.update_xaxes(type="category", categoryorder="array", categoryarray=all_dates, tickmode="array", tickvals=all_dates, ticktext=date_labels)
    st.plotly_chart(fig_dc, width="stretch")

with col_d2:
    fig_dcost = go.Figure()
    for sid, lbl, clr in series_meta:
        s_d = daily.loc[daily["scenario_id"] == sid].sort_values("date")
        fig_dcost.add_trace(
            go.Bar(
                name=lbl,
                x=s_d["date"],
                y=s_d["daily_cost_eur"] / 1e6,
                marker_color=clr,
                hovertemplate=f"{lbl}<br>%{{x}}: €%{{y:,.3f}}M<extra></extra>",
            )
        )
    fig_dcost.update_layout(barmode="group", legend={"orientation": "h", "yanchor": "bottom", "y": 1.02, "x": 0.0})
    utils.apply_plotly_defaults(
        fig_dcost,
        height=335,
        title="Daily System Cost by Scenario (Million EUR)",
        margin={"l": 56, "r": 16, "t": 80, "b": 48},
    )
    fig_dcost.update_yaxes(title_text="Cost (Million EUR)", tickformat=".2f")
    fig_dcost.update_xaxes(type="category", categoryorder="array", categoryarray=all_dates, tickmode="array", tickvals=all_dates, ticktext=date_labels)
    st.plotly_chart(fig_dcost, width="stretch")

st.caption("* Asterisk marks the three extreme storm-day post-mortem dates highlighted above.")

# Engineering Limitations & Methodology Checklist (full-wrap HTML table, zero clipping)
st.markdown("### Realistic Engineering Limitations & Modeling Scope")
utils.render_html_table(
    ["Dimension", "Benchmark Assumption", "Real Danish / Nordic TSO Reality"],
    [
        [
            "Network Topology",
            "2× IEEE 14-bus stylized synchronous islands (28 buses, 41 branches incl. HVDC).",
            "Energinet 400/150 kV meshed grid, radial North Sea hubs, subsea reactive compensation, OLTC taps & SVC/STATCOMs.",
        ],
        [
            "External Interconnectors (ADR-006)",
            "Closed DK1 + DK2 dual-island system bridged only by Storebælt HVDC.",
            "Viking Link (GB), COBRAcable (NL), Skagerrak (NO), Konti-Skan/Øresund (SE), and DK1–DE AC corridors absorb major wind surpluses.",
        ],
        [
            "Time Resolution & Dynamics",
            "Hourly steady-state SCLOPF + AC PF (no inertial/EMT simulation).",
            "PT15M intra-hour ramps, millisecond LCC HVDC commutation failures, FFR/FCR frequency nadir, and converter control loops.",
        ],
        [
            "Voltage Setpoints (H4)",
            "Preserves native IEEE-14 PV/Slack bus targets (1.06, 1.07, 1.09 p.u.).",
            "Over-1.05 p.u. bus-hours stem from benchmark PV/Slack setpoints; HV PQ buses stay within 0.95–1.05 p.u. with zero wind runaway.",
        ],
        [
            "LP Basis Degeneracy (Mode A)",
            "Uniform 0 €/MWh wind curtailment cost across buses in single-hour DC-OPF.",
            "Alternative optimal LP bases pivot curtailment between wind buses at equal objective cost, creating non-monotonic AC loading swings.",
        ],
        [
            "Market & Foresight",
            "Perfect 168h foresight, price-taker dispatch, pre-tax/tariff EUR ledger.",
            "Forecast errors, grid tariffs, ancillary reservation opportunity cost, and self-cannibalizing imbalance spreads reduce realized arbitrage.",
        ],
    ],
)

utils.render_footer()
