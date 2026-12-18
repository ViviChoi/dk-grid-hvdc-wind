"""Page 1: Denmark Dual-Island HVDC & Wind Cockpit (Executive Overview)."""

from __future__ import annotations

import sys
from pathlib import Path

import plotly.graph_objects as go
import streamlit as st

_APP_DIR = str(Path(__file__).resolve().parent)
if _APP_DIR not in sys.path:
    sys.path.insert(0, _APP_DIR)

import utils  # noqa: E402

st.set_page_config(
    page_title="DK Dual-Island HVDC Cockpit",
    page_icon="⚡",
    layout="wide",
    initial_sidebar_state="expanded",
)

kpis = utils.apply_page_chrome(
    title="Denmark Dual-Island HVDC & Wind Cockpit",
    subtitle=(
        "Co-optimizing the Storebælt Great Belt HVDC valve, landing BESS, and active wind "
        "curtailment across asynchronous DK1 (Continental) and DK2 (Nordic) grids."
    ),
)

summary_df = utils.ordered_scenarios(utils.load_table("scenario_summary"))
hyp_df = utils.load_table("hypotheses_verdicts")

meta = kpis["metadata"]
h1 = kpis["h1_metrics"]
h3 = kpis["h3_contingency"]
h4 = kpis["h4_ac_audit"]
gb_denom = float(meta["gb_utilization_denominator_mw"])

by_id = summary_df.set_index("scenario_id")
s1 = by_id.loc["s1_rigid_hvdc_baseline"]
s2 = by_id.loc["s2_dynamic_hvdc_valve"]
s3a = by_id.loc["s3a_dynamic_hvdc_bess_deg20"]
wind_avail_total = float(s2["total_wind_avail_mwh"])
bess_e_nom = float(s3a["bess_total_e_nom_mwh"])

curt_diff = float(h1["s2_curtailment_mwh"]) - float(h1["s1_curtailment_mwh"])
curt_pct_delta = -float(h1["curtailment_reduction_pct"])
cost_diff = float(h1["s2_cost_eur"]) - float(h1["s1_cost_eur"])
cost_pct_delta = -float(h1["cost_saving_pct"])
gb_util_diff = float(h1["s2_gb_utilization_pct"]) - float(h1["s1_gb_utilization_pct"])

st.markdown("### Key Storm-Week Performance Indicators")
c1, c2, c3, c4, c5 = st.columns(5)
with c1:
    st.metric(
        label="Curtailment (S2)",
        value=utils.format_mwh(float(h1["s2_curtailment_mwh"]), 0),
        delta=f"{curt_pct_delta:+.2f}% vs S1",
        delta_color="inverse",
        help=(
            f"Δ {curt_diff:,.0f} MWh vs S1. "
            f"Denominator: {wind_avail_total:,.0f} MWh total storm-week available wind (DK1 + DK2)."
        ),
    )
with c2:
    st.metric(
        label="System Cost (S2)",
        value=utils.format_eur(float(h1["s2_cost_eur"]), 0),
        delta=f"{cost_pct_delta:+.2f}% vs S1",
        delta_color="inverse",
        help=(
            f"Δ €{cost_diff:,.0f} vs S1. Includes thermal dispatch, balancing reserve, "
            "HVDC wheeling, BESS wear, and VoLL load shedding."
        ),
    )
with c3:
    st.metric(
        label=f"GB Util. ({gb_denom:.0f} MW)",
        value=f"{float(h1['s2_gb_utilization_pct']):.2f}%",
        delta=f"{gb_util_diff:+.2f} pp vs S1",
        delta_color="off",
        help=(
            f"S1 utilization: {float(h1['s1_gb_utilization_pct']):.2f}%. "
            f"Mean |gb_net_flow_mw| divided by {gb_denom:.0f} MW nominal commercial Great Belt rating."
        ),
    )
with c4:
    st.metric(
        label="BESS Buffer (0 MW)",
        value=f"{float(h3['bess_shock_buffering_0_pct']):.2f}%",
        delta=f"+€{float(h3['bess_saving_at_0_eur'])/1e3:,.1f}k saved",
        delta_color="normal",
        help=(
            f"Landing BESS ({bess_e_nom:.0f} MWh total) saves €{float(h3['bess_saving_at_0_eur']):,.0f} "
            "at 0 MW full split relative to the no-BESS cost jump vs 600 MW S2 baseline."
        ),
    )
with c5:
    st.metric(
        label="AC Convergence",
        value=f"{float(h4['mode_b_converged_rate']) * 100.0:.1f}%",
        delta=f"{int(h4['mode_b_converged_count']):,} B · {int(h4['mode_a_converged_count'])} A",
        delta_color="normal",
        help=(
            f"Mode B: {int(h4['mode_b_converged_count']):,}/{int(h4['mode_b_island_snapshots']):,} "
            f"island-snapshots; Mode A: {int(h4['mode_a_converged_count'])}/{int(h4['mode_a_total_points'])} cases."
        ),
    )

max_shed = float(summary_df["load_shedding_mwh"].max())
max_bal = float((summary_df["dk1_balancing_mwh"] + summary_df["dk2_balancing_mwh"]).max())
st.caption(
    f"Denominators: Curtailment % = curtailed / {wind_avail_total:,.1f} MWh available wind; "
    f"GB Util % = mean |flow| / {gb_denom:.0f} MW nominal; "
    f"BESS EFC = discharged / {bess_e_nom:.0f} MWh total energy. "
    f"Max emergency load shedding = {max_shed:.1f} MWh & Slack balancing = {max_bal:.1f} MWh across all "
    f"{len(summary_df)} scenarios."
)

# H1-H4 Falsifiable Hypotheses Scorecard (equal-height CSS grid)
st.markdown("### Falsifiable Hypotheses Scorecard (H1–H4)")
card_parts: list[str] = ['<div class="dk-card-grid dk-card-grid-4">']
for _, row in hyp_df.iterrows():
    border_hex, bg_hex, fg_hex = utils.verdict_colors(str(row["verdict"]))
    hid = utils.safe_text(row["hypothesis_id"])
    verdict = utils.safe_text(str(row["verdict"]).upper())
    title = utils.safe_text(row["title"])
    metric_txt = utils.safe_text(row["primary_metric"])
    summary_txt = utils.safe_text(row["summary"])
    caveat_txt = utils.safe_text(row["caveat"])
    card_parts.append(
        f'<div class="dk-card" style="border-top: 4px solid {border_hex};">'
        f'<div>'
        f'<div class="dk-card-head">'
        f'<span style="font-weight:800;font-size:0.95rem;color:{utils.safe_color("#0F4C81")};">{hid}</span>'
        f'<span class="dk-badge" style="background:{bg_hex};color:{fg_hex};">{verdict}</span>'
        f'</div>'
        f'<div class="dk-card-title">{title}</div>'
        f'<div class="dk-card-metric">{metric_txt}</div>'
        f'<div class="dk-card-body">{summary_txt}</div>'
        f'</div>'
        f'<div class="dk-card-caveat"><strong>Caveat:</strong> {caveat_txt}</div>'
        f'</div>'
    )
card_parts.append("</div>")
st.markdown("".join(card_parts), unsafe_allow_html=True)

# Side-by-side Scenario Comparisons
st.markdown("### Multi-Scenario Storm-Week Comparison")
core_only = st.toggle(
    "Show core & ablation only (hide S4 Great Belt contingency scenarios)",
    value=False,
    key="home_core_only",
)
plot_df = summary_df.loc[summary_df["group"].isin(["core", "ablation"])].copy() if core_only else summary_df.copy()
x_labels = [
    utils.SHORT_SCENARIO_LABELS.get(str(sid), utils.safe_text(sid))
    for sid in plot_df["scenario_id"]
]
full_labels = [utils.safe_text(lbl) for lbl in plot_df["label"]]

group_colors = {
    "core": utils.PALETTE["navy"],
    "ablation": utils.PALETTE["green"],
    "contingency": utils.PALETTE["orange"],
}
bar_colors = [group_colors.get(str(g), utils.PALETTE["slate"]) for g in plot_df["group"]]

col_left, col_right = st.columns(2)
with col_left:
    fig_cost = go.Figure(
        data=[
            go.Bar(
                x=x_labels,
                y=plot_df["total_cost_eur"] / 1e6,
                marker_color=bar_colors,
                customdata=list(zip(full_labels, plot_df["total_cost_eur"], plot_df["bess_wear_cost_eur"])),
                hovertemplate=(
                    "<b>%{customdata[0]}</b><br>"
                    "Total Cost: €%{customdata[1]:,.0f}<br>"
                    "BESS Wear: €%{customdata[2]:,.0f}<extra></extra>"
                ),
                text=[f"€{v / 1e6:.2f}M" for v in plot_df["total_cost_eur"]],
                textposition="outside",
                textfont={"size": 10},
                cliponaxis=False,
            )
        ]
    )
    y_min_cost = float((plot_df["total_cost_eur"] / 1e6).min()) * 0.88
    y_max_cost = float((plot_df["total_cost_eur"] / 1e6).max()) * 1.08
    utils.apply_plotly_defaults(
        fig_cost,
        height=390,
        title="Total System Cost by Scenario (Million EUR)",
        margin={"l": 56, "r": 20, "t": 78, "b": 60},
    )
    fig_cost.update_yaxes(title_text="Total Cost (Million EUR)", range=[y_min_cost, y_max_cost], tickformat=".2f")
    fig_cost.update_xaxes(tickfont={"size": 10})
    st.plotly_chart(fig_cost, width="stretch")

with col_right:
    fig_curt = go.Figure(
        data=[
            go.Bar(
                name="DK1 Curtailment",
                x=x_labels,
                y=plot_df["dk1_curtailment_mwh"],
                marker_color=utils.PALETTE["blue"],
                customdata=list(zip(full_labels, plot_df["dk1_curtailment_pct"])),
                hovertemplate=(
                    "<b>%{customdata[0]}</b><br>"
                    "DK1 Curtailment: %{y:,.1f} MWh (%{customdata[1]:.2f}% of DK1 wind)<extra></extra>"
                ),
            ),
            go.Bar(
                name="DK2 Curtailment",
                x=x_labels,
                y=plot_df["dk2_curtailment_mwh"],
                marker_color=utils.PALETTE["vermilion"],
                customdata=list(zip(full_labels, plot_df["dk2_curtailment_pct"])),
                hovertemplate=(
                    "<b>%{customdata[0]}</b><br>"
                    "DK2 Curtailment: %{y:,.1f} MWh (%{customdata[1]:.2f}% of DK2 wind)<extra></extra>"
                ),
            ),
        ]
    )
    max_curt = float(plot_df["total_curtailment_mwh"].max()) * 1.15
    fig_curt.update_layout(barmode="stack", legend={"orientation": "h", "yanchor": "bottom", "y": 1.01, "x": 0.0})
    utils.apply_plotly_defaults(
        fig_curt,
        height=390,
        title="Wind Curtailment by Island (MWh)",
        margin={"l": 60, "r": 20, "t": 78, "b": 60},
    )
    fig_curt.update_yaxes(title_text="Wind Curtailment (MWh)", range=[0, max_curt], tickformat=",.0f")
    fig_curt.update_xaxes(tickfont={"size": 10})
    st.plotly_chart(fig_curt, width="stretch")

h1_caveat = utils.safe_text(str(hyp_df.loc[hyp_df["hypothesis_id"] == "H1", "caveat"].iloc[0]))
st.markdown(
    f'<div class="dk-callout"><strong>Color Key:</strong> '
    f'<span style="color:{utils.safe_color("#0F4C81")};font-weight:700;">■ Core (S1–S3a)</span> · '
    f'<span style="color:{utils.safe_color("#009E73")};font-weight:700;">■ Wear Ablation (S3b)</span> · '
    f'<span style="color:{utils.safe_color("#E69F00")};font-weight:700;">■ Great Belt Contingency (S4)</span>'
    f'<br><strong>Interpretation Note:</strong> {h1_caveat}</div>',
    unsafe_allow_html=True,
)

# Full-Width Scenario Summary Table (zero horizontal clipping at 1440px)
st.markdown(f"### Complete {len(summary_df)}-Scenario Summary Table")
sum_headers = [
    "Scenario",
    "GB Cap",
    "BESS",
    "Total Cost",
    "Wear (€)",
    "Curt (MWh)",
    "Curt %",
    "GB Util",
    "BESS Dis",
    "Max AC",
    "AC–DC Gap",
]
sum_rows = [
    [
        str(r["label"]),
        f"{float(r['gb_capacity_mw']):.0f} MW",
        "On" if bool(r["has_bess"]) else "Off",
        f"€{float(r['total_cost_eur']):,.0f}",
        f"€{float(r['bess_wear_cost_eur']):,.0f}",
        f"{float(r['total_curtailment_mwh']):,.1f}",
        f"{float(r['total_curtailment_pct']):.2f}%",
        f"{float(r['gb_utilization_pct']):.2f}%",
        f"{float(r['total_bess_discharge_mwh']):,.1f}",
        f"{float(r['max_ac_line_loading_pct']):.2f}%",
        f"{float(r['max_ac_minus_dc_gap_pct']):.2f}%",
    ]
    for _, r in summary_df.iterrows()
]
utils.render_html_table(sum_headers, sum_rows, numeric_cols={1, 3, 4, 5, 6, 7, 8, 9, 10})
st.caption("Exact thermal & wheeling components reconcile to HiGHS objective (< €0.01) in `scenario_summary.parquet`.")

utils.render_footer()
