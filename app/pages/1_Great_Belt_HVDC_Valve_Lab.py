"""Page 2: Interactive Great Belt HVDC Valve & Outage Lab (Mode A)."""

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
    page_title="Great Belt HVDC Valve Lab · DK Grid",
    page_icon="🔀",
    layout="wide",
    initial_sidebar_state="expanded",
)

kpis = utils.apply_page_chrome(
    title="Interactive Great Belt HVDC Valve & Outage Lab (Mode A)",
    subtitle=(
        "Peak wind-stress snapshot exploring single-hour HVDC valve setpoints, "
        "Great Belt derates/trips, and Top-6 HV AC N-1 line outages under Dual-Slack AC PF."
    ),
)

sweep_df = utils.load_table("mode_a_hvdc_valve_sweep")
nodes_df = utils.load_table("mode_a_topology_nodes")
edges_df = utils.load_table("mode_a_topology_edges")
meta = kpis["metadata"]
mode_a = kpis["mode_a_summary"]

# Derive dynamic preset anchors strictly from data (zero hardcoded KPI values).
OUTAGE_OPTIONS = list(dict.fromkeys(sweep_df["outage_case"].astype(str).tolist()))
base_rows = sweep_df.loc[sweep_df["outage_case"] == "Base N-0"].copy()
opt_base_row = base_rows.sort_values("system_cost_eur_h").iloc[0]
opt_base_sp = float(opt_base_row["hvdc_setpoint_mw"])
opt_base_cost = float(opt_base_row["system_cost_eur_h"])
opt_base_curt = float(opt_base_row["total_curtailment_mw"])
opt_base_dk1 = float(opt_base_row["dk1_max_ac_loading_pct"])
opt_base_dk2 = float(opt_base_row["dk2_max_ac_loading_pct"])

base_setpoints = sorted(base_rows["hvdc_setpoint_mw"].astype(float).unique().tolist())
hist_gb_flow = float(meta["peak_stress_hist_gb_flow_mw"])
hist_nearest_sp = utils.nearest_float(base_setpoints, hist_gb_flow)

worst_row = sweep_df.sort_values(["max_ac_loading_pct", "system_cost_eur_h"], ascending=[False, False]).iloc[0]
worst_outage = str(worst_row["outage_case"])
worst_sp = float(worst_row["hvdc_setpoint_mw"])
worst_short_name = worst_outage.replace("Outage: ", "").replace("_1_3", "").replace("_1_2", "").replace("_2_3", "")

gb50_rows = sweep_df.loc[sweep_df["outage_case"] == "Great Belt 50%"].copy()
gb50_opt_sp = float(gb50_rows.sort_values("system_cost_eur_h").iloc[0]["hvdc_setpoint_mw"])

if "mode_a_outage" not in st.session_state or st.session_state["mode_a_outage"] not in OUTAGE_OPTIONS:
    st.session_state["mode_a_outage"] = "Base N-0"
if "mode_a_setpoint" not in st.session_state:
    st.session_state["mode_a_setpoint"] = opt_base_sp


def _apply_preset(outage: str, setpoint: float) -> None:
    st.session_state["mode_a_outage"] = outage
    st.session_state["mode_a_setpoint"] = float(setpoint)


# One-click concise presets (zero button ellipsis at 1440px).
st.markdown("#### Quick Outage & Setpoint Presets")
p1, p2, p3, p4, p5 = st.columns(5)
with p1:
    st.button(
        f"Optimal ({opt_base_sp:+.0f} MW)",
        key="preset_opt",
        width="stretch",
        on_click=_apply_preset,
        args=("Base N-0", opt_base_sp),
    )
with p2:
    st.button(
        f"Hist. ({hist_nearest_sp:+.0f} MW)",
        key="preset_hist",
        width="stretch",
        on_click=_apply_preset,
        args=("Base N-0", hist_nearest_sp),
    )
with p3:
    st.button(
        "GB 50% Derate",
        key="preset_gb50",
        width="stretch",
        on_click=_apply_preset,
        args=("Great Belt 50%", gb50_opt_sp),
    )
with p4:
    st.button(
        "GB 100% Trip",
        key="preset_gb0",
        width="stretch",
        on_click=_apply_preset,
        args=("Great Belt 0%", 0.0),
    )
with p5:
    st.button(
        f"Worst AC ({worst_short_name})",
        key="preset_worst",
        width="stretch",
        on_click=_apply_preset,
        args=(worst_outage, worst_sp),
    )

# Controls row with strict session_state sanitization BEFORE slider instantiation.
ctrl_left, ctrl_right = st.columns([1.2, 2.0])
with ctrl_left:
    selected_outage = st.selectbox(
        "Topology / Outage Case",
        options=OUTAGE_OPTIONS,
        key="mode_a_outage",
        help="Switch between intact N-0, Top-6 HV AC N-1 outages, or Great Belt HVDC derate/trip.",
    )

case_sweep = sweep_df.loc[sweep_df["outage_case"] == selected_outage].sort_values("hvdc_setpoint_mw").copy()
available_setpoints = [float(x) for x in case_sweep["hvdc_setpoint_mw"].tolist()]

# Sanitize setpoint BEFORE widget creation when switching outage narrows feasible range.
current_sp = float(st.session_state.get("mode_a_setpoint", available_setpoints[0]))
if not any(abs(current_sp - opt) < 1e-9 for opt in available_setpoints):
    st.session_state["mode_a_setpoint"] = utils.nearest_float(available_setpoints, current_sp)
else:
    st.session_state["mode_a_setpoint"] = utils.nearest_float(available_setpoints, current_sp)

with ctrl_right:
    if len(available_setpoints) == 1:
        selected_sp = available_setpoints[0]
        st.markdown("<div style='height:0.55rem'></div>", unsafe_allow_html=True)
        st.info(
            f"**{selected_outage}:** Great Belt transfer is fixed at **{selected_sp:+.0f} MW** "
            "(link out of service; asynchronous islands operate independently)."
        )
    else:
        selected_sp = float(
            st.select_slider(
                "Great Belt HVDC Setpoint (+ = DK1 → DK2 eastward, − = DK2 → DK1 westward)",
                options=available_setpoints,
                key="mode_a_setpoint",
                format_func=lambda v: f"{v:+.0f} MW",
            )
        )

# Filter exact row, nodes, and edges with float64 tolerance.
active_row = utils.filter_float_eq(case_sweep, "hvdc_setpoint_mw", selected_sp).iloc[0]
active_nodes = utils.filter_float_eq(
    nodes_df.loc[nodes_df["outage_case"] == selected_outage],
    "hvdc_setpoint_mw",
    selected_sp,
)
active_edges = utils.filter_float_eq(
    edges_df.loc[edges_df["outage_case"] == selected_outage],
    "hvdc_setpoint_mw",
    selected_sp,
)

# Live KPI strip (delta_color="inverse" where lower = better).
active_cost = float(active_row["system_cost_eur_h"])
active_curt = float(active_row["total_curtailment_mw"])
active_dk1 = float(active_row["dk1_max_ac_loading_pct"])
active_dk2 = float(active_row["dk2_max_ac_loading_pct"])
active_max_ac = float(active_row["max_ac_loading_pct"])
active_ovl = int(active_row["residual_ac_overloads"])
active_vmin = float(active_row["v_min_pu"])
active_vmax = float(active_row["v_max_pu"])

k1, k2, k3, k4, k5 = st.columns(5)
with k1:
    st.metric(
        label="Hourly Cost",
        value=f"€{active_cost:,.2f}/h",
        delta=f"{active_cost - opt_base_cost:+,.0f} €/h vs opt",
        delta_color="inverse",
    )
with k2:
    st.metric(
        label="Wind Curtailment",
        value=utils.format_mw(active_curt, 1),
        delta=f"{active_curt - opt_base_curt:+,.1f} MW vs opt",
        delta_color="inverse",
    )
with k3:
    st.metric(
        label="DK1 Max AC",
        value=f"{active_dk1:.2f}%",
        delta=f"{active_dk1 - opt_base_dk1:+.2f} pp vs opt",
        delta_color="inverse",
    )
with k4:
    st.metric(
        label="DK2 Max AC",
        value=f"{active_dk2:.2f}%",
        delta=f"{active_dk2 - opt_base_dk2:+.2f} pp vs opt",
        delta_color="inverse",
    )
with k5:
    st.metric(
        label="AC Overloads",
        value=f"{active_ovl}",
        delta=f"Peak {active_max_ac:.2f}% AC",
        delta_color="inverse",
        help=(
            f"Branches > 100% thermal rating under AC PF. "
            f"Bus voltage range: {active_vmin:.3f}–{active_vmax:.3f} p.u."
        ),
    )


def _branch_style(loading_pct: float, in_service: bool, edge_type: str) -> tuple[str, float, str]:
    if edge_type == "hvdc":
        if not in_service:
            return (utils.PALETTE["crimson"], 4.5, "dash")
        return (utils.PALETTE["navy"], 5.5, "solid")
    if not in_service:
        return ("#9CA3AF", 2.4, "dash")
    if loading_pct > 100.0:
        return (utils.PALETTE["crimson"], 5.5, "solid")
    if loading_pct >= 85.0:
        return (utils.PALETTE["vermilion"], 4.2, "solid")
    if loading_pct >= 65.0:
        return (utils.PALETTE["orange"], 3.2, "solid")
    return (utils.PALETTE["green"], 2.2, "solid")


# Interactive Dual-Island Plotly Schematic
st.markdown(
    f"### Dual-Island AC+HVDC Schematic · `{selected_outage}` at `{selected_sp:+.0f} MW`"
)
fig_topo = go.Figure()

# Subtle synchronous zone backgrounds & Storebælt boundary
fig_topo.add_shape(
    type="rect",
    x0=-0.15,
    y0=-0.22,
    x1=4.95,
    y1=4.35,
    fillcolor="rgba(239, 246, 255, 0.72)",
    line={"color": "#93C5FD", "width": 1.5},
    layer="below",
)
fig_topo.add_shape(
    type="rect",
    x0=6.05,
    y0=-0.22,
    x1=11.15,
    y1=4.35,
    fillcolor="rgba(236, 253, 245, 0.72)",
    line={"color": "#6EE7B7", "width": 1.5},
    layer="below",
)
fig_topo.add_shape(
    type="line",
    x0=5.5,
    y0=-0.25,
    x1=5.5,
    y1=4.35,
    line={"color": "#6B7280", "width": 1.5, "dash": "dash"},
    layer="below",
)

fig_topo.add_annotation(
    x=2.4,
    y=-0.05,
    text="<b>DK1 · Continental Europe (RGCE · 50 Hz)</b>",
    showarrow=False,
    font={"size": 12.5, "color": utils.PALETTE["navy"]},
)
fig_topo.add_annotation(
    x=8.6,
    y=-0.05,
    text="<b>DK2 · Nordic Synchronous Area (50 Hz)</b>",
    showarrow=False,
    font={"size": 12.5, "color": "#065F46"},
)
fig_topo.add_annotation(
    x=5.5,
    y=4.18,
    text="Storebælt Strait<br>Async Boundary",
    showarrow=False,
    font={"size": 10, "color": "#4B5563"},
    bgcolor="#FFFFFF",
    bordercolor="#D1D5DB",
    borderwidth=1,
    borderpad=3,
)

# Collect midpoint hover markers so hovering any edge surfaces full AC/DC telemetry.
mid_x: list[float] = []
mid_y: list[float] = []
mid_hover: list[str] = []

for _, erow in active_edges.iterrows():
    x0, y0 = float(erow["x0"]), float(erow["y0"])
    x1, y1 = float(erow["x1"]), float(erow["y1"])
    etype = str(erow["edge_type"])
    in_svc = bool(erow["in_service"])
    ac_pct = float(erow["loading_ac_pct"])
    dc_pct = float(erow["loading_dc_pct"])
    p0 = float(erow["p0_mw"])
    q0 = float(erow["q0_mvar"])
    s_nom = float(erow["s_nom_mva"])
    eid = utils.safe_text(erow["edge_id"])
    b0 = utils.safe_text(erow["bus0"])
    b1 = utils.safe_text(erow["bus1"])

    color, width, dash = _branch_style(ac_pct, in_svc, etype)
    fig_topo.add_trace(
        go.Scatter(
            x=[x0, x1],
            y=[y0, y1],
            mode="lines",
            line={"color": color, "width": width, "dash": dash},
            hoverinfo="skip",
            showlegend=False,
        )
    )

    mx, my = (x0 + x1) / 2.0, (y0 + y1) / 2.0
    status_lbl = "IN SERVICE" if in_svc else "OUT OF SERVICE"
    mid_x.append(mx)
    mid_y.append(my)
    mid_hover.append(
        f"<b>{eid}</b> ({utils.safe_text(etype.upper())})<br>"
        f"{b0} → {b1} · <b>{status_lbl}</b><br>"
        f"P0: {p0:+,.1f} MW · Q0: {q0:+,.1f} MVAr<br>"
        f"AC Loading: <b>{ac_pct:.2f}%</b> · DC: {dc_pct:.2f}%<br>"
        f"Rating: {s_nom:,.0f} MVA"
    )

    # Highlight overloaded, out-of-service, or HVDC links with crisp canvas annotations.
    if etype == "hvdc":
        if not in_svc:
            fig_topo.add_annotation(
                x=mx,
                y=my - 0.34,
                text="<b>TRIPPED · 0 MW</b>",
                showarrow=False,
                font={"size": 10.5, "color": utils.PALETTE["crimson"]},
                bgcolor="#FEF2F2",
                bordercolor=utils.PALETTE["crimson"],
                borderwidth=1,
                borderpad=3,
            )
        else:
            direction_txt = "DK1 → DK2" if p0 > 1e-3 else ("DK2 → DK1" if p0 < -1e-3 else "IDLE")
            fig_topo.add_annotation(
                x=mx,
                y=my - 0.36,
                text=f"<b>{abs(p0):.0f} MW · {direction_txt}</b>",
                showarrow=False,
                font={"size": 10.5, "color": utils.PALETTE["navy"]},
                bgcolor="#FFFFFF",
                bordercolor=utils.PALETTE["navy"],
                borderwidth=1,
                borderpad=3,
            )
            fig_topo.add_annotation(
                x=mx,
                y=my + 0.30,
                text=f"HVDC {ac_pct:.0f}%",
                showarrow=False,
                font={"size": 9.5, "color": "#374151"},
                bgcolor="#F6F8FA",
                borderpad=2,
            )
            if abs(p0) > 1e-3:
                ax_pt, x_pt = (4.85, 6.15) if p0 > 0 else (6.15, 4.85)
                fig_topo.add_annotation(
                    x=x_pt,
                    y=my,
                    ax=ax_pt,
                    ay=my,
                    xref="x",
                    yref="y",
                    axref="x",
                    ayref="y",
                    showarrow=True,
                    arrowhead=3,
                    arrowsize=1.1,
                    arrowwidth=2.5,
                    arrowcolor=utils.PALETTE["navy"],
                )
    elif not in_svc:
        fig_topo.add_annotation(
            x=mx,
            y=my,
            text="<b>OUT</b>",
            showarrow=False,
            font={"size": 9, "color": "#4B5563"},
            bgcolor="#F3F4F6",
            bordercolor="#9CA3AF",
            borderwidth=1,
            borderpad=2,
        )
    elif ac_pct > 100.0:
        fig_topo.add_annotation(
            x=mx,
            y=my,
            text=f"<b>{ac_pct:.1f}%</b>",
            showarrow=False,
            font={"size": 9.5, "color": "#FFFFFF"},
            bgcolor=utils.PALETTE["crimson"],
            bordercolor="#7F1D1D",
            borderwidth=1,
            borderpad=2,
        )

fig_topo.add_trace(
    go.Scatter(
        x=mid_x,
        y=mid_y,
        mode="markers",
        marker={"size": 11, "color": "rgba(0,0,0,0)"},
        hovertext=mid_hover,
        hovertemplate="%{hovertext}<extra></extra>",
        showlegend=False,
    )
)

# Plot bus nodes colored by voltage magnitude (p.u.) with role-distinct shapes.
node_symbols: list[str] = []
node_sizes: list[int] = []
node_labels: list[str] = []
node_hover: list[str] = []
node_text_pos: list[str] = []

for _, nrow in active_nodes.iterrows():
    bus_id = str(nrow["bus"])
    short_bus = bus_id.split("_", 1)[-1]
    is_gb = bool(nrow["is_gb_landing"])
    is_gen = bool(nrow["is_pv_or_slack"])
    role = "GB Landing (PQ)" if is_gb else ("PV / Slack" if is_gen else "PQ Load")
    node_symbols.append("diamond" if is_gb else ("square" if is_gen else "circle"))
    node_sizes.append(19 if is_gb else (14 if is_gen else 12))
    node_labels.append(short_bus)
    node_text_pos.append("top center" if float(nrow["y"]) < 2.3 else "bottom center")
    node_hover.append(
        f"<b>{utils.safe_text(bus_id)}</b> · {utils.safe_text(role)}<br>"
        f"Voltage: <b>{float(nrow['v_mag_pu']):.4f} p.u.</b> ({float(nrow['v_nom_kv']):.3g} kV)<br>"
        f"Angle: {float(nrow['v_ang_deg']):+.2f}°"
    )

fig_topo.add_trace(
    go.Scatter(
        x=active_nodes["x"],
        y=active_nodes["y"],
        mode="markers+text",
        text=node_labels,
        textposition=node_text_pos,
        textfont={"size": 9.5, "color": utils.PALETTE["ink"]},
        marker={
            "symbol": node_symbols,
            "size": node_sizes,
            "color": active_nodes["v_mag_pu"],
            "cmin": 0.99,
            "cmax": 1.095,
            "colorscale": [
                [0.0, utils.PALETTE["blue"]],
                [0.4, utils.PALETTE["green"]],
                [0.72, utils.PALETTE["orange"]],
                [1.0, utils.PALETTE["vermilion"]],
            ],
            "colorbar": {
                "title": {"text": "Bus V (p.u.)", "font": {"size": 11}},
                "thickness": 14,
                "len": 0.72,
                "tickformat": ".2f",
            },
            "line": {"color": utils.PALETTE["ink"], "width": 1.2},
        },
        hovertext=node_hover,
        hovertemplate="%{hovertext}<extra></extra>",
        showlegend=False,
    )
)

utils.apply_plotly_defaults(
    fig_topo,
    height=460,
    margin={"l": 10, "r": 12, "t": 12, "b": 10},
)
fig_topo.update_xaxes(range=[-0.3, 11.3], visible=False, fixedrange=True)
fig_topo.update_yaxes(range=[4.52, -0.32], visible=False, fixedrange=True)
st.plotly_chart(fig_topo, width="stretch")

# Clean compact legend strip underneath schematic
st.markdown(
    (
        '<div class="dk-legend-strip">'
        '<strong>Branch Loading (AC):</strong> '
        f'<span><span class="dk-swatch" style="background:{utils.safe_color("#009E73")};"></span>&lt; 65%</span>'
        f'<span><span class="dk-swatch" style="background:{utils.safe_color("#E69F00")};"></span>65–85%</span>'
        f'<span><span class="dk-swatch" style="background:{utils.safe_color("#D55E00")};"></span>85–100%</span>'
        f'<span><span class="dk-swatch" style="background:{utils.safe_color("#B91C1C")};"></span>&gt; 100% Overload</span>'
        '<span><span class="dk-swatch" style="border-top:2px dashed #9CA3AF;background:transparent;"></span>Out of Service</span>'
        f'<span><span class="dk-swatch" style="background:{utils.safe_color("#0F4C81")};height:5px;"></span>Great Belt HVDC</span>'
        '&nbsp;|&nbsp;<strong>Nodes:</strong> ◆ GB Landing · ■ PV / Slack · ● PQ Load'
        '</div>'
    ),
    unsafe_allow_html=True,
)

# Synchronized Sweep Curves
st.markdown(f"### Valve Sweep Response Curves · `{selected_outage}`")
is_single = len(case_sweep) == 1
mode_str = "markers" if is_single else "lines+markers"

col_sw1, col_sw2 = st.columns(2)
with col_sw1:
    fig_econ = make_subplots(specs=[[{"secondary_y": True}]])
    fig_econ.add_trace(
        go.Scatter(
            x=case_sweep["hvdc_setpoint_mw"],
            y=case_sweep["system_cost_eur_h"],
            mode=mode_str,
            name="System Cost (€/h)",
            line={"color": utils.PALETTE["navy"], "width": 2.4},
            marker={"size": 8 if is_single else 6},
            hovertemplate="Setpoint: %{x:+.0f} MW<br>Cost: €%{y:,.2f}/h<extra></extra>",
        ),
        secondary_y=False,
    )
    fig_econ.add_trace(
        go.Scatter(
            x=case_sweep["hvdc_setpoint_mw"],
            y=case_sweep["total_curtailment_mw"],
            mode=mode_str,
            name="Wind Curtailment (MW)",
            line={"color": utils.PALETTE["orange"], "width": 2.2, "dash": "dash"},
            marker={"size": 8 if is_single else 6, "symbol": "diamond"},
            hovertemplate="Setpoint: %{x:+.0f} MW<br>Curtailment: %{y:,.1f} MW<extra></extra>",
        ),
        secondary_y=True,
    )
    fig_econ.add_vline(x=selected_sp, line_width=1.8, line_dash="dot", line_color=utils.PALETTE["vermilion"])
    fig_econ.update_layout(legend={"orientation": "h", "yanchor": "bottom", "y": 1.02, "x": 0.0})
    utils.apply_plotly_defaults(
        fig_econ,
        height=360,
        title="Hourly System Cost & Wind Curtailment vs HVDC Setpoint",
        margin={"l": 62, "r": 62, "t": 80, "b": 48},
    )
    fig_econ.update_xaxes(title_text="Great Belt Setpoint (MW, + = DK1 → DK2)", dtick=200)
    fig_econ.update_yaxes(title_text="System Cost (€/h)", secondary_y=False, tickformat=",.0f")
    fig_econ.update_yaxes(title_text="Curtailment (MW)", secondary_y=True, tickformat=",.0f")
    st.plotly_chart(fig_econ, width="stretch")

with col_sw2:
    fig_load = go.Figure()
    fig_load.add_trace(
        go.Scatter(
            x=case_sweep["hvdc_setpoint_mw"],
            y=case_sweep["dk1_max_ac_loading_pct"],
            mode=mode_str,
            name="DK1 Max AC (%)",
            line={"color": utils.PALETTE["blue"], "width": 2.3},
            marker={"size": 8 if is_single else 6},
            hovertemplate="Setpoint: %{x:+.0f} MW<br>DK1 Max AC: %{y:.2f}%<extra></extra>",
        )
    )
    fig_load.add_trace(
        go.Scatter(
            x=case_sweep["hvdc_setpoint_mw"],
            y=case_sweep["dk2_max_ac_loading_pct"],
            mode=mode_str,
            name="DK2 Max AC (%)",
            line={"color": utils.PALETTE["green"], "width": 2.3},
            marker={"size": 8 if is_single else 6, "symbol": "square"},
            hovertemplate="Setpoint: %{x:+.0f} MW<br>DK2 Max AC: %{y:.2f}%<extra></extra>",
        )
    )
    fig_load.add_trace(
        go.Scatter(
            x=case_sweep["hvdc_setpoint_mw"],
            y=case_sweep["max_dc_loading_pct"],
            mode=mode_str,
            name="Max DC Op. (%)",
            line={"color": utils.PALETTE["slate"], "width": 1.6, "dash": "dot"},
            marker={"size": 5},
            hovertemplate="Setpoint: %{x:+.0f} MW<br>Max DC: %{y:.2f}%<extra></extra>",
        )
    )
    fig_load.add_hline(
        y=100.0,
        line_dash="dash",
        line_color=utils.PALETTE["crimson"],
        line_width=1.5,
        annotation_text="100% Thermal Limit",
        annotation_position="top right",
        annotation_font={"size": 10.5, "color": utils.PALETTE["crimson"]},
    )
    fig_load.add_vline(x=selected_sp, line_width=1.8, line_dash="dot", line_color=utils.PALETTE["vermilion"])
    fig_load.update_layout(legend={"orientation": "h", "yanchor": "bottom", "y": 1.02, "x": 0.0})
    utils.apply_plotly_defaults(
        fig_load,
        height=360,
        title="Max Branch Loading (AC vs DC) vs HVDC Setpoint",
        margin={"l": 56, "r": 24, "t": 80, "b": 48},
    )
    fig_load.update_xaxes(title_text="Great Belt Setpoint (MW, + = DK1 → DK2)", dtick=200)
    y_top = max(108.0, float(case_sweep["max_ac_loading_pct"].max()) * 1.06)
    fig_load.update_yaxes(title_text="Branch Loading (%)", range=[0, y_top])
    st.plotly_chart(fig_load, width="stretch")

# Transparent LP Basis Degeneracy Footnote
degen_note = utils.safe_text(meta["mode_a_degeneracy_note"])
st.markdown(
    f'<div class="dk-callout"><strong>LP Basis Degeneracy Disclosure:</strong> {degen_note}</div>',
    unsafe_allow_html=True,
)

with st.expander(f"Inspect Sweep Data Table — {selected_outage} ({len(case_sweep)} points)"):
    disp_cols = [
        "hvdc_setpoint_mw",
        "system_cost_eur_h",
        "total_curtailment_mw",
        "dk1_curtailment_mw",
        "dk2_curtailment_mw",
        "dk1_max_ac_loading_pct",
        "dk2_max_ac_loading_pct",
        "max_dc_loading_pct",
        "residual_ac_overloads",
        "v_min_pu",
        "v_max_pu",
    ]
    st.dataframe(
        case_sweep[disp_cols],
        width="stretch",
        hide_index=True,
        column_config={
            "hvdc_setpoint_mw": st.column_config.NumberColumn("Setpoint (MW)", format="%+.0f"),
            "system_cost_eur_h": st.column_config.NumberColumn("Cost (€/h)", format="€%,.2f"),
            "total_curtailment_mw": st.column_config.NumberColumn("Total Curt (MW)", format="%,.1f"),
            "dk1_curtailment_mw": st.column_config.NumberColumn("DK1 Curt (MW)", format="%,.1f"),
            "dk2_curtailment_mw": st.column_config.NumberColumn("DK2 Curt (MW)", format="%,.1f"),
            "dk1_max_ac_loading_pct": st.column_config.NumberColumn("DK1 Max AC", format="%.2f%%"),
            "dk2_max_ac_loading_pct": st.column_config.NumberColumn("DK2 Max AC", format="%.2f%%"),
            "max_dc_loading_pct": st.column_config.NumberColumn("Max DC", format="%.2f%%"),
            "residual_ac_overloads": st.column_config.NumberColumn("Overloads", format="%d"),
            "v_min_pu": st.column_config.NumberColumn("V min (p.u.)", format="%.3f"),
            "v_max_pu": st.column_config.NumberColumn("V max (p.u.)", format="%.3f"),
        },
    )

utils.render_footer()
