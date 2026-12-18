"""Native PyPSA + HiGHS dual-island N-1 SCLOPF, Dual-Slack AC audit & Mode A HVDC lab."""

from __future__ import annotations

import logging
import math
import time
from typing import Any

import numpy as np
import pandas as pd
import pypsa

from dk_grid.config import load_config
from dk_grid.network.build_dk_dual_island import (
    assert_dual_island_topology,
    build_dk_dual_island_network,
    load_storm_week,
)

logger = logging.getLogger(__name__)

SCENARIO_SPECS: tuple[dict[str, Any], ...] = (
    {
        "scenario_id": "s1_rigid_hvdc_baseline",
        "label": "S1: Rigid HVDC (2025 Actual)",
        "group": "core",
        "gb_mode": "rigid_historical",
        "gb_capacity_mw": 600.0,
        "add_bess": False,
        "bess_c_deg_eur_mwh": 0.0,
    },
    {
        "scenario_id": "s2_dynamic_hvdc_valve",
        "label": "S2: Dynamic HVDC Valve",
        "group": "core",
        "gb_mode": "dynamic",
        "gb_capacity_mw": 600.0,
        "add_bess": False,
        "bess_c_deg_eur_mwh": 0.0,
    },
    {
        "scenario_id": "s3a_dynamic_hvdc_bess_deg20",
        "label": "S3a: HVDC + BESS (20 EUR/MWh)",
        "group": "core",
        "gb_mode": "dynamic",
        "gb_capacity_mw": 600.0,
        "add_bess": True,
        "bess_c_deg_eur_mwh": 20.0,
    },
    {
        "scenario_id": "s3b_dynamic_hvdc_bess_deg0",
        "label": "S3b: HVDC + BESS (0 EUR/MWh)",
        "group": "ablation",
        "gb_mode": "dynamic",
        "gb_capacity_mw": 600.0,
        "add_bess": True,
        "bess_c_deg_eur_mwh": 0.0,
    },
    {
        "scenario_id": "s4_gb300_no_bess",
        "label": "S4: GB 300 MW (No BESS)",
        "group": "contingency",
        "gb_mode": "dynamic",
        "gb_capacity_mw": 300.0,
        "add_bess": False,
        "bess_c_deg_eur_mwh": 0.0,
    },
    {
        "scenario_id": "s4_gb300_bess_deg20",
        "label": "S4: GB 300 MW (+BESS 20)",
        "group": "contingency",
        "gb_mode": "dynamic",
        "gb_capacity_mw": 300.0,
        "add_bess": True,
        "bess_c_deg_eur_mwh": 20.0,
    },
    {
        "scenario_id": "s4_gb0_no_bess",
        "label": "S4: GB 0 MW Split (No BESS)",
        "group": "contingency",
        "gb_mode": "dynamic",
        "gb_capacity_mw": 0.0,
        "add_bess": False,
        "bess_c_deg_eur_mwh": 0.0,
    },
    {
        "scenario_id": "s4_gb0_bess_deg20",
        "label": "S4: GB 0 MW Split (+BESS 20)",
        "group": "contingency",
        "gb_mode": "dynamic",
        "gb_capacity_mw": 0.0,
        "add_bess": True,
        "bess_c_deg_eur_mwh": 20.0,
    },
)


def _compute_branch_loading_pct(
    p0: pd.DataFrame,
    q0: pd.DataFrame,
    p1: pd.DataFrame,
    q1: pd.DataFrame,
    s_nom: pd.Series,
) -> pd.DataFrame:
    if p0.empty or s_nom.empty:
        return pd.DataFrame(index=p0.index, columns=p0.columns, dtype=float)
    s0 = np.hypot(p0.to_numpy(dtype=float), q0.to_numpy(dtype=float))
    s1 = np.hypot(p1.to_numpy(dtype=float), q1.to_numpy(dtype=float))
    s_max = np.maximum(s0, s1)
    denom = s_nom.reindex(p0.columns).to_numpy(dtype=float)
    return pd.DataFrame((s_max / denom) * 100.0, index=p0.index, columns=p0.columns)


def run_dual_slack_ac_audit(
    net: pypsa.Network,
    cfg: dict[str, Any] | None = None,
    meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Feed solved active dispatch (gen/link/BESS) into Dual-Slack ``n.pf(use_seed=True)``."""
    config = cfg or load_config()
    v_cfg = config["voltage_audit"]
    v_norm_lo = float(v_cfg["normal_v_min_pu"])
    v_norm_hi = float(v_cfg["normal_v_max_pu"])

    if getattr(net, "_dk_ac_audit_applied", False):
        raise RuntimeError(
            "run_dual_slack_ac_audit() already ran on this network; "
            "pass a freshly solved network so LP dispatch is not overwritten."
        )
    if net.generators_t.p.empty or len(net.generators_t.p.columns) == 0:
        raise ValueError("No solved generator dispatch present in net.generators_t.p before AC PF audit")
    if net.links_t.p0.empty or len(net.links_t.p0.columns) == 0:
        raise ValueError("No solved link flows present in net.links_t.p0 before AC PF audit")

    # Capture LP dispatch and linear DC flows before n.pf() overwrites them in place.
    lp_gen_p = net.generators_t.p.copy()
    dc_line_p0 = net.lines_t.p0.copy()
    dc_trafo_p0 = net.transformers_t.p0.copy()
    dc_line_load_pct = (
        dc_line_p0.abs().div(net.lines["s_nom"].reindex(dc_line_p0.columns), axis=1) * 100.0
        if not dc_line_p0.empty
        else pd.DataFrame(index=net.snapshots, dtype=float)
    )
    dc_trafo_load_pct = (
        dc_trafo_p0.abs().div(net.transformers["s_nom"].reindex(dc_trafo_p0.columns), axis=1) * 100.0
        if not dc_trafo_p0.empty
        else pd.DataFrame(index=net.snapshots, dtype=float)
    )

    # Fix optimal active injections; Slacks remain free to absorb each island's AC resistive losses.
    net.generators_t.p_set = lp_gen_p.copy()
    net.links_t.p_set = net.links_t.p0.copy()
    if len(net.storage_units) > 0:
        # Verified PyPSA 1.2.4 convention: positive p_set injects power (discharge - store).
        net.storage_units_t.p_set = (
            net.storage_units_t.p_dispatch - net.storage_units_t.p_store
        ).copy()

    setattr(net, "_dk_ac_audit_applied", True)
    t0 = time.perf_counter()
    pf_res = net.pf(use_seed=True)
    pf_time_s = time.perf_counter() - t0

    conv_df = pf_res["converged"]
    conv_arr = conv_df.to_numpy(dtype=bool)
    conv_rate = float(conv_arr.mean())
    if not bool(conv_arr.all()):
        failed_locs = np.argwhere(~conv_arr)[:5].tolist()
        raise RuntimeError(f"Dual-Slack AC PF failed to converge ({conv_rate:.2%}): sample indices={failed_locs}")

    v_pu = net.buses_t.v_mag_pu
    if not bool(np.isfinite(v_pu.to_numpy(dtype=float)).all()):
        raise RuntimeError("Non-finite bus voltages produced by Dual-Slack AC PF")

    v_ang_deg = np.degrees(net.buses_t.v_ang)
    pv_or_slack_buses = set(net.generators.loc[net.generators["control"].isin(["Slack", "PV"]), "bus"])
    pq_buses = [b for b in net.buses.index if b not in pv_or_slack_buses]
    hv_buses = [b for b in net.buses.index if float(net.buses.loc[b, "v_nom"]) >= 100.0]

    ac_line_load_pct = _compute_branch_loading_pct(
        net.lines_t.p0, net.lines_t.q0, net.lines_t.p1, net.lines_t.q1, net.lines["s_nom"]
    )
    ac_trafo_load_pct = _compute_branch_loading_pct(
        net.transformers_t.p0,
        net.transformers_t.q0,
        net.transformers_t.p1,
        net.transformers_t.q1,
        net.transformers["s_nom"],
    )

    line_gap_pct = ac_line_load_pct - dc_line_load_pct.reindex(columns=ac_line_load_pct.columns)
    trafo_gap_pct = ac_trafo_load_pct - dc_trafo_load_pct.reindex(columns=ac_trafo_load_pct.columns)
    branch_gap_pct = pd.concat([line_gap_pct, trafo_gap_pct], axis=1)
    max_dc_line_pct = float(dc_line_load_pct.max().max()) if not dc_line_load_pct.empty else 0.0
    max_ac_line_pct = float(ac_line_load_pct.max().max()) if not ac_line_load_pct.empty else 0.0
    max_ac_trafo_pct = float(ac_trafo_load_pct.max().max()) if not ac_trafo_load_pct.empty else 0.0
    max_dc_trafo_pct = float(dc_trafo_load_pct.max().max()) if not dc_trafo_load_pct.empty else 0.0
    max_line_gap_pct = float(line_gap_pct.max().max()) if not line_gap_pct.empty else 0.0
    max_trafo_gap_pct = float(trafo_gap_pct.max().max()) if not trafo_gap_pct.empty else 0.0
    max_gap_pct = float(branch_gap_pct.max().max()) if not branch_gap_pct.empty else 0.0
    mean_abs_gap_pct = float(branch_gap_pct.abs().mean().mean()) if not branch_gap_pct.empty else 0.0

    worst_line_name = str(ac_line_load_pct.max(axis=0).idxmax()) if not ac_line_load_pct.empty else ""
    dk1_lines = [c for c in ac_line_load_pct.columns if c.startswith("DK1_")]
    dk2_lines = [c for c in ac_line_load_pct.columns if c.startswith("DK2_")]
    dk1_max_ac_pct = float(ac_line_load_pct[dk1_lines].max().max()) if dk1_lines else 0.0
    dk2_max_ac_pct = float(ac_line_load_pct[dk2_lines].max().max()) if dk2_lines else 0.0

    dk1_slack = meta["dk1"]["slack_gen"] if meta else "DK1_G_SLACK"
    dk2_slack = meta["dk2"]["slack_gen"] if meta else "DK2_G_SLACK"
    dk1_slack_loss = net.generators_t.p[dk1_slack] - lp_gen_p[dk1_slack]
    dk2_slack_loss = net.generators_t.p[dk2_slack] - lp_gen_p[dk2_slack]

    hourly_audit_df = pd.DataFrame(
        {
            "timestamp_dk": net.snapshots,
            "ac_pf_converged": conv_arr.all(axis=1),
            "v_min_pu": v_pu.min(axis=1).to_numpy(dtype=float),
            "v_max_pu": v_pu.max(axis=1).to_numpy(dtype=float),
            "v_max_pq_pu": v_pu[pq_buses].max(axis=1).to_numpy(dtype=float),
            "v_max_hv_pu": v_pu[hv_buses].max(axis=1).to_numpy(dtype=float),
            "overvoltage_buses_all": (v_pu > v_norm_hi).sum(axis=1).to_numpy(dtype=int),
            "overvoltage_buses_pq": (v_pu[pq_buses] > v_norm_hi).sum(axis=1).to_numpy(dtype=int),
            "overvoltage_buses_hv": (v_pu[hv_buses] > v_norm_hi).sum(axis=1).to_numpy(dtype=int),
            "undervoltage_buses_all": (v_pu < v_norm_lo).sum(axis=1).to_numpy(dtype=int),
            "max_dc_line_loading_pct": dc_line_load_pct.max(axis=1).to_numpy(dtype=float),
            "max_ac_line_loading_pct": ac_line_load_pct.max(axis=1).to_numpy(dtype=float),
            "dk1_max_ac_line_loading_pct": (
                ac_line_load_pct[dk1_lines].max(axis=1).to_numpy(dtype=float) if dk1_lines else 0.0
            ),
            "dk2_max_ac_line_loading_pct": (
                ac_line_load_pct[dk2_lines].max(axis=1).to_numpy(dtype=float) if dk2_lines else 0.0
            ),
            "max_dc_trafo_loading_pct": (
                dc_trafo_load_pct.max(axis=1).to_numpy(dtype=float) if not dc_trafo_load_pct.empty else 0.0
            ),
            "max_ac_trafo_loading_pct": (
                ac_trafo_load_pct.max(axis=1).to_numpy(dtype=float) if not ac_trafo_load_pct.empty else 0.0
            ),
            "max_ac_minus_dc_line_gap_pct": line_gap_pct.max(axis=1).to_numpy(dtype=float),
            "max_ac_minus_dc_trafo_gap_pct": (
                trafo_gap_pct.max(axis=1).to_numpy(dtype=float) if not trafo_gap_pct.empty else 0.0
            ),
            "max_ac_minus_dc_gap_pct": branch_gap_pct.max(axis=1).to_numpy(dtype=float),
            "residual_ac_overload_lines": (ac_line_load_pct > 100.0).sum(axis=1).to_numpy(dtype=int),
            "residual_ac_overload_trafos": (ac_trafo_load_pct > 100.0).sum(axis=1).to_numpy(dtype=int),
            "dk1_ac_loss_mw": dk1_slack_loss.to_numpy(dtype=float),
            "dk2_ac_loss_mw": dk2_slack_loss.to_numpy(dtype=float),
        }
    )

    bus_summary_rows: list[dict[str, Any]] = []
    for b in net.buses.index:
        s_v = v_pu[b]
        bus_summary_rows.append(
            {
                "bus": str(b),
                "island": "DK1" if str(b).startswith("DK1_") else "DK2",
                "v_nom_kv": float(net.buses.loc[b, "v_nom"]),
                "is_pv_or_slack": bool(b in pv_or_slack_buses),
                "v_min_pu": float(s_v.min()),
                "v_mean_pu": float(s_v.mean()),
                "v_max_pu": float(s_v.max()),
                "overvoltage_hours": int((s_v > v_norm_hi).sum()),
                "undervoltage_hours": int((s_v < v_norm_lo).sum()),
            }
        )
    bus_voltage_summary_df = pd.DataFrame(bus_summary_rows)

    return {
        "converged_rate": conv_rate,
        "island_snapshot_count": int(conv_arr.size),
        "converged_count": int(conv_arr.sum()),
        "pf_solve_time_s": float(pf_time_s),
        "v_min_pu": float(v_pu.min().min()),
        "v_max_pu": float(v_pu.max().max()),
        "overvoltage_bus_hours_all": int((v_pu > v_norm_hi).sum().sum()),
        "overvoltage_bus_hours_pq": int((v_pu[pq_buses] > v_norm_hi).sum().sum()),
        "overvoltage_bus_hours_hv": int((v_pu[hv_buses] > v_norm_hi).sum().sum()),
        "undervoltage_bus_hours_all": int((v_pu < v_norm_lo).sum().sum()),
        "max_dc_line_loading_pct": max_dc_line_pct,
        "max_ac_line_loading_pct": max_ac_line_pct,
        "dk1_max_ac_line_loading_pct": dk1_max_ac_pct,
        "dk2_max_ac_line_loading_pct": dk2_max_ac_pct,
        "max_dc_trafo_loading_pct": max_dc_trafo_pct,
        "max_ac_trafo_loading_pct": max_ac_trafo_pct,
        "max_ac_minus_dc_line_gap_pct": max_line_gap_pct,
        "max_ac_minus_dc_trafo_gap_pct": max_trafo_gap_pct,
        "max_ac_minus_dc_gap_pct": max_gap_pct,
        "mean_abs_ac_minus_dc_gap_pct": mean_abs_gap_pct,
        "residual_ac_overload_line_hours": int((ac_line_load_pct > 100.0).sum().sum()),
        "residual_ac_overload_trafo_hours": int((ac_trafo_load_pct > 100.0).sum().sum()),
        "worst_ac_line": worst_line_name,
        "dk1_ac_loss_mwh": float(dk1_slack_loss.sum()),
        "dk2_ac_loss_mwh": float(dk2_slack_loss.sum()),
        "lp_gen_p": lp_gen_p,
        "hourly_audit_df": hourly_audit_df,
        "bus_voltage_summary_df": bus_voltage_summary_df,
        "ac_line_load_pct": ac_line_load_pct,
        "dc_line_load_pct": dc_line_load_pct,
        "ac_trafo_load_pct": ac_trafo_load_pct,
        "dc_trafo_load_pct": dc_trafo_load_pct,
        "v_pu": v_pu,
        "v_ang_deg": v_ang_deg,
    }


def _check_bess_physics(net: pypsa.Network, meta: dict[str, Any]) -> dict[str, float]:
    if len(net.storage_units) == 0:
        return {
            "dk1_bess_charge_mwh": 0.0,
            "dk1_bess_discharge_mwh": 0.0,
            "dk2_bess_charge_mwh": 0.0,
            "dk2_bess_discharge_mwh": 0.0,
            "total_bess_charge_mwh": 0.0,
            "total_bess_discharge_mwh": 0.0,
            "bess_total_e_nom_mwh": 0.0,
            "bess_efc": 0.0,
            "bess_max_simultaneous_mw": 0.0,
            "bess_cyclic_soc_err_mwh": 0.0,
        }
    p_store = net.storage_units_t.p_store
    p_dis = net.storage_units_t.p_dispatch
    soc = net.storage_units_t.state_of_charge
    max_sim = float(np.max(np.minimum(p_store.to_numpy(dtype=float), p_dis.to_numpy(dtype=float))))
    if max_sim >= 1e-4:
        raise RuntimeError(f"Simultaneous BESS store/dispatch detected: {max_sim:.6f} MW")

    max_soc_err = 0.0
    for su in net.storage_units.index:
        if bool(net.storage_units.loc[su, "cyclic_state_of_charge"]):
            eta_s = float(net.storage_units.loc[su, "efficiency_store"])
            eta_d = float(net.storage_units.loc[su, "efficiency_dispatch"])
            # End-of-hour t=0 SOC equals wrapped end-of-hour t=T-1 SOC + net energy change at t=0.
            expected_0 = float(soc[su].iloc[-1]) + float(p_store[su].iloc[0]) * eta_s - float(p_dis[su].iloc[0]) / eta_d
            err = abs(float(soc[su].iloc[0]) - expected_0)
            max_soc_err = max(max_soc_err, err)
    if max_soc_err >= 1e-4:
        raise RuntimeError(f"BESS cyclic SOC conservation violated: max_err={max_soc_err:.6e} MWh")

    dk1_ch = float(p_store["DK1_BESS"].sum())
    dk1_di = float(p_dis["DK1_BESS"].sum())
    dk2_ch = float(p_store["DK2_BESS"].sum())
    dk2_di = float(p_dis["DK2_BESS"].sum())
    total_e_nom = float((net.storage_units["p_nom"] * net.storage_units["max_hours"]).sum())
    tot_di = dk1_di + dk2_di
    return {
        "dk1_bess_charge_mwh": dk1_ch,
        "dk1_bess_discharge_mwh": dk1_di,
        "dk2_bess_charge_mwh": dk2_ch,
        "dk2_bess_discharge_mwh": dk2_di,
        "total_bess_charge_mwh": dk1_ch + dk2_ch,
        "total_bess_discharge_mwh": tot_di,
        "bess_total_e_nom_mwh": total_e_nom,
        "bess_efc": tot_di / total_e_nom if total_e_nom > 0.0 else 0.0,
        "bess_max_simultaneous_mw": max_sim,
        "bess_cyclic_soc_err_mwh": max_soc_err,
    }


def _extract_mode_b_results(
    scenario_id: str,
    net: pypsa.Network,
    meta: dict[str, Any],
    df: pd.DataFrame,
    ac_audit: dict[str, Any],
    status: str,
    condition: str,
    opt_time_s: float,
) -> dict[str, Any]:
    fwd = meta["forward_link"]
    rev = meta["reverse_link"]
    p12 = net.links_t.p0[fwd].to_numpy(dtype=float)
    p21 = net.links_t.p0[rev].to_numpy(dtype=float)
    p12_recv = net.links_t.p1[fwd].to_numpy(dtype=float)
    p21_recv = net.links_t.p1[rev].to_numpy(dtype=float)
    gb_net = p12 - p21
    gb_loss = (p12 + p12_recv) + (p21 + p21_recv)

    max_sim_gb = float(np.max(np.minimum(p12, p21)))
    if max_sim_gb >= 1e-4:
        raise RuntimeError(f"[{scenario_id}] Simultaneous Great Belt loop flow: {max_sim_gb:.6f} MW")
    eff = float(meta["gb_efficiency"])
    max_eff_err = 0.0
    for p_send, p_recv in [(p12, p12_recv), (p21, p21_recv)]:
        active = p_send > 1.0
        if np.any(active):
            ratio_err = np.abs(p_recv[active] / p_send[active] + eff)
            max_eff_err = max(max_eff_err, float(np.max(ratio_err)))
    if max_eff_err >= 1e-4:
        raise RuntimeError(f"[{scenario_id}] HVDC efficiency mismatch: {max_eff_err:.6e}")
    gb_cap = float(meta["gb_capacity_mw"])
    gb_max_abs = float(np.max(np.abs(gb_net)))
    if gb_max_abs > gb_cap + 1e-4:
        raise RuntimeError(f"[{scenario_id}] Net HVDC {gb_max_abs:.4f} MW exceeds {gb_cap:.2f} MW")

    # Use explicitly captured LP generator dispatch returned by run_dual_slack_ac_audit().
    gen_p = ac_audit["lp_gen_p"]
    min_gen_p = float(gen_p.min().min())
    if min_gen_p < -1e-6:
        raise RuntimeError(f"[{scenario_id}] Negative generator dispatch detected: {min_gen_p:.6f} MW")
    gen_mc = net.get_switchable_as_dense("Generator", "marginal_cost")

    dk1_wind_gens = meta["dk1_wind_gens"]
    dk2_wind_gens = meta["dk2_wind_gens"]
    wind_avail_df = net.generators_t.p_max_pu[meta["wind_gens"]].mul(
        net.generators.loc[meta["wind_gens"], "p_nom"], axis=1
    )
    dk1_w_avail = wind_avail_df[dk1_wind_gens].sum(axis=1)
    dk2_w_avail = wind_avail_df[dk2_wind_gens].sum(axis=1)
    dk1_w_disp = gen_p[dk1_wind_gens].sum(axis=1)
    dk2_w_disp = gen_p[dk2_wind_gens].sum(axis=1)
    dk1_w_curt = (dk1_w_avail - dk1_w_disp).clip(lower=0.0)
    dk2_w_curt = (dk2_w_avail - dk2_w_disp).clip(lower=0.0)

    thermal_gens = [g for g in net.generators.index if net.generators.loc[g, "carrier"] == "thermal"]
    bal_gens = [g for g in net.generators.index if net.generators.loc[g, "carrier"] == "balancing"]
    ls_gens = meta["load_shedding_gens"]

    thermal_cost_h = (gen_p[thermal_gens] * gen_mc[thermal_gens]).sum(axis=1)
    bal_cost_h = (gen_p[bal_gens] * gen_mc[bal_gens]).sum(axis=1)
    ls_cost_h = (gen_p[ls_gens] * gen_mc[ls_gens]).sum(axis=1)
    wheeling = float(meta["gb_wheeling_cost"])
    hvdc_cost_h = pd.Series((p12 + p21) * wheeling, index=net.snapshots)

    bess_stats = _check_bess_physics(net, meta)
    c_deg = float(meta["bess_c_deg_eur_mwh"])
    if len(net.storage_units) > 0:
        bess_wear_h = net.storage_units_t.p_dispatch.sum(axis=1) * c_deg
        dk1_b_ch_h = net.storage_units_t.p_store["DK1_BESS"].to_numpy(dtype=float)
        dk1_b_di_h = net.storage_units_t.p_dispatch["DK1_BESS"].to_numpy(dtype=float)
        dk1_b_soc_h = net.storage_units_t.state_of_charge["DK1_BESS"].to_numpy(dtype=float)
        dk2_b_ch_h = net.storage_units_t.p_store["DK2_BESS"].to_numpy(dtype=float)
        dk2_b_di_h = net.storage_units_t.p_dispatch["DK2_BESS"].to_numpy(dtype=float)
        dk2_b_soc_h = net.storage_units_t.state_of_charge["DK2_BESS"].to_numpy(dtype=float)
    else:
        bess_wear_h = pd.Series(0.0, index=net.snapshots)
        zeros = np.zeros(len(net.snapshots), dtype=float)
        dk1_b_ch_h = dk1_b_di_h = dk1_b_soc_h = zeros
        dk2_b_ch_h = dk2_b_di_h = dk2_b_soc_h = zeros

    total_cost_h = thermal_cost_h + bal_cost_h + ls_cost_h + hvdc_cost_h + bess_wear_h
    obj_eur = float(net.objective)
    # Cross-check decomposed cost equals HiGHS objective value.
    decomp_total = float(total_cost_h.sum())
    if abs(decomp_total - obj_eur) > max(1.0, abs(obj_eur) * 1e-6):
        raise RuntimeError(
            f"[{scenario_id}] Cost decomposition mismatch: sum={decomp_total:.2f} vs obj={obj_eur:.2f}"
        )

    # Real 2025 unclipped imbalance-price settlement ledger (evaluates H2 incl. negative prices!).
    dk1_imb = df["dk1_imbalance_eur_mwh"].to_numpy(dtype=float)
    dk2_imb = df["dk2_imbalance_eur_mwh"].to_numpy(dtype=float)
    bess_imb_rev_eur = float(
        np.sum((dk1_b_di_h - dk1_b_ch_h) * dk1_imb + (dk2_b_di_h - dk2_b_ch_h) * dk2_imb)
    )
    bess_imb_net_after_wear_eur = bess_imb_rev_eur - float(bess_wear_h.sum())
    bess_charge_neg_imb_mwh = float(
        np.sum(dk1_b_ch_h[dk1_imb < 0.0]) + np.sum(dk2_b_ch_h[dk2_imb < 0.0])
    )
    curt_at_neg_imb_mwh = float(
        np.sum(dk1_w_curt.to_numpy(dtype=float)[dk1_imb < 0.0])
        + np.sum(dk2_w_curt.to_numpy(dtype=float)[dk2_imb < 0.0])
    )

    dk1_w_avail_mwh = float(dk1_w_avail.sum())
    dk2_w_avail_mwh = float(dk2_w_avail.sum())
    tot_w_avail_mwh = dk1_w_avail_mwh + dk2_w_avail_mwh
    dk1_curt_mwh = float(dk1_w_curt.sum())
    dk2_curt_mwh = float(dk2_w_curt.sum())
    tot_curt_mwh = dk1_curt_mwh + dk2_curt_mwh

    hourly_audit = ac_audit["hourly_audit_df"]
    hourly_df = pd.DataFrame(
        {
            "scenario_id": scenario_id,
            "timestamp_dk": df["timestamp_dk"].to_numpy(),
            "hour_idx": df["hour_idx"].to_numpy(dtype=int),
            "dk1_load_mw": df["dk1_load_mw"].to_numpy(dtype=float),
            "dk2_load_mw": df["dk2_load_mw"].to_numpy(dtype=float),
            "dk1_price_da_eur_mwh": df["dk1_price_da_eur_mwh"].to_numpy(dtype=float),
            "dk2_price_da_eur_mwh": df["dk2_price_da_eur_mwh"].to_numpy(dtype=float),
            "dk1_imbalance_eur_mwh": dk1_imb,
            "dk2_imbalance_eur_mwh": dk2_imb,
            "gb_hist_flow_mw": df["gb_flow_mw"].to_numpy(dtype=float),
            "dk1_wind_avail_mw": dk1_w_avail.to_numpy(dtype=float),
            "dk1_wind_dispatch_mw": dk1_w_disp.to_numpy(dtype=float),
            "dk1_wind_curtail_mw": dk1_w_curt.to_numpy(dtype=float),
            "dk2_wind_avail_mw": dk2_w_avail.to_numpy(dtype=float),
            "dk2_wind_dispatch_mw": dk2_w_disp.to_numpy(dtype=float),
            "dk2_wind_curtail_mw": dk2_w_curt.to_numpy(dtype=float),
            "dk1_thermal_mw": gen_p[[g for g in thermal_gens if g.startswith("DK1_")]].sum(axis=1).to_numpy(dtype=float),
            "dk2_thermal_mw": gen_p[[g for g in thermal_gens if g.startswith("DK2_")]].sum(axis=1).to_numpy(dtype=float),
            "dk1_balancing_mw": gen_p[[g for g in bal_gens if g.startswith("DK1_")]].sum(axis=1).to_numpy(dtype=float),
            "dk2_balancing_mw": gen_p[[g for g in bal_gens if g.startswith("DK2_")]].sum(axis=1).to_numpy(dtype=float),
            "load_shedding_mw": gen_p[ls_gens].sum(axis=1).to_numpy(dtype=float),
            "gb_net_flow_mw": gb_net,
            "gb_loss_mw": gb_loss,
            "dk1_bess_charge_mw": dk1_b_ch_h,
            "dk1_bess_discharge_mw": dk1_b_di_h,
            "dk1_bess_soc_mwh": dk1_b_soc_h,
            "dk2_bess_charge_mw": dk2_b_ch_h,
            "dk2_bess_discharge_mw": dk2_b_di_h,
            "dk2_bess_soc_mwh": dk2_b_soc_h,
            "thermal_cost_eur": thermal_cost_h.to_numpy(dtype=float),
            "balancing_cost_eur": bal_cost_h.to_numpy(dtype=float),
            "bess_wear_eur": bess_wear_h.to_numpy(dtype=float),
            "load_shedding_cost_eur": ls_cost_h.to_numpy(dtype=float),
            "hourly_system_cost_eur": total_cost_h.to_numpy(dtype=float),
            "max_dc_line_loading_pct": hourly_audit["max_dc_line_loading_pct"].to_numpy(dtype=float),
            "max_ac_line_loading_pct": hourly_audit["max_ac_line_loading_pct"].to_numpy(dtype=float),
            "v_min_pu": hourly_audit["v_min_pu"].to_numpy(dtype=float),
            "v_max_pu": hourly_audit["v_max_pu"].to_numpy(dtype=float),
        }
    )

    gb_nominal = float(meta["gb_nominal_mw"])
    summary: dict[str, Any] = {
        "scenario_id": scenario_id,
        "hours": int(len(df)),
        "gb_mode": str(meta["gb_mode"]),
        "gb_capacity_mw": gb_cap,
        "has_bess": bool(len(net.storage_units) > 0),
        "bess_c_deg_eur_mwh": c_deg,
        "solver_status": status,
        "solver_condition": condition,
        "opt_solve_time_s": float(opt_time_s),
        "pf_solve_time_s": float(ac_audit["pf_solve_time_s"]),
        "min_gen_p_mw": min_gen_p,
        "total_cost_eur": obj_eur,
        "thermal_cost_eur": float(thermal_cost_h.sum()),
        "balancing_cost_eur": float(bal_cost_h.sum()),
        "hvdc_wheeling_cost_eur": float(hvdc_cost_h.sum()),
        "bess_wear_cost_eur": float(bess_wear_h.sum()),
        "load_shedding_cost_eur": float(ls_cost_h.sum()),
        "load_shedding_mwh": float(gen_p[ls_gens].sum().sum()),
        "dk1_wind_avail_mwh": dk1_w_avail_mwh,
        "dk2_wind_avail_mwh": dk2_w_avail_mwh,
        "total_wind_avail_mwh": tot_w_avail_mwh,
        "dk1_curtailment_mwh": dk1_curt_mwh,
        "dk2_curtailment_mwh": dk2_curt_mwh,
        "total_curtailment_mwh": tot_curt_mwh,
        "dk1_curtailment_pct": (100.0 * dk1_curt_mwh / dk1_w_avail_mwh) if dk1_w_avail_mwh > 0.0 else 0.0,
        "dk2_curtailment_pct": (100.0 * dk2_curt_mwh / dk2_w_avail_mwh) if dk2_w_avail_mwh > 0.0 else 0.0,
        "total_curtailment_pct": (100.0 * tot_curt_mwh / tot_w_avail_mwh) if tot_w_avail_mwh > 0.0 else 0.0,
        "dk1_balancing_mwh": float(gen_p[[g for g in bal_gens if g.startswith("DK1_")]].sum().sum()),
        "dk2_balancing_mwh": float(gen_p[[g for g in bal_gens if g.startswith("DK2_")]].sum().sum()),
        "gb_throughput_mwh": float(np.sum(np.abs(gb_net))),
        "gb_dk1_to_dk2_mwh": float(np.sum(p12)),
        "gb_dk2_to_dk1_mwh": float(np.sum(p21)),
        "gb_loss_mwh": float(np.sum(gb_loss)),
        "gb_utilization_pct": float(np.mean(np.abs(gb_net)) / gb_nominal * 100.0) if gb_nominal > 0.0 else 0.0,
        "gb_max_abs_net_mw": gb_max_abs,
        "gb_max_simultaneous_mw": max_sim_gb,
        "gb_max_eff_ratio_err": max_eff_err,
        **bess_stats,
        "bess_unclipped_imb_revenue_eur": bess_imb_rev_eur,
        "bess_unclipped_imb_net_eur": bess_imb_net_after_wear_eur,
        "bess_charge_neg_imb_mwh": bess_charge_neg_imb_mwh,
        "curt_at_neg_imb_mwh": curt_at_neg_imb_mwh,
        "ac_pf_converged_rate": float(ac_audit["converged_rate"]),
        "ac_v_min_pu": float(ac_audit["v_min_pu"]),
        "ac_v_max_pu": float(ac_audit["v_max_pu"]),
        "ac_overvoltage_bus_hours_all": int(ac_audit["overvoltage_bus_hours_all"]),
        "ac_overvoltage_bus_hours_pq": int(ac_audit["overvoltage_bus_hours_pq"]),
        "ac_overvoltage_bus_hours_hv": int(ac_audit["overvoltage_bus_hours_hv"]),
        "ac_undervoltage_bus_hours_all": int(ac_audit["undervoltage_bus_hours_all"]),
        "max_dc_line_loading_pct": float(ac_audit["max_dc_line_loading_pct"]),
        "max_ac_line_loading_pct": float(ac_audit["max_ac_line_loading_pct"]),
        "dk1_max_ac_line_loading_pct": float(ac_audit["dk1_max_ac_line_loading_pct"]),
        "dk2_max_ac_line_loading_pct": float(ac_audit["dk2_max_ac_line_loading_pct"]),
        "max_dc_trafo_loading_pct": float(ac_audit["max_dc_trafo_loading_pct"]),
        "max_ac_trafo_loading_pct": float(ac_audit["max_ac_trafo_loading_pct"]),
        "max_ac_minus_dc_line_gap_pct": float(ac_audit["max_ac_minus_dc_line_gap_pct"]),
        "max_ac_minus_dc_trafo_gap_pct": float(ac_audit["max_ac_minus_dc_trafo_gap_pct"]),
        "max_ac_minus_dc_gap_pct": float(ac_audit["max_ac_minus_dc_gap_pct"]),
        "mean_abs_ac_minus_dc_gap_pct": float(ac_audit["mean_abs_ac_minus_dc_gap_pct"]),
        "residual_ac_overload_line_hours": int(ac_audit["residual_ac_overload_line_hours"]),
        "residual_ac_overload_trafo_hours": int(ac_audit["residual_ac_overload_trafo_hours"]),
        "residual_ac_overload_branch_hours": int(
            ac_audit["residual_ac_overload_line_hours"] + ac_audit["residual_ac_overload_trafo_hours"]
        ),
        "worst_ac_line": str(ac_audit["worst_ac_line"]),
        "dk1_ac_loss_mwh": float(ac_audit["dk1_ac_loss_mwh"]),
        "dk2_ac_loss_mwh": float(ac_audit["dk2_ac_loss_mwh"]),
    }

    return {
        "summary": summary,
        "hourly_df": hourly_df,
        "hourly_audit_df": hourly_audit,
        "bus_voltage_summary_df": ac_audit["bus_voltage_summary_df"],
    }


def solve_scenario(
    scenario_id: str,
    storm_df: pd.DataFrame,
    cfg: dict[str, Any] | None = None,
    *,
    gb_mode: str = "dynamic",
    gb_capacity_mw: float = 600.0,
    add_bess: bool = False,
    bess_c_deg_eur_mwh: float = 20.0,
    use_sclopf: bool = True,
) -> dict[str, Any]:
    """Build, solve N-1 SCLOPF (PyPSA + HiGHS), verify HVDC/BESS physics, and run Dual-Slack AC PF."""
    config = cfg or load_config()
    solver = str(config["optimization"]["solver"])
    df = storm_df.reset_index(drop=True)

    net, meta = build_dk_dual_island_network(
        df,
        cfg=config,
        gb_mode=gb_mode,
        gb_capacity_mw=gb_capacity_mw,
        add_bess=add_bess,
        bess_c_deg_eur_mwh=bess_c_deg_eur_mwh,
    )

    t0 = time.perf_counter()
    if use_sclopf:
        status, condition = net.optimize.optimize_security_constrained(
            branch_outages=meta["outage_lines"],
            solver_name=solver,
            model_kwargs={"include_objective_constant": False},
        )
    else:
        status, condition = net.optimize(
            solver_name=solver,
            include_objective_constant=False,
        )
    opt_time_s = time.perf_counter() - t0
    if (status, condition) != ("ok", "optimal"):
        raise RuntimeError(f"[{scenario_id}] Optimization failed: status={status!r}, condition={condition!r}")

    ac_audit = run_dual_slack_ac_audit(net, cfg=config, meta=meta)
    return _extract_mode_b_results(scenario_id, net, meta, df, ac_audit, status, condition, opt_time_s)


def run_all_scenarios(
    storm_df: pd.DataFrame | None = None,
    cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run all 8 locked Mode B scenarios (S1, S2, S3 deg=20/0, S4 300/0 no-BESS & BESS)."""
    config = cfg or load_config()
    df = load_storm_week() if storm_df is None else storm_df.reset_index(drop=True)

    results: dict[str, dict[str, Any]] = {}
    summary_rows: list[dict[str, Any]] = []
    hourly_parts: list[pd.DataFrame] = []
    audit_parts: list[pd.DataFrame] = []

    for spec in SCENARIO_SPECS:
        sid = str(spec["scenario_id"])
        res = solve_scenario(
            sid,
            df,
            cfg=config,
            gb_mode=str(spec["gb_mode"]),
            gb_capacity_mw=float(spec["gb_capacity_mw"]),
            add_bess=bool(spec["add_bess"]),
            bess_c_deg_eur_mwh=float(spec["bess_c_deg_eur_mwh"]),
            use_sclopf=True,
        )
        res["summary"]["label"] = str(spec["label"])
        res["summary"]["group"] = str(spec["group"])
        results[sid] = res
        summary_rows.append(res["summary"])
        hourly_parts.append(res["hourly_df"])
        hdf = res["hourly_audit_df"].copy()
        hdf.insert(0, "scenario_id", sid)
        audit_parts.append(hdf)

    s2_sm = results["s2_dynamic_hvdc_valve"]["summary"]
    s3a_sm = results["s3a_dynamic_hvdc_bess_deg20"]["summary"]
    s3b_sm = results["s3b_dynamic_hvdc_bess_deg0"]["summary"]

    eliminated_mwh = float(s3b_sm["total_bess_discharge_mwh"] - s3a_sm["total_bess_discharge_mwh"])
    # Gross system value (excluding wear charge) saved by BESS at deg=20 vs deg=0.
    gross_saving_deg20 = float(s2_sm["total_cost_eur"] - (s3a_sm["total_cost_eur"] - s3a_sm["bess_wear_cost_eur"]))
    gross_saving_deg0 = float(s2_sm["total_cost_eur"] - s3b_sm["total_cost_eur"])
    eliminated_gross_value = gross_saving_deg0 - gross_saving_deg20

    s3a_h = results["s3a_dynamic_hvdc_bess_deg20"]["hourly_df"]
    s3b_h = results["s3b_dynamic_hvdc_bess_deg0"]["hourly_df"]
    wear_eliminated_discharge_hours = int(
        (
            (s3b_h["dk1_bess_discharge_mw"] + s3b_h["dk2_bess_discharge_mw"] > 1e-2)
            & (s3a_h["dk1_bess_discharge_mw"] + s3a_h["dk2_bess_discharge_mw"] <= 1e-2)
        ).sum()
    )
    s3a_curt_h = s3a_h["dk1_wind_curtail_mw"] + s3a_h["dk2_wind_curtail_mw"]
    s3b_curt_h = s3b_h["dk1_wind_curtail_mw"] + s3b_h["dk2_wind_curtail_mw"]
    curt_beats_bess_hours = int(((s3a_curt_h - s3b_curt_h) > 1e-2).sum())

    h2_economics: dict[str, Any] = {
        "s2_cost_eur": float(s2_sm["total_cost_eur"]),
        "s3a_cost_eur": float(s3a_sm["total_cost_eur"]),
        "s3b_cost_eur": float(s3b_sm["total_cost_eur"]),
        "s3a_net_saving_vs_s2_eur": float(s2_sm["total_cost_eur"] - s3a_sm["total_cost_eur"]),
        "s3b_net_saving_vs_s2_eur": float(gross_saving_deg0),
        "s3a_discharged_mwh": float(s3a_sm["total_bess_discharge_mwh"]),
        "s3b_discharged_mwh": float(s3b_sm["total_bess_discharge_mwh"]),
        "wear_eliminated_mwh": eliminated_mwh,
        "wear_eliminated_pct": (
            100.0 * eliminated_mwh / float(s3b_sm["total_bess_discharge_mwh"])
            if float(s3b_sm["total_bess_discharge_mwh"]) > 0.0
            else 0.0
        ),
        "s3a_avg_net_saving_eur_per_mwh": (
            float(s2_sm["total_cost_eur"] - s3a_sm["total_cost_eur"]) / float(s3a_sm["total_bess_discharge_mwh"])
            if float(s3a_sm["total_bess_discharge_mwh"]) > 0.0
            else 0.0
        ),
        "eliminated_cycles_marginal_value_eur_per_mwh": (
            eliminated_gross_value / eliminated_mwh if eliminated_mwh > 1e-6 else 0.0
        ),
        "wear_eliminated_discharge_hours": wear_eliminated_discharge_hours,
        "curtailment_beats_bess_hours": curt_beats_bess_hours,
        "s3a_unclipped_imb_revenue_eur": float(s3a_sm["bess_unclipped_imb_revenue_eur"]),
        "s3a_unclipped_imb_net_eur": float(s3a_sm["bess_unclipped_imb_net_eur"]),
        "s3b_unclipped_imb_revenue_eur": float(s3b_sm["bess_unclipped_imb_revenue_eur"]),
        "s3a_charge_neg_imb_mwh": float(s3a_sm["bess_charge_neg_imb_mwh"]),
        "s3b_charge_neg_imb_mwh": float(s3b_sm["bess_charge_neg_imb_mwh"]),
    }

    return {
        "results": results,
        "summary_df": pd.DataFrame(summary_rows),
        "hourly_dispatch_df": pd.concat(hourly_parts, ignore_index=True),
        "hourly_audit_df": pd.concat(audit_parts, ignore_index=True),
        "h2_economics": h2_economics,
    }


def _collect_mode_a_topology_rows(
    net: pypsa.Network,
    template_net: pypsa.Network,
    meta: dict[str, Any],
    ac_audit: dict[str, Any],
    outage_case: str,
    gb_cap_pct: float,
    setpoint_mw: float,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    ts = net.snapshots[0]
    v_pu = ac_audit["v_pu"].loc[ts]
    v_ang_deg = ac_audit["v_ang_deg"].loc[ts]
    pv_or_slack = set(net.generators.loc[net.generators["control"].isin(["Slack", "PV"]), "bus"])
    gb_buses = {meta["dk1_gb_bus"], meta["dk2_gb_bus"]}

    node_rows: list[dict[str, Any]] = []
    for b in template_net.buses.index:
        bname = str(b)
        node_rows.append(
            {
                "outage_case": outage_case,
                "gb_capacity_pct": float(gb_cap_pct),
                "hvdc_setpoint_mw": float(setpoint_mw),
                "bus": bname,
                "island": "DK1" if bname.startswith("DK1_") else "DK2",
                "x": float(template_net.buses.loc[bname, "x"]),
                "y": float(template_net.buses.loc[bname, "y"]),
                "v_nom_kv": float(template_net.buses.loc[bname, "v_nom"]),
                "v_mag_pu": float(v_pu[bname]),
                "v_ang_deg": float(v_ang_deg[bname]),
                "is_pv_or_slack": bool(bname in pv_or_slack),
                "is_gb_landing": bool(bname in gb_buses),
            }
        )

    ac_line_pct = ac_audit["ac_line_load_pct"].loc[ts]
    dc_line_pct = ac_audit["dc_line_load_pct"].loc[ts]
    ac_tr_pct = ac_audit["ac_trafo_load_pct"].loc[ts]
    dc_tr_pct = ac_audit["dc_trafo_load_pct"].loc[ts]
    edge_rows: list[dict[str, Any]] = []

    for lname in template_net.lines.index:
        b0 = str(template_net.lines.loc[lname, "bus0"])
        b1 = str(template_net.lines.loc[lname, "bus1"])
        in_svc = lname in net.lines.index
        edge_rows.append(
            {
                "outage_case": outage_case,
                "gb_capacity_pct": float(gb_cap_pct),
                "hvdc_setpoint_mw": float(setpoint_mw),
                "edge_id": str(lname),
                "edge_type": "line",
                "island": "DK1" if b0.startswith("DK1_") else "DK2",
                "bus0": b0,
                "bus1": b1,
                "x0": float(template_net.buses.loc[b0, "x"]),
                "y0": float(template_net.buses.loc[b0, "y"]),
                "x1": float(template_net.buses.loc[b1, "x"]),
                "y1": float(template_net.buses.loc[b1, "y"]),
                "s_nom_mva": float(template_net.lines.loc[lname, "s_nom"]),
                "p0_mw": float(net.lines_t.p0.loc[ts, lname]) if in_svc else 0.0,
                "q0_mvar": float(net.lines_t.q0.loc[ts, lname]) if in_svc else 0.0,
                "loading_ac_pct": float(ac_line_pct[lname]) if in_svc else 0.0,
                "loading_dc_pct": float(dc_line_pct[lname]) if in_svc else 0.0,
                "in_service": bool(in_svc),
            }
        )

    for tname in template_net.transformers.index:
        b0 = str(template_net.transformers.loc[tname, "bus0"])
        b1 = str(template_net.transformers.loc[tname, "bus1"])
        edge_rows.append(
            {
                "outage_case": outage_case,
                "gb_capacity_pct": float(gb_cap_pct),
                "hvdc_setpoint_mw": float(setpoint_mw),
                "edge_id": str(tname),
                "edge_type": "transformer",
                "island": "DK1" if b0.startswith("DK1_") else "DK2",
                "bus0": b0,
                "bus1": b1,
                "x0": float(template_net.buses.loc[b0, "x"]),
                "y0": float(template_net.buses.loc[b0, "y"]),
                "x1": float(template_net.buses.loc[b1, "x"]),
                "y1": float(template_net.buses.loc[b1, "y"]),
                "s_nom_mva": float(template_net.transformers.loc[tname, "s_nom"]),
                "p0_mw": float(net.transformers_t.p0.loc[ts, tname]),
                "q0_mvar": float(net.transformers_t.q0.loc[ts, tname]),
                "loading_ac_pct": float(ac_tr_pct[tname]),
                "loading_dc_pct": float(dc_tr_pct[tname]),
                "in_service": True,
            }
        )

    gb_cap_mw = float(meta["gb_capacity_mw"])
    gb_pct_load = (abs(setpoint_mw) / gb_cap_mw * 100.0) if gb_cap_mw > 0.0 else 0.0
    b0 = meta["dk1_gb_bus"]
    b1 = meta["dk2_gb_bus"]
    edge_rows.append(
        {
            "outage_case": outage_case,
            "gb_capacity_pct": float(gb_cap_pct),
            "hvdc_setpoint_mw": float(setpoint_mw),
            "edge_id": "GREAT_BELT_HVDC",
            "edge_type": "hvdc",
            "island": "HVDC",
            "bus0": b0,
            "bus1": b1,
            "x0": float(template_net.buses.loc[b0, "x"]),
            "y0": float(template_net.buses.loc[b0, "y"]),
            "x1": float(template_net.buses.loc[b1, "x"]),
            "y1": float(template_net.buses.loc[b1, "y"]),
            "s_nom_mva": gb_cap_mw,
            "p0_mw": float(setpoint_mw),
            "q0_mvar": 0.0,
            "loading_ac_pct": float(gb_pct_load),
            "loading_dc_pct": float(gb_pct_load),
            "in_service": bool(gb_cap_mw > 0.0),
        }
    )

    return node_rows, edge_rows


def run_mode_a_hvdc_lab(
    storm_df: pd.DataFrame | None = None,
    cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Solve Peak Wind Stress Hour across HVDC setpoints, derates & Top-6 AC N-1 line outages."""
    config = cfg or load_config()
    df = load_storm_week() if storm_df is None else storm_df.reset_index(drop=True)
    peak_rows = df.loc[df["is_peak_stress_hour"]]
    if len(peak_rows) != 1:
        raise ValueError(f"Expected strictly 1 peak stress hour row, got {len(peak_rows)}")
    peak_df = peak_rows.reset_index(drop=True)

    opt_cfg = config["optimization"]
    solver = str(opt_cfg["solver"])
    sp_min = float(opt_cfg["mode_a_hvdc_sweep_min_mw"])
    sp_max = float(opt_cfg["mode_a_hvdc_sweep_max_mw"])
    sp_step = float(opt_cfg["mode_a_hvdc_sweep_step_mw"])
    n_steps = int(round((sp_max - sp_min) / sp_step)) + 1
    base_grid = np.array([sp_min + i * sp_step for i in range(n_steps)], dtype=np.float64)

    template_net, template_meta = build_dk_dual_island_network(peak_df, cfg=config, gb_mode="dynamic")
    nominal_gb = float(template_meta["gb_nominal_mw"])

    cases: list[tuple[str, float, str | None]] = [("Base N-0", 100.0, None)]
    for ln in template_meta["outage_lines"]:
        cases.append((f"Outage: {ln}", 100.0, ln))
    cases.append(("Great Belt 50%", 50.0, None))
    cases.append(("Great Belt 0%", 0.0, None))

    sweep_rows: list[dict[str, Any]] = []
    node_rows: list[dict[str, Any]] = []
    edge_rows: list[dict[str, Any]] = []

    for outage_case, cap_pct, outage_line in cases:
        gb_cap_mw = nominal_gb * (cap_pct / 100.0)
        if gb_cap_mw == 0.0:
            setpoints = np.array([0.0], dtype=np.float64)
        else:
            setpoints = base_grid[np.abs(base_grid) <= gb_cap_mw + 1e-9]

        fwd = str(template_meta["forward_link"])
        rev = str(template_meta["reverse_link"])
        link_p_nom = float(template_meta["gb_link_p_nom_mw"])

        for sp in setpoints:
            sp_val = float(sp)
            # Clone pre-built intact template network once per sweep point to avoid rebuilding tables 99x.
            net = template_net.copy()
            fwd_pu = max(sp_val, 0.0) / link_p_nom
            rev_pu = max(-sp_val, 0.0) / link_p_nom
            net.links_t.p_min_pu.loc[:, fwd] = fwd_pu
            net.links_t.p_max_pu.loc[:, fwd] = fwd_pu
            net.links_t.p_min_pu.loc[:, rev] = rev_pu
            net.links_t.p_max_pu.loc[:, rev] = rev_pu
            if outage_line is not None:
                net.remove("Line", outage_line)
                assert_dual_island_topology(net)
            meta = dict(template_meta)
            meta["gb_capacity_mw"] = gb_cap_mw
            meta["gb_mode"] = "fixed_setpoint"
            meta["outage_line_override"] = outage_line
            status, condition = net.optimize(
                solver_name=solver,
                include_objective_constant=False,
            )
            if (status, condition) != ("ok", "optimal"):
                raise RuntimeError(
                    f"Mode A [{outage_case} @ {sp_val:+.0f} MW] failed: ({status}, {condition})"
                )

            ac_audit = run_dual_slack_ac_audit(net, cfg=config, meta=meta)
            gen_p = ac_audit["lp_gen_p"].iloc[0]
            w_avail = net.generators_t.p_max_pu[meta["wind_gens"]].iloc[0] * net.generators.loc[meta["wind_gens"], "p_nom"]
            dk1_curt = float((w_avail[meta["dk1_wind_gens"]] - gen_p[meta["dk1_wind_gens"]]).clip(lower=0.0).sum())
            dk2_curt = float((w_avail[meta["dk2_wind_gens"]] - gen_p[meta["dk2_wind_gens"]]).clip(lower=0.0).sum())
            ls_mw = float(gen_p[meta["load_shedding_gens"]].sum())
            ha = ac_audit["hourly_audit_df"].iloc[0]
            ov_lines = int(ha["residual_ac_overload_lines"])
            ov_trafos = int(ha["residual_ac_overload_trafos"])

            sweep_rows.append(
                {
                    "outage_case": outage_case,
                    "gb_capacity_pct": float(cap_pct),
                    "gb_capacity_mw": float(gb_cap_mw),
                    "hvdc_setpoint_mw": sp_val,
                    "dk1_max_ac_loading_pct": float(ha["dk1_max_ac_line_loading_pct"]),
                    "dk2_max_ac_loading_pct": float(ha["dk2_max_ac_line_loading_pct"]),
                    "max_ac_loading_pct": float(ha["max_ac_line_loading_pct"]),
                    "max_dc_loading_pct": float(ha["max_dc_line_loading_pct"]),
                    "max_dc_trafo_loading_pct": float(ha["max_dc_trafo_loading_pct"]),
                    "max_ac_trafo_loading_pct": float(ha["max_ac_trafo_loading_pct"]),
                    "residual_ac_overload_lines": ov_lines,
                    "residual_ac_overload_trafos": ov_trafos,
                    "residual_ac_overloads": ov_lines + ov_trafos,
                    "v_min_pu": float(ha["v_min_pu"]),
                    "v_max_pu": float(ha["v_max_pu"]),
                    "overvoltage_buses_all": int(ha["overvoltage_buses_all"]),
                    "overvoltage_buses_pq": int(ha["overvoltage_buses_pq"]),
                    "dk1_curtailment_mw": dk1_curt,
                    "dk2_curtailment_mw": dk2_curt,
                    "total_curtailment_mw": dk1_curt + dk2_curt,
                    "load_shedding_mw": ls_mw,
                    "system_cost_eur_h": float(net.objective),
                    "ac_pf_converged": bool(ha["ac_pf_converged"]),
                }
            )
            n_r, e_r = _collect_mode_a_topology_rows(
                net, template_net, meta, ac_audit, outage_case, cap_pct, sp_val
            )
            node_rows.extend(n_r)
            edge_rows.extend(e_r)

    sweep_df = pd.DataFrame(sweep_rows)
    sweep_df["hvdc_setpoint_mw"] = sweep_df["hvdc_setpoint_mw"].astype(np.float64)
    sweep_df["gb_capacity_pct"] = sweep_df["gb_capacity_pct"].astype(np.float64)

    nodes_df = pd.DataFrame(node_rows)
    nodes_df["hvdc_setpoint_mw"] = nodes_df["hvdc_setpoint_mw"].astype(np.float64)
    nodes_df["gb_capacity_pct"] = nodes_df["gb_capacity_pct"].astype(np.float64)

    edges_df = pd.DataFrame(edge_rows)
    edges_df["hvdc_setpoint_mw"] = edges_df["hvdc_setpoint_mw"].astype(np.float64)
    edges_df["gb_capacity_pct"] = edges_df["gb_capacity_pct"].astype(np.float64)

    return {
        "peak_timestamp_dk": str(peak_df["timestamp_dk"].iloc[0]),
        "peak_hour_idx": int(peak_df["hour_idx"].iloc[0]),
        "peak_hist_gb_flow_mw": float(peak_df["gb_flow_mw"].iloc[0]),
        "sweep_df": sweep_df,
        "nodes_df": nodes_df,
        "edges_df": edges_df,
    }
