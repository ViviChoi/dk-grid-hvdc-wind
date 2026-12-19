"""Page 4: Great Belt Contingency Stress (H3) & Dual-Island AC Physics Audit (H4)."""

from __future__ import annotations

import sys
from pathlib import Path

import plotly.graph_objects as go
import streamlit as st

_APP_DIR = str(Path(__file__).resolve().parent.parent)
if _APP_DIR not in sys.path:
    sys.path.insert(0, _APP_DIR)

import utils  # noqa: E402

st.set_page_config(
    page_title="Contingency Stress & AC Audit · DK Grid",
    page_icon="🛡️",
    layout="wide",
    initial_sidebar_state="expanded",
)

kpis = utils.apply_page_chrome(
    title="Great Belt Contingency Stress (H3) & Dual-Island AC Audit (H4)",
    subtitle=(
        "Non-linear capacity-loss cliffs across 600 → 300 → 0 MW Great Belt ratings, landing BESS "
        "shock buffering, and full Dual-Slack AC power-flow voltage & reactive-loading diagnostics."
    ),
)

cont_df = utils.load_table("great_belt_contingency")
summary_df = utils.ordered_scenarios(utils.load_table("scenario_summary"))
volt_df = utils.load_table("ac_bus_voltage_summary")
audit_df = utils.load_table("ac_physics_audit_168h")

h3 = kpis["h3_contingency"]
h4 = kpis["h4_ac_audit"]
mode_a = kpis["mode_a_summary"]

# --- SECTION 1: H3 CONTINGENCY CLIFF ---
st.markdown("### H3 · Non-Linear Great Belt Contingency Cliff (600 → 300 → 0 MW)")

c1, c2, c3, c4 = st.columns(4)
with c1:
    st.metric(
        "Cost Cliff (0 MW Split)",
        f"+{utils.format_eur(float(h3['cost_jump_600_to_0_eur']), 0)}",
        delta=f"{float(h3['cost_jump_nonlinearity_ratio']):.2f}× vs 300 MW",
        delta_color="inverse",
        help=f"300 MW derate penalty: +{utils.format_eur(float(h3['cost_jump_600_to_300_eur']), 0)} (No BESS).",
    )
with c2:
    st.metric(
        "Curt. Cliff (0 MW Split)",
        f"+{utils.format_mwh(float(h3['curt_jump_600_to_0_mwh']), 0)}",
        delta=f"{float(h3['curt_jump_nonlinearity_ratio']):.2f}× vs 300 MW",
        delta_color="inverse",
        help=f"300 MW derate penalty: +{utils.format_mwh(float(h3['curt_jump_600_to_300_mwh']), 1)} (No BESS).",
    )
with c3:
    st.metric(
        "BESS Buffer (300 MW)",
        f"{float(h3['bess_shock_buffering_300_pct']):.2f}%",
        delta=f"+€{float(h3['bess_saving_at_300_eur'])/1e3:,.1f}k saved",
        delta_color="normal",
        help="> 100% means landing BESS savings exceed the entire 300 MW derate penalty vs S2.",
    )
with c4:
    st.metric(
        "BESS Buffer (0 MW)",
        f"{float(h3['bess_shock_buffering_0_pct']):.2f}%",
        delta=f"+€{float(h3['bess_saving_at_0_eur'])/1e3:,.1f}k saved",
        delta_color="normal",
    )

cont_sorted = cont_df.sort_values(["gb_capacity_mw", "bess_enabled"], ascending=[False, True]).copy()
caps = sorted([float(x) for x in cont_sorted["gb_capacity_mw"].unique().tolist()], reverse=True)
cap_labels = [f"{int(c)} MW" if c > 0 else "0 MW (Split)" for c in caps]

no_bess_costs = [
    float(utils.filter_float_eq(cont_sorted.loc[~cont_sorted["bess_enabled"]], "gb_capacity_mw", c)["cost_delta_vs_600_eur"].iloc[0])
    for c in caps
]
with_bess_costs = [
    float(utils.filter_float_eq(cont_sorted.loc[cont_sorted["bess_enabled"]], "gb_capacity_mw", c)["cost_delta_vs_600_eur"].iloc[0])
    for c in caps
]
no_bess_curts = [
    float(utils.filter_float_eq(cont_sorted.loc[~cont_sorted["bess_enabled"]], "gb_capacity_mw", c)["curtailment_delta_vs_600_mwh"].iloc[0])
    for c in caps
]
with_bess_curts = [
    float(utils.filter_float_eq(cont_sorted.loc[cont_sorted["bess_enabled"]], "gb_capacity_mw", c)["curtailment_delta_vs_600_mwh"].iloc[0])
    for c in caps
]

def _fmt_delta_eur_k(value: float) -> str:
    sign = "+" if value > 0 else ("-" if value < 0 else "")
    return f"{sign}€{abs(value) / 1e3:,.0f}k"


def _fmt_delta_eur(value: float) -> str:
    sign = "+" if value > 0 else ("-" if value < 0 else "")
    return f"{sign}€{abs(value):,.0f}"


s3a_cdeg = float(summary_df.set_index("scenario_id").loc["s3a_dynamic_hvdc_bess_deg20", "bess_c_deg_eur_mwh"])

col_h3a, col_h3b, col_h3c = st.columns([1.2, 1.2, 1.0])
with col_h3a:
    fig_ccost = go.Figure(
        data=[
            go.Bar(
                name="No BESS",
                x=cap_labels,
                y=no_bess_costs,
                marker_color=utils.PALETTE["vermilion"],
                text=[_fmt_delta_eur_k(v) for v in no_bess_costs],
                customdata=[_fmt_delta_eur(v) for v in no_bess_costs],
                textposition="outside",
                cliponaxis=False,
                hovertemplate="GB %{x} (No BESS)<br>Δ Cost vs 600 MW: %{customdata}<extra></extra>",
            ),
            go.Bar(
                name=f"+BESS ({s3a_cdeg:.0f} €/MWh)",
                x=cap_labels,
                y=with_bess_costs,
                marker_color=utils.PALETTE["green"],
                text=[_fmt_delta_eur_k(v) for v in with_bess_costs],
                customdata=[_fmt_delta_eur(v) for v in with_bess_costs],
                textposition="outside",
                cliponaxis=False,
                hovertemplate="GB %{x} (+BESS)<br>Δ Cost vs 600 MW: %{customdata}<extra></extra>",
            ),
        ]
    )
    fig_ccost.add_hline(y=0.0, line_color="#6B7280", line_width=1.0)
    fig_ccost.update_layout(barmode="group", legend={"orientation": "h", "yanchor": "bottom", "y": 1.01, "x": 0.0})
    utils.apply_plotly_defaults(
        fig_ccost,
        height=360,
        title="Δ Cost vs 600 MW No-BESS (EUR)",
        margin={"l": 64, "r": 16, "t": 84, "b": 48},
    )
    fig_ccost.update_yaxes(
        title_text="Δ Cost (EUR)",
        range=[min(with_bess_costs) * 1.35 - 20000, max(no_bess_costs) * 1.22],
        tickformat=",.0f",
    )
    st.plotly_chart(fig_ccost, width="stretch")

with col_h3b:
    fig_ccurt = go.Figure(
        data=[
            go.Bar(
                name="No BESS",
                x=cap_labels,
                y=no_bess_curts,
                marker_color=utils.PALETTE["blue"],
                text=[f"{v:+,.0f}" for v in no_bess_curts],
                textposition="outside",
                cliponaxis=False,
                hovertemplate="GB %{x} (No BESS)<br>Δ Curt vs 600 MW: %{y:+,.1f} MWh<extra></extra>",
            ),
            go.Bar(
                name=f"+BESS ({s3a_cdeg:.0f} €/MWh)",
                x=cap_labels,
                y=with_bess_curts,
                marker_color=utils.PALETTE["sky"],
                text=[f"{v:+,.0f}" for v in with_bess_curts],
                textposition="outside",
                cliponaxis=False,
                hovertemplate="GB %{x} (+BESS)<br>Δ Curt vs 600 MW: %{y:+,.1f} MWh<extra></extra>",
            ),
        ]
    )
    fig_ccurt.add_hline(y=0.0, line_color="#6B7280", line_width=1.0)
    fig_ccurt.update_layout(barmode="group", legend={"orientation": "h", "yanchor": "bottom", "y": 1.01, "x": 0.0})
    utils.apply_plotly_defaults(
        fig_ccurt,
        height=360,
        title="Δ Curtailment vs 600 MW No-BESS (MWh)",
        margin={"l": 64, "r": 16, "t": 84, "b": 48},
    )
    fig_ccurt.update_yaxes(
        title_text="Δ Curtailment (MWh)",
        range=[min(with_bess_curts) * 1.6 - 500, max(no_bess_curts) * 1.22],
        tickformat=",.0f",
    )
    st.plotly_chart(fig_ccurt, width="stretch")

with col_h3c:
    split_cats = ["DK1 Curt.", "DK2 Curt.", "DK1 Therm.", "DK2 Therm."]
    split_vals = [
        float(h3["dk1_curt_jump_0_mw_mwh"]),
        float(h3["dk2_curt_jump_0_mw_mwh"]),
        float(h3["dk1_thermal_jump_0_mw_mwh"]),
        float(h3["dk2_thermal_jump_0_mw_mwh"]),
    ]
    fig_split = go.Figure(
        data=[
            go.Bar(
                x=split_cats,
                y=split_vals,
                marker_color=[utils.PALETTE["vermilion"], utils.PALETTE["orange"], utils.PALETTE["navy"], utils.PALETTE["green"]],
                text=[f"{v:+,.0f}" for v in split_vals],
                textposition="outside",
                cliponaxis=False,
                hovertemplate="%{x} jump (0 vs 600 MW): %{y:+,.1f} MWh<extra></extra>",
            )
        ]
    )
    utils.apply_plotly_defaults(
        fig_split,
        height=360,
        title="0 MW Split Island Shift (MWh)",
        margin={"l": 56, "r": 14, "t": 84, "b": 48},
    )
    fig_split.update_yaxes(title_text="Δ MWh", range=[0, max(split_vals) * 1.25], tickformat=",.0f")
    st.plotly_chart(fig_split, width="stretch")

with st.expander("Full Contingency Stress Matrix (6 rows)"):
    show_cont = cont_sorted[
        [
            "gb_capacity_mw",
            "bess_enabled",
            "total_cost_eur",
            "cost_delta_vs_600_eur",
            "curtailment_delta_vs_600_mwh",
            "bess_cost_saving_eur",
            "bess_shock_buffering_pct",
            "dk1_curtailment_mwh",
            "dk2_curtailment_mwh",
            "dk1_thermal_mwh",
            "dk2_thermal_mwh",
            "load_shedding_mwh",
        ]
    ].copy()
    show_cont["bess_enabled"] = show_cont["bess_enabled"].map(lambda b: "On" if bool(b) else "Off")
    st.dataframe(
        show_cont,
        width="stretch",
        hide_index=True,
        column_config={
            "gb_capacity_mw": st.column_config.NumberColumn("GB Cap (MW)", format="%.0f"),
            "bess_enabled": st.column_config.TextColumn("BESS", width="small"),
            "total_cost_eur": st.column_config.NumberColumn("Cost (€)", format="€%,.0f"),
            "cost_delta_vs_600_eur": st.column_config.NumberColumn("Δ Cost (€)", format="€%+,.0f"),
            "curtailment_delta_vs_600_mwh": st.column_config.NumberColumn("Δ Curt (MWh)", format="%+,.1f"),
            "bess_cost_saving_eur": st.column_config.NumberColumn("BESS Saving", format="€%,.0f"),
            "bess_shock_buffering_pct": st.column_config.NumberColumn("Buffer (%)", format="%.2f%%"),
            "dk1_curtailment_mwh": st.column_config.NumberColumn("DK1 Curt", format="%,.1f"),
            "dk2_curtailment_mwh": st.column_config.NumberColumn("DK2 Curt", format="%,.1f"),
            "dk1_thermal_mwh": st.column_config.NumberColumn("DK1 Therm", format="%,.1f"),
            "dk2_thermal_mwh": st.column_config.NumberColumn("DK2 Therm", format="%,.1f"),
            "load_shedding_mwh": st.column_config.NumberColumn("Load Shed", format="%.1f"),
        },
    )

st.divider()

# --- SECTION 2: H4 DUAL-SLACK AC PHYSICS AUDIT ---
st.markdown("### H4 · Dual-Slack AC Power-Flow Physics Audit & Reactive Loading Gap")

label_map = utils.scenario_label_map(summary_df)
scenario_ids = list(label_map.keys())
default_ac_idx = scenario_ids.index("s2_dynamic_hvdc_valve") if "s2_dynamic_hvdc_valve" in scenario_ids else 0

ac_sel_col, ac_note_col = st.columns([1.4, 2.6])
with ac_sel_col:
    selected_sid = st.selectbox(
        "Inspect AC Audit Scenario",
        options=scenario_ids,
        index=default_ac_idx,
        format_func=lambda sid: label_map[sid],
        key="ac_audit_scenario",
    )
with ac_note_col:
    st.markdown("<div style='height:1.45rem'></div>", unsafe_allow_html=True)
    st.caption(
        "Note: `ac_bus_voltage_summary` is keyed by `scenario` (28 buses × 8 scenarios); "
        "HV PQ buses stay cleanly inside [0.95, 1.05] p.u., while IEEE-14 native Slack/PV setpoints "
        "(1.06, 1.07, 1.09 p.u.) drive all > 1.05 p.u. readings."
    )

a1, a2, a3, a4 = st.columns(4)
with a1:
    st.metric(
        "AC PF Convergence",
        f"{float(h4['mode_b_converged_rate']) * 100.0:.1f}%",
        delta=f"{int(h4['mode_b_converged_count']):,} B · {int(h4['mode_a_converged_count'])} A",
        delta_color="normal",
    )
with a2:
    st.metric(
        "HV PQ Voltage Range",
        f"{float(h4['hv_pq_v_min_pu']):.3f}–{float(h4['hv_pq_v_max_pu']):.3f}",
        delta=f"{int(h4['total_overvoltage_bus_hours_hv_pq'])} hrs > 1.05 p.u.",
        delta_color="off",
    )
with a3:
    st.metric(
        "Max AC–DC Gap",
        f"{float(h4['max_ac_minus_dc_gap_pct']):.2f} pp",
        delta=(
            f"L {float(h4['max_ac_minus_dc_line_gap_pct']):.1f}% · "
            f"T {float(h4['max_ac_minus_dc_trafo_gap_pct']):.1f}%"
        ),
        delta_color="inverse",
    )
with a4:
    st.metric(
        "Mode A Overloads",
        f"{int(h4['mode_a_residual_overload_points'])} pts",
        delta=f"Max {float(h4['mode_a_max_ac_line_loading_pct']):.2f}% AC",
        delta_color="inverse",
        help=f"Mode B intact N-0 residual AC overloads: {int(h4['mode_b_residual_overload_branch_hours'])} branch-hours.",
    )

# Note exact column name "scenario" in ac_bus_voltage_summary.parquet!
v_sub = volt_df.loc[volt_df["scenario"] == selected_sid].copy()
v_sub["v_class"] = v_sub.apply(
    lambda r: f"{'HV' if float(r['v_nom_kv']) >= 100.0 else 'LV'} {r['bus_type']}", axis=1
)
class_order = {"HV Slack": 0, "HV PV": 1, "HV PQ": 2, "LV PV": 3, "LV PQ": 4}
v_sub["_ord"] = v_sub["v_class"].map(lambda c: class_order.get(str(c), 9))
v_sub = v_sub.sort_values(["_ord", "island", "bus"]).reset_index(drop=True)

class_colors = {
    "HV Slack": utils.PALETTE["vermilion"],
    "HV PV": utils.PALETTE["blue"],
    "HV PQ": utils.PALETTE["green"],
    "LV PV": utils.PALETTE["purple"],
    "LV PQ": utils.PALETTE["orange"],
}

fig_volt = go.Figure()
for vcls in ["HV Slack", "HV PV", "HV PQ", "LV PV", "LV PQ"]:
    grp = v_sub.loc[v_sub["v_class"] == vcls]
    if grp.empty:
        continue
    err_plus = grp["v_max_pu"] - grp["v_mean_pu"]
    err_minus = grp["v_mean_pu"] - grp["v_min_pu"]
    fig_volt.add_trace(
        go.Scatter(
            x=grp["bus"],
            y=grp["v_mean_pu"],
            mode="markers",
            name=vcls,
            marker={"color": class_colors[vcls], "size": 9, "line": {"color": utils.PALETTE["ink"], "width": 0.8}},
            error_y={
                "type": "data",
                "symmetric": False,
                "array": err_plus,
                "arrayminus": err_minus,
                "color": class_colors[vcls],
                "thickness": 2.0,
                "width": 4,
            },
            customdata=list(
                zip(
                    [utils.safe_text(b) for b in grp["bus"]],
                    grp["v_min_pu"],
                    grp["v_max_pu"],
                    grp["v_nom_kv"],
                    grp["overvoltage_hours_gt_105"],
                )
            ),
            hovertemplate=(
                "<b>%{customdata[0]}</b> (" + utils.safe_text(vcls) + ")<br>"
                "Mean: %{y:.4f} p.u.<br>"
                "Range: %{customdata[1]:.4f}–%{customdata[2]:.4f} p.u. (%{customdata[3]:.3g} kV)<br>"
                "Hours > 1.05 p.u.: %{customdata[4]}<extra></extra>"
            ),
        )
    )

fig_volt.add_hline(
    y=1.05,
    line_dash="dash",
    line_color=utils.PALETTE["crimson"],
    line_width=1.4,
    annotation_text="1.05 p.u. Upper Limit",
    annotation_position="bottom left",
    annotation_font={"size": 10.5, "color": utils.PALETTE["crimson"]},
)
fig_volt.add_hline(
    y=0.95,
    line_dash="dash",
    line_color=utils.PALETTE["blue"],
    line_width=1.2,
    annotation_text="0.95 p.u. Lower Limit",
    annotation_position="bottom left",
    annotation_font={"size": 10.5, "color": utils.PALETTE["blue"]},
)
fig_volt.update_layout(legend={"orientation": "h", "yanchor": "bottom", "y": 1.02, "x": 0.0})
utils.apply_plotly_defaults(
    fig_volt,
    height=385,
    title=f"28-Bus Voltage Distribution (Min / Mean / Max p.u.) · {utils.safe_text(label_map[selected_sid])}",
    margin={"l": 58, "r": 24, "t": 84, "b": 68},
)
fig_volt.update_xaxes(categoryorder="array", categoryarray=v_sub["bus"].tolist(), tickangle=-38, tickfont={"size": 10})
fig_volt.update_yaxes(title_text="Voltage Magnitude (p.u.)", range=[0.94, 1.105])
st.plotly_chart(fig_volt, width="stretch")

# DC vs AC Loading Divergence Time-Series & Scatter
a_sub = audit_df.loc[audit_df["scenario_id"] == selected_sid].sort_values("timestamp_dk").copy()
col_ac1, col_ac2 = st.columns([1.35, 1.0])
with col_ac1:
    fig_ac_ts = go.Figure()
    fig_ac_ts.add_trace(
        go.Scatter(
            x=a_sub["timestamp_dk"],
            y=a_sub["max_ac_trafo_loading_pct"],
            mode="lines",
            name="Max AC Trafo (%)",
            line={"color": utils.PALETTE["vermilion"], "width": 2.0},
            hovertemplate="%{x|%Y-%m-%d %H:%M}<br>AC Trafo: %{y:.2f}%<extra></extra>",
        )
    )
    fig_ac_ts.add_trace(
        go.Scatter(
            x=a_sub["timestamp_dk"],
            y=a_sub["max_dc_trafo_loading_pct"],
            mode="lines",
            name="Max DC Trafo (%)",
            line={"color": utils.PALETTE["orange"], "width": 1.5, "dash": "dot"},
            hovertemplate="%{x|%Y-%m-%d %H:%M}<br>DC Trafo: %{y:.2f}%<extra></extra>",
        )
    )
    fig_ac_ts.add_trace(
        go.Scatter(
            x=a_sub["timestamp_dk"],
            y=a_sub["max_ac_line_loading_pct"],
            mode="lines",
            name="Max AC Line (%)",
            line={"color": utils.PALETTE["navy"], "width": 2.0},
            hovertemplate="%{x|%Y-%m-%d %H:%M}<br>AC Line: %{y:.2f}%<extra></extra>",
        )
    )
    fig_ac_ts.add_trace(
        go.Scatter(
            x=a_sub["timestamp_dk"],
            y=a_sub["max_dc_line_loading_pct"],
            mode="lines",
            name="Max DC Line (%)",
            line={"color": utils.PALETTE["sky"], "width": 1.5, "dash": "dot"},
            hovertemplate="%{x|%Y-%m-%d %H:%M}<br>DC Line: %{y:.2f}%<extra></extra>",
        )
    )
    fig_ac_ts.add_hline(y=100.0, line_dash="dash", line_color=utils.PALETTE["crimson"], line_width=1.2)
    fig_ac_ts.update_layout(legend={"orientation": "h", "yanchor": "bottom", "y": 1.02, "x": 0.0, "font": {"size": 10.5}})
    utils.apply_plotly_defaults(
        fig_ac_ts,
        height=355,
        title="168h Peak AC vs DC Branch Loading (%)",
        margin={"l": 56, "r": 16, "t": 84, "b": 46},
    )
    max_branch_pct = float(
        max(
            a_sub["max_ac_line_loading_pct"].max(),
            a_sub["max_ac_trafo_loading_pct"].max(),
            a_sub["max_dc_line_loading_pct"].max(),
            a_sub["max_dc_trafo_loading_pct"].max(),
        )
    )
    ac_axis_top = max(105.0, max_branch_pct * 1.08)
    fig_ac_ts.update_yaxes(title_text="Loading (%)", range=[0, ac_axis_top])
    st.plotly_chart(fig_ac_ts, width="stretch")

with col_ac2:
    fig_scat = go.Figure()
    fig_scat.add_trace(
        go.Scatter(
            x=a_sub["max_dc_line_loading_pct"],
            y=a_sub["max_ac_line_loading_pct"],
            mode="markers",
            name="Lines",
            marker={"color": utils.PALETTE["navy"], "size": 6, "opacity": 0.72},
            hovertemplate="DC: %{x:.2f}%<br>AC: %{y:.2f}%<extra></extra>",
        )
    )
    fig_scat.add_trace(
        go.Scatter(
            x=a_sub["max_dc_trafo_loading_pct"],
            y=a_sub["max_ac_trafo_loading_pct"],
            mode="markers",
            name="Transformers",
            marker={"color": utils.PALETTE["vermilion"], "size": 6, "symbol": "diamond", "opacity": 0.72},
            hovertemplate="DC: %{x:.2f}%<br>AC: %{y:.2f}%<extra></extra>",
        )
    )
    diag_min = float(min(a_sub["max_dc_line_loading_pct"].min(), a_sub["max_dc_trafo_loading_pct"].min())) * 0.94
    diag_max = max(102.0, max_branch_pct * 1.08)
    fig_scat.add_trace(
        go.Scatter(
            x=[diag_min, diag_max],
            y=[diag_min, diag_max],
            mode="lines",
            name="AC = DC",
            line={"color": utils.PALETTE["slate"], "width": 1.3, "dash": "dash"},
            hoverinfo="skip",
        )
    )
    fig_scat.update_layout(legend={"orientation": "h", "yanchor": "bottom", "y": 1.02, "x": 0.0})
    utils.apply_plotly_defaults(
        fig_scat,
        height=355,
        title="DC vs AC Apparent-Power Loading",
        margin={"l": 56, "r": 18, "t": 84, "b": 46},
    )
    fig_scat.update_xaxes(title_text="DC Loading (%)", range=[diag_min, diag_max])
    fig_scat.update_yaxes(title_text="AC Loading (%)", range=[diag_min, diag_max])
    st.plotly_chart(fig_scat, width="stretch")

# Disaggregated >1.05 p.u. attribution + Mode A Residual Overloads
col_b1, col_b2 = st.columns([1.2, 1.0])
with col_b1:
    ov_cats = ["HV Slack (b0)", "HV PV (b1/b2)", "HV PQ (b3/b4)", "LV PV (b5/b7)", "LV PQ (other)"]
    ov_vals = [
        int(h4["total_overvoltage_bus_hours_hv_slack"]),
        int(h4["total_overvoltage_bus_hours_hv_pv"]),
        int(h4["total_overvoltage_bus_hours_hv_pq"]),
        int(h4["total_overvoltage_bus_hours_lv_pv"]),
        int(h4["total_overvoltage_bus_hours_lv_pq"]),
    ]
    fig_ov = go.Figure(
        data=[
            go.Bar(
                y=ov_cats,
                x=ov_vals,
                orientation="h",
                marker_color=[
                    utils.PALETTE["vermilion"],
                    utils.PALETTE["blue"],
                    utils.PALETTE["green"],
                    utils.PALETTE["purple"],
                    utils.PALETTE["orange"],
                ],
                text=[f"{v:,}" for v in ov_vals],
                textposition="outside",
                cliponaxis=False,
                hovertemplate="%{y}: %{x:,} bus-hours > 1.05 p.u.<extra></extra>",
            )
        ]
    )
    utils.apply_plotly_defaults(
        fig_ov,
        height=270,
        title=f"Bus-Hours > 1.05 p.u. Attribution (All Scenarios: {int(h4['total_overvoltage_bus_hours_all']):,} total)",
        margin={"l": 106, "r": 50, "t": 44, "b": 40},
    )
    fig_ov.update_xaxes(title_text="Bus-Hours > 1.05 p.u.", range=[0, max(ov_vals) * 1.18], tickformat=",.0f")
    fig_ov.update_yaxes(autorange="reversed")
    st.plotly_chart(fig_ov, width="stretch")

with col_b2:
    st.markdown("#### Mode A Post-Contingency Residual AC Overloads")
    ov_rows = [
        [
            str(d["outage_case"]),
            f"{float(d['hvdc_setpoint_mw']):+.0f} MW",
            f"{float(d['max_ac_loading_pct']):.2f}%",
            f"{float(d['max_dc_loading_pct']):.1f}%",
            f"{int(d['residual_ac_overloads'])}",
        ]
        for d in mode_a["residual_ac_overload_details"]
    ]
    utils.render_html_table(
        ["Outage Case", "Setpoint", "Max AC", "Max DC", "Count"],
        ov_rows,
        numeric_cols={1, 2, 3, 4},
    )
    st.caption(
        f"Undervoltages (< 0.95 p.u.) across all Mode B scenarios: "
        f"**{int(h4['total_undervoltage_bus_hours_all'])}** bus-hours. "
        f"Mean |AC − DC| loading gap: **{float(h4['mean_abs_ac_minus_dc_gap_pct']):.2f} pp**."
    )

utils.render_footer()
