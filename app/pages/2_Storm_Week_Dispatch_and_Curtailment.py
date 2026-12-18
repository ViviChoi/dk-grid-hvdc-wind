"""Page 3: 168-Hour Storm Week Dispatch & Curtailment Economics (Mode B)."""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import streamlit as st

_APP_DIR = str(Path(__file__).resolve().parent.parent)
if _APP_DIR not in sys.path:
    sys.path.insert(0, _APP_DIR)

import utils  # noqa: E402

st.set_page_config(
    page_title="Storm Week Dispatch & BESS · DK Grid",
    page_icon="🌬️",
    layout="wide",
    initial_sidebar_state="expanded",
)

kpis = utils.apply_page_chrome(
    title="168-Hour Storm Week Dispatch & Curtailment Economics (Mode B)",
    subtitle=(
        "Synchronized 2025 DK1/DK2 wind curtailment, negative imbalance price regimes, "
        "Great Belt HVDC routing, landing BESS cycling, and wear-hurdle economics (H2)."
    ),
)

summary_df = utils.ordered_scenarios(utils.load_table("scenario_summary"))
hourly_df = utils.load_table("hourly_dispatch_168h")
storm_df = utils.load_table("dk_storm_week_2025").sort_values("timestamp_dk").reset_index(drop=True)
h2 = kpis["h2_economics"]
meta = kpis["metadata"]

label_map = utils.scenario_label_map(summary_df)
scenario_ids = list(label_map.keys())
default_idx = scenario_ids.index("s3a_dynamic_hvdc_bess_deg20") if "s3a_dynamic_hvdc_bess_deg20" in scenario_ids else 0

c_sel, c_opt1, c_opt2 = st.columns([2.2, 1.0, 1.0])
with c_sel:
    selected_sid = st.selectbox(
        "Dispatch Scenario",
        options=scenario_ids,
        index=default_idx,
        format_func=lambda sid: label_map[sid],
        key="dispatch_scenario",
    )
with c_opt1:
    st.markdown("<div style='height:1.7rem'></div>", unsafe_allow_html=True)
    show_s1_overlay = st.checkbox("Overlay S1 actual GB flow", value=True, key="dispatch_s1_overlay")
with c_opt2:
    st.markdown("<div style='height:1.7rem'></div>", unsafe_allow_html=True)
    show_neg_bands = st.checkbox("Shade negative imbalance hrs", value=True, key="dispatch_neg_bands")

by_id = summary_df.set_index("scenario_id")
s_row = by_id.loc[selected_sid]
s1_row = by_id.loc["s1_rigid_hvdc_baseline"]
s3a_row = by_id.loc["s3a_dynamic_hvdc_bess_deg20"]
s3b_row = by_id.loc["s3b_dynamic_hvdc_bess_deg0"]

sub = hourly_df.loc[hourly_df["scenario_id"] == selected_sid].sort_values("timestamp_dk").copy()
sub["total_wind_avail_mw"] = sub["dk1_wind_avail_mw"] + sub["dk2_wind_avail_mw"]
sub["total_wind_disp_mw"] = sub["dk1_wind_dispatch_mw"] + sub["dk2_wind_dispatch_mw"]
sub["total_wind_curt_mw"] = sub["dk1_wind_curtail_mw"] + sub["dk2_wind_curtail_mw"]
sub["neg_imb_any"] = (sub["dk1_imbalance_eur_mwh"] < 0.0) | (sub["dk2_imbalance_eur_mwh"] < 0.0)

gb_cap_mw = float(s_row["gb_capacity_mw"])
gb_denom_mw = float(meta["gb_utilization_denominator_mw"])
has_bess = bool(s_row["has_bess"])
c_deg_val = float(s3a_row["bess_c_deg_eur_mwh"])

s3a_hourly = hourly_df.loc[hourly_df["scenario_id"] == "s3a_dynamic_hvdc_bess_deg20"]
dk1_e_cap = float(s3a_hourly["dk1_bess_soc_mwh"].max())
dk2_e_cap = float(s3a_hourly["dk2_bess_soc_mwh"].max())

# Scenario KPI strip
m1, m2, m3, m4, m5 = st.columns(5)
with m1:
    cost_delta = float(s_row["total_cost_eur"]) - float(s1_row["total_cost_eur"])
    st.metric(
        "Total Cost (168 h)",
        utils.format_eur(float(s_row["total_cost_eur"]), 0),
        delta=f"{cost_delta:+,.0f} EUR vs S1",
        delta_color="inverse",
    )
with m2:
    curt_delta = float(s_row["total_curtailment_mwh"]) - float(s1_row["total_curtailment_mwh"])
    st.metric(
        "Wind Curtailment",
        utils.format_mwh(float(s_row["total_curtailment_mwh"]), 0),
        delta=f"{curt_delta:+,.0f} MWh vs S1",
        delta_color="inverse",
    )
with m3:
    curt_pct_delta = float(s_row["total_curtailment_pct"]) - float(s1_row["total_curtailment_pct"])
    st.metric(
        "Curtailment Share",
        f"{float(s_row['total_curtailment_pct']):.2f}%",
        delta=f"{curt_pct_delta:+.2f} pp vs S1",
        delta_color="inverse",
        help=f"Denominator: {float(s_row['total_wind_avail_mwh']):,.0f} MWh available wind.",
    )
with m4:
    st.metric(
        f"GB Util. ({gb_denom_mw:.0f} MW)",
        f"{float(s_row['gb_utilization_pct']):.2f}%",
        delta=f"{float(s_row['gb_throughput_mwh'])/1e3:,.1f} GWh thru",
        delta_color="off",
        help=f"Total Great Belt throughput: {float(s_row['gb_throughput_mwh']):,.1f} MWh.",
    )
with m5:
    if has_bess:
        st.metric(
            "BESS Discharged",
            utils.format_mwh(float(s_row["total_bess_discharge_mwh"]), 1),
            delta=f"{float(s_row['bess_efc']):.2f} EFC ({float(s_row['bess_total_e_nom_mwh']):.0f} MWh)",
            delta_color="normal",
        )
    else:
        st.metric(
            "BESS Discharged",
            "Disabled",
            delta="Select S3a/S3b or S4 +BESS",
            delta_color="off",
        )

# Synchronized 3-panel 168h timeline
st.markdown(f"### Synchronized 168-Hour Dispatch Timeline · `{label_map[selected_sid]}`")
fig_tl = make_subplots(
    rows=3,
    cols=1,
    shared_xaxes=True,
    vertical_spacing=0.065,
    row_heights=[0.40, 0.30, 0.30],
    specs=[[{"secondary_y": False}], [{"secondary_y": False}], [{"secondary_y": True}]],
    subplot_titles=(
        "DK1 + DK2 Wind Available vs Dispatched (MW) & Curtailment",
        "Great Belt Bidirectional Net Flow (MW, + = DK1 → DK2, − = DK2 → DK1)",
        f"Nodal BESS State of Charge (MWh: DK1 {dk1_e_cap:.0f}, DK2 {dk2_e_cap:.0f}) & Net Power (MW)",
    ),
)

# Panel 1: Wind available, dispatched, and curtailment shaded band
fig_tl.add_trace(
    go.Scatter(
        x=sub["timestamp_dk"],
        y=sub["total_wind_disp_mw"],
        mode="lines",
        name="Wind Dispatched (MW)",
        line={"color": utils.PALETTE["navy"], "width": 2.0},
        fill="tozeroy",
        fillcolor="rgba(15, 76, 129, 0.14)",
        hovertemplate="%{x|%Y-%m-%d %H:%M}<br>Dispatched: %{y:,.1f} MW<extra></extra>",
    ),
    row=1,
    col=1,
)
fig_tl.add_trace(
    go.Scatter(
        x=sub["timestamp_dk"],
        y=sub["total_wind_avail_mw"],
        mode="lines",
        name="Wind Available / Curtailed (MW)",
        line={"color": utils.PALETTE["vermilion"], "width": 1.6, "dash": "dot"},
        fill="tonexty",
        fillcolor="rgba(213, 94, 0, 0.24)",
        customdata=np.column_stack(
            [sub["total_wind_curt_mw"], sub["dk1_imbalance_eur_mwh"], sub["dk2_imbalance_eur_mwh"]]
        ),
        hovertemplate=(
            "%{x|%Y-%m-%d %H:%M}<br>Available: %{y:,.1f} MW<br>"
            "Curtailed: %{customdata[0]:,.1f} MW<br>"
            "Imb DK1/DK2: €%{customdata[1]:.1f} / €%{customdata[2]:.1f}/MWh<extra></extra>"
        ),
    ),
    row=1,
    col=1,
)

# Negative imbalance price vertical bands (merged contiguous intervals for fast rendering)
if show_neg_bands:
    neg_flags = sub["neg_imb_any"].to_numpy()
    ts_vals = sub["timestamp_dk"].to_list()
    i = 0
    n_pts = len(ts_vals)
    while i < n_pts:
        if neg_flags[i]:
            start_ts = ts_vals[i]
            j = i
            while j + 1 < n_pts and neg_flags[j + 1]:
                j += 1
            end_ts = ts_vals[j] + pd.Timedelta(hours=1)
            fig_tl.add_vrect(
                x0=start_ts,
                x1=end_ts,
                fillcolor="rgba(230, 159, 0, 0.14)",
                line_width=0,
                layer="below",
                row=1,
                col=1,
            )
            i = j + 1
        else:
            i += 1

# Panel 2: Great Belt Net Flow
if show_s1_overlay and selected_sid != "s1_rigid_hvdc_baseline":
    fig_tl.add_trace(
        go.Scatter(
            x=sub["timestamp_dk"],
            y=sub["gb_hist_flow_mw"],
            mode="lines",
            name="2025 Actual GB Flow (S1)",
            line={"color": utils.PALETTE["slate"], "width": 1.5, "dash": "dash"},
            hovertemplate="%{x|%Y-%m-%d %H:%M}<br>S1 Actual: %{y:+,.1f} MW<extra></extra>",
        ),
        row=2,
        col=1,
    )
fig_tl.add_trace(
    go.Scatter(
        x=sub["timestamp_dk"],
        y=sub["gb_net_flow_mw"],
        mode="lines",
        name="Scenario GB Net Flow (MW)",
        line={"color": utils.PALETTE["blue"], "width": 2.2},
        hovertemplate="%{x|%Y-%m-%d %H:%M}<br>GB Flow: %{y:+,.1f} MW<extra></extra>",
    ),
    row=2,
    col=1,
)
if gb_cap_mw > 0.0:
    for limit_val in (gb_cap_mw, -gb_cap_mw):
        fig_tl.add_hline(
            y=limit_val,
            line_dash="dot",
            line_color=utils.PALETTE["crimson"],
            line_width=1.2,
            row=2,
            col=1,
        )
fig_tl.add_hline(y=0.0, line_color="#9CA3AF", line_width=0.9, row=2, col=1)

# Panel 3: Nodal BESS SOC & Charge/Discharge Net Power
if has_bess:
    net_bess_mw = (sub["dk1_bess_discharge_mw"] + sub["dk2_bess_discharge_mw"]) - (
        sub["dk1_bess_charge_mw"] + sub["dk2_bess_charge_mw"]
    )
    fig_tl.add_trace(
        go.Bar(
            x=sub["timestamp_dk"],
            y=net_bess_mw,
            name="Net BESS Power (+Dis/−Chg MW)",
            marker_color=[
                utils.PALETTE["green"] if v >= 0 else utils.PALETTE["sky"] for v in net_bess_mw
            ],
            opacity=0.38,
            hovertemplate="%{x|%Y-%m-%d %H:%M}<br>Net BESS: %{y:+,.1f} MW<extra></extra>",
        ),
        row=3,
        col=1,
        secondary_y=True,
    )
    fig_tl.add_trace(
        go.Scatter(
            x=sub["timestamp_dk"],
            y=sub["dk1_bess_soc_mwh"],
            mode="lines",
            name=f"DK1 SOC (MWh, cap {dk1_e_cap:.0f})",
            line={"color": utils.PALETTE["navy"], "width": 2.0},
            hovertemplate="%{x|%Y-%m-%d %H:%M}<br>DK1 SOC: %{y:,.1f} MWh<extra></extra>",
        ),
        row=3,
        col=1,
        secondary_y=False,
    )
    fig_tl.add_trace(
        go.Scatter(
            x=sub["timestamp_dk"],
            y=sub["dk2_bess_soc_mwh"],
            mode="lines",
            name=f"DK2 SOC (MWh, cap {dk2_e_cap:.0f})",
            line={"color": utils.PALETTE["orange"], "width": 2.0},
            hovertemplate="%{x|%Y-%m-%d %H:%M}<br>DK2 SOC: %{y:,.1f} MWh<extra></extra>",
        ),
        row=3,
        col=1,
        secondary_y=False,
    )
    fig_tl.update_yaxes(title_text="Net MW", row=3, col=1, secondary_y=True)
else:
    mid_ts = sub["timestamp_dk"].iloc[len(sub) // 2]
    fig_tl.add_trace(
        go.Scatter(x=[sub["timestamp_dk"].iloc[0], sub["timestamp_dk"].iloc[-1]], y=[0, 0], mode="lines", line={"color": "#E5E7EB"}, showlegend=False),
        row=3,
        col=1,
        secondary_y=False,
    )
    fig_tl.add_annotation(
        x=mid_ts,
        y=0.5,
        text="No BESS enabled in this scenario — select S3a, S3b, or S4 (+BESS) to inspect SOC trajectories.",
        showarrow=False,
        font={"size": 12, "color": "#4B5563"},
        bgcolor="#F6F8FA",
        bordercolor="#D1D5DB",
        borderwidth=1,
        borderpad=6,
        row=3,
        col=1,
    )

fig_tl.update_layout(
    legend={
        "orientation": "h",
        "traceorder": "normal",
        "yanchor": "bottom",
        "y": 1.045,
        "x": 0.0,
        "font": {"size": 11},
    },
    barmode="relative",
)
utils.apply_plotly_defaults(
    fig_tl,
    height=740,
    margin={"l": 64, "r": 56, "t": 72, "b": 42},
)
fig_tl.update_yaxes(title_text="Power (MW)", tickformat=",.0f", row=1, col=1)
fig_tl.update_yaxes(
    title_text="Flow (MW)",
    range=[-gb_denom_mw * 1.12, gb_denom_mw * 1.12],
    tickformat=",.0f",
    row=2,
    col=1,
)
fig_tl.update_yaxes(title_text="SOC (MWh)", row=3, col=1, secondary_y=False)
if not has_bess:
    fig_tl.update_yaxes(range=[0, 1], showticklabels=False, row=3, col=1, secondary_y=False)
    fig_tl.update_yaxes(visible=False, row=3, col=1, secondary_y=True)
fig_tl.update_xaxes(title_text="Denmark Local Time (Europe/Copenhagen)", row=3, col=1)
st.plotly_chart(fig_tl, width="stretch")

if show_neg_bands:
    neg_hr_count = int(sub["neg_imb_any"].sum())
    st.caption(
        f"Amber shaded bands in Panel 1 mark the **{neg_hr_count} / {len(sub)} hours** where either "
        "DK1 or DK2 realized a negative 2025 imbalance settlement price (< €0/MWh)."
    )

# Real 2025 DA & Imbalance Price Volatility Chart
st.markdown("### Real 2025 Day-Ahead & Imbalance Price Volatility")
min_imb_col = "dk1_imbalance_eur_mwh" if float(storm_df["dk1_imbalance_eur_mwh"].min()) <= float(storm_df["dk2_imbalance_eur_mwh"].min()) else "dk2_imbalance_eur_mwh"
min_imb_idx = storm_df[min_imb_col].idxmin()
min_imb_row = storm_df.loc[min_imb_idx]
min_imb_ts = min_imb_row["timestamp_dk"]
min_imb_val = float(min_imb_row[min_imb_col])
min_imb_zone = "DK1" if min_imb_col.startswith("dk1") else "DK2"

fig_px = go.Figure()
fig_px.add_trace(
    go.Scatter(
        x=storm_df["timestamp_dk"],
        y=storm_df["dk1_price_da_eur_mwh"],
        mode="lines",
        name="DK1 Day-Ahead (€/MWh)",
        line={"color": utils.PALETTE["navy"], "width": 1.8},
        hovertemplate="%{x|%Y-%m-%d %H:%M}<br>DK1 DA: €%{y:,.2f}/MWh<extra></extra>",
    )
)
fig_px.add_trace(
    go.Scatter(
        x=storm_df["timestamp_dk"],
        y=storm_df["dk2_price_da_eur_mwh"],
        mode="lines",
        name="DK2 Day-Ahead (€/MWh)",
        line={"color": utils.PALETTE["sky"], "width": 1.5, "dash": "dash"},
        hovertemplate="%{x|%Y-%m-%d %H:%M}<br>DK2 DA: €%{y:,.2f}/MWh<extra></extra>",
    )
)
fig_px.add_trace(
    go.Scatter(
        x=storm_df["timestamp_dk"],
        y=storm_df["dk1_imbalance_eur_mwh"],
        mode="lines",
        name="DK1 Imbalance (€/MWh)",
        line={"color": utils.PALETTE["vermilion"], "width": 1.7},
        hovertemplate="%{x|%Y-%m-%d %H:%M}<br>DK1 Imb: €%{y:,.2f}/MWh<extra></extra>",
    )
)
fig_px.add_trace(
    go.Scatter(
        x=storm_df["timestamp_dk"],
        y=storm_df["dk2_imbalance_eur_mwh"],
        mode="lines",
        name="DK2 Imbalance (€/MWh)",
        line={"color": utils.PALETTE["orange"], "width": 1.4, "dash": "dot"},
        hovertemplate="%{x|%Y-%m-%d %H:%M}<br>DK2 Imb: €%{y:,.2f}/MWh<extra></extra>",
    )
)
fig_px.add_hline(y=0.0, line_color=utils.PALETTE["ink"], line_dash="dash", line_width=1.0)
fig_px.add_annotation(
    x=min_imb_ts,
    y=min_imb_val,
    text=f"Deepest imb: €{min_imb_val:,.1f}/MWh ({min_imb_zone})",
    showarrow=True,
    arrowhead=2,
    ax=-95,
    ay=-26,
    font={"size": 10.5, "color": utils.PALETTE["crimson"]},
    bgcolor="#FEF2F2",
    bordercolor=utils.PALETTE["crimson"],
    borderwidth=1,
    borderpad=3,
)
fig_px.update_layout(legend={"orientation": "h", "yanchor": "bottom", "y": 1.02, "x": 0.0})
utils.apply_plotly_defaults(
    fig_px,
    height=300,
    margin={"l": 60, "r": 24, "t": 44, "b": 44},
)
fig_px.update_yaxes(title_text="Price (€/MWh)")
fig_px.update_xaxes(title_text="Denmark Local Time")
st.plotly_chart(fig_px, width="stretch")

# H2 BESS Wear Ablation & Curtailment Crossover
st.markdown(f"### H2 · BESS Wear Hurdle ({c_deg_val:.0f} vs 0 €/MWh) & Curtailment Crossover")
h2c1, h2c2, h2c3, h2c4 = st.columns(4)
with h2c1:
    st.metric(
        "Low-Value Cycling Eliminated",
        f"-{float(h2['wear_eliminated_mwh']):,.1f} MWh",
        delta=f"-{float(h2['wear_eliminated_pct']):.2f}% vs S3b (c_deg=0)",
        delta_color="inverse",
        help="Fewer sub-hurdle cycles reduces unnecessary battery aging.",
    )
with h2c2:
    st.metric(
        "Retained vs Eliminated Value",
        f"€{float(h2['s3a_avg_net_saving_eur_per_mwh']):.2f}/MWh",
        delta=f"Cut cycles: €{float(h2['eliminated_cycles_marginal_value_eur_per_mwh']):.2f} < €{c_deg_val:.0f}",
        delta_color="off",
    )
with h2c3:
    st.metric(
        "Hourly Crossover Split",
        f"{int(h2['wear_eliminated_discharge_hours'])} h / {int(h2['curtailment_beats_bess_hours'])} h",
        delta="wear-cut / curt. > BESS",
        delta_color="off",
        help=(
            f"{int(h2['wear_eliminated_discharge_hours'])} wear_eliminated_discharge_hours; "
            f"{int(h2['curtailment_beats_bess_hours'])} curtailment_beats_bess_hours."
        ),
    )
with h2c4:
    imb_delta = float(h2["s3a_unclipped_imb_net_eur"]) - float(h2["s3b_unclipped_imb_revenue_eur"])
    st.metric(
        "Unclipped Imb. Net Profit (S3a)",
        utils.format_eur(float(h2["s3a_unclipped_imb_net_eur"]), 0),
        delta=f"{imb_delta:+,.0f} EUR vs S3b (€{float(h2['s3b_unclipped_imb_revenue_eur']):,.0f})",
        delta_color="normal",
        help="Post-dispatch revenue evaluated against unclipped 2025 Energinet imbalance prices, net of wear.",
    )

col_h2_l, col_h2_r = st.columns(2)
with col_h2_l:
    fig_hurdle = go.Figure(
        data=[
            go.Bar(
                x=[
                    f"Eliminated Cycles<br>({float(h2['wear_eliminated_mwh']):,.0f} MWh)",
                    f"Wear Hurdle<br>(c_deg)",
                    f"Retained S3a Cycles<br>({float(h2['s3a_discharged_mwh']):,.0f} MWh)",
                ],
                y=[
                    float(h2["eliminated_cycles_marginal_value_eur_per_mwh"]),
                    c_deg_val,
                    float(h2["s3a_avg_net_saving_eur_per_mwh"]),
                ],
                marker_color=[utils.PALETTE["slate"], utils.PALETTE["orange"], utils.PALETTE["green"]],
                text=[
                    f"€{float(h2['eliminated_cycles_marginal_value_eur_per_mwh']):.2f}",
                    f"€{c_deg_val:.2f}",
                    f"€{float(h2['s3a_avg_net_saving_eur_per_mwh']):.2f}",
                ],
                textposition="outside",
                cliponaxis=False,
                hovertemplate="%{x}<br>Value: €%{y:.2f}/MWh<extra></extra>",
            )
        ]
    )
    utils.apply_plotly_defaults(
        fig_hurdle,
        height=330,
        title="Marginal Value vs Degradation Hurdle (€/MWh Discharged)",
        margin={"l": 56, "r": 20, "t": 48, "b": 56},
    )
    fig_hurdle.update_yaxes(
        title_text="€/MWh",
        range=[0, float(h2["s3a_avg_net_saving_eur_per_mwh"]) * 1.22],
    )
    st.plotly_chart(fig_hurdle, width="stretch")

with col_h2_r:
    fig_ledger = go.Figure(
        data=[
            go.Bar(
                name=f"S3a (c_deg={c_deg_val:.0f} €/MWh)",
                x=["Gross Imbalance Revenue", "Battery Wear Cost", "Net Profit After Wear"],
                y=[
                    float(h2["s3a_unclipped_imb_revenue_eur"]),
                    float(s3a_row["bess_wear_cost_eur"]),
                    float(h2["s3a_unclipped_imb_net_eur"]),
                ],
                marker_color=utils.PALETTE["navy"],
                text=[
                    f"€{float(h2['s3a_unclipped_imb_revenue_eur'])/1e3:,.1f}k",
                    f"€{float(s3a_row['bess_wear_cost_eur'])/1e3:,.1f}k",
                    f"€{float(h2['s3a_unclipped_imb_net_eur'])/1e3:,.1f}k",
                ],
                textposition="outside",
                cliponaxis=False,
                hovertemplate="S3a · %{x}: €%{y:,.0f}<extra></extra>",
            ),
            go.Bar(
                name="S3b (c_deg=0 €/MWh)",
                x=["Gross Imbalance Revenue", "Battery Wear Cost", "Net Profit After Wear"],
                y=[
                    float(h2["s3b_unclipped_imb_revenue_eur"]),
                    float(s3b_row["bess_wear_cost_eur"]),
                    float(h2["s3b_unclipped_imb_revenue_eur"]),
                ],
                marker_color=utils.PALETTE["orange"],
                text=[
                    f"€{float(h2['s3b_unclipped_imb_revenue_eur'])/1e3:,.1f}k",
                    f"€{float(s3b_row['bess_wear_cost_eur'])/1e3:,.1f}k",
                    f"€{float(h2['s3b_unclipped_imb_revenue_eur'])/1e3:,.1f}k",
                ],
                textposition="outside",
                cliponaxis=False,
                hovertemplate="S3b · %{x}: €%{y:,.0f}<extra></extra>",
            ),
        ]
    )
    fig_ledger.update_layout(barmode="group", legend={"orientation": "h", "yanchor": "bottom", "y": 1.02, "x": 0.0})
    utils.apply_plotly_defaults(
        fig_ledger,
        height=340,
        title="Unclipped 2025 Imbalance-Price Merchant Ledger (EUR)",
        margin={"l": 60, "r": 20, "t": 80, "b": 52},
    )
    max_eur_bar = max(
        float(h2["s3a_unclipped_imb_revenue_eur"]),
        float(h2["s3b_unclipped_imb_revenue_eur"]),
    )
    fig_ledger.update_yaxes(title_text="EUR", range=[0, max_eur_bar * 1.22], tickformat=",.0f")
    st.plotly_chart(fig_ledger, width="stretch")

st.caption(
    f"S3a charged **{float(h2['s3a_charge_neg_imb_mwh']):,.1f} MWh** during negative imbalance hours "
    f"(discharged **{float(h2['s3a_discharged_mwh']):,.1f} MWh** / **{float(s3a_row['bess_efc']):.2f} EFC**); "
    f"S3b charged **{float(h2['s3b_charge_neg_imb_mwh']):,.1f} MWh** "
    f"(discharged **{float(h2['s3b_discharged_mwh']):,.1f} MWh** / **{float(s3b_row['bess_efc']):.2f} EFC**). "
    "Note: LP dispatch uses non-negative DA-anchored merit order to avoid paid-sink distortion; "
    "perfect 168h foresight upper-bounds realized battery arbitrage revenue."
)

utils.render_footer()
