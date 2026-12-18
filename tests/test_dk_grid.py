"""Task 3 TDD tests for dual-island network builder, SCLOPF 4-scenario engine & Dual-Slack AC audit."""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from dk_grid.config import load_config
from dk_grid.network.build_dk_dual_island import (
    assert_dual_island_topology,
    build_dk_dual_island_network,
    load_storm_week,
)
from dk_grid.optimization.dispatch import (
    run_dual_slack_ac_audit,
    run_mode_a_hvdc_lab,
    solve_scenario,
)


@pytest.fixture(scope="module")
def cfg() -> dict:
    return load_config()


@pytest.fixture(scope="module")
def storm_df() -> pd.DataFrame:
    return load_storm_week()


@pytest.fixture(scope="module")
def slice_24h(storm_df: pd.DataFrame) -> pd.DataFrame:
    """24-hour slice containing Peak Wind Stress Hour (hour_idx=29, 2025-06-24)."""
    return storm_df.iloc[24:48].copy().reset_index(drop=True)


def test_dual_island_topology_and_coordinates(slice_24h: pd.DataFrame, cfg: dict) -> None:
    n, meta = build_dk_dual_island_network(
        slice_24h,
        cfg=cfg,
        gb_mode="dynamic",
        gb_capacity_mw=600.0,
        add_bess=True,
        bess_c_deg_eur_mwh=20.0,
    )
    info = assert_dual_island_topology(n)
    assert info["num_sub_networks"] == 2
    assert sorted(info["slack_counts"].values()) == [1, 1]
    assert info["cross_island_ac_branches"] == 0

    # All marginal costs strictly >= 0 (no paid-sink distortion or phantom loop burn-off).
    assert float(n.get_switchable_as_dense("Generator", "marginal_cost").min().min()) >= 0.0
    assert float(n.links["marginal_cost"].min()) >= 0.0
    assert float(n.storage_units["marginal_cost"].min()) >= 0.0

    # Wind generators match Energinet totals identically.
    dk1_wind_gens = [g for g in n.generators.index if g.startswith("DK1_WIND_")]
    dk2_wind_gens = [g for g in n.generators.index if g.startswith("DK2_WIND_")]
    dk1_avail = (n.generators_t.p_max_pu[dk1_wind_gens] * n.generators.loc[dk1_wind_gens, "p_nom"]).sum(axis=1)
    dk2_avail = (n.generators_t.p_max_pu[dk2_wind_gens] * n.generators.loc[dk2_wind_gens, "p_nom"]).sum(axis=1)
    np.testing.assert_allclose(dk1_avail.to_numpy(), slice_24h["dk1_wind_mw"].to_numpy(), atol=1e-4)
    np.testing.assert_allclose(dk2_avail.to_numpy(), slice_24h["dk2_wind_mw"].to_numpy(), atol=1e-4)

    # Load sums match Energinet totals identically.
    dk1_loads = [c for c in n.loads.index if c.startswith("DK1_")]
    dk2_loads = [c for c in n.loads.index if c.startswith("DK2_")]
    np.testing.assert_allclose(
        n.loads_t.p_set[dk1_loads].sum(axis=1).to_numpy(), slice_24h["dk1_load_mw"].to_numpy(), atol=1e-4
    )
    np.testing.assert_allclose(
        n.loads_t.p_set[dk2_loads].sum(axis=1).to_numpy(), slice_24h["dk2_load_mw"].to_numpy(), atol=1e-4
    )

    # Deterministic, non-overlapping coordinates with DK1 left of DK2 across Great Belt strait.
    dk1_buses = n.buses.index[n.buses.index.str.startswith("DK1_")]
    dk2_buses = n.buses.index[n.buses.index.str.startswith("DK2_")]
    assert float(n.buses.loc[dk1_buses, "x"].max()) < float(n.buses.loc[dk2_buses, "x"].min())
    coords = list(zip(n.buses["x"].round(4), n.buses["y"].round(4)))
    assert len(coords) == len(set(coords)), "Overlapping bus coordinates detected"
    assert len(meta["outage_lines"]) == 6
    assert sum(1 for ln in meta["outage_lines"] if ln.startswith("DK1_")) == 3
    assert sum(1 for ln in meta["outage_lines"] if ln.startswith("DK2_")) == 3
    for ln in meta["outage_lines"]:
        b0 = n.lines.loc[ln, "bus0"]
        assert float(n.buses.loc[b0, "v_nom"]) >= 100.0


def test_storage_unit_ac_pf_injection_sign_convention(slice_24h: pd.DataFrame, cfg: dict) -> None:
    """Verify StorageUnit p_set = p_dispatch - p_store matches exact load/gen injection in PyPSA n.pf()."""
    sub = slice_24h.iloc[:2].copy().reset_index(drop=True)
    n_bess, _ = build_dk_dual_island_network(sub, cfg=cfg, gb_mode="dynamic", gb_capacity_mw=0.0, add_bess=True)
    n_ref, _ = build_dk_dual_island_network(sub, cfg=cfg, gb_mode="dynamic", gb_capacity_mw=0.0, add_bess=False)

    # Charge 40 MW at t0 (-40 MW net injection), discharge 30 MW at t1 (+30 MW net injection) on DK1_b3.
    n_bess.generators_t.p_set = pd.DataFrame(0.0, index=n_bess.snapshots, columns=n_bess.generators.index)
    n_bess.links_t.p_set = pd.DataFrame(0.0, index=n_bess.snapshots, columns=n_bess.links.index)
    n_bess.storage_units_t.p_set = pd.DataFrame(
        {"DK1_BESS": [-40.0, 30.0], "DK2_BESS": [0.0, 0.0]},
        index=n_bess.snapshots,
    )

    n_ref.generators_t.p_set = pd.DataFrame(0.0, index=n_ref.snapshots, columns=n_ref.generators.index)
    n_ref.links_t.p_set = pd.DataFrame(0.0, index=n_ref.snapshots, columns=n_ref.links.index)
    n_ref.add("Load", "DK1_EQUIV_BESS", bus="DK1_b3", p_set=[40.0, -30.0], q_set=[0.0, 0.0])

    assert bool(n_bess.pf(use_seed=True)["converged"].to_numpy().all())
    assert bool(n_ref.pf(use_seed=True)["converged"].to_numpy().all())

    v_diff = (n_bess.buses_t.v_mag_pu - n_ref.buses_t.v_mag_pu).abs().max().max()
    slack_diff = (n_bess.generators_t.p["DK1_G_SLACK"] - n_ref.generators_t.p["DK1_G_SLACK"]).abs().max()
    assert float(v_diff) < 1e-9
    assert float(slack_diff) < 1e-6


def test_scenarios_hvdc_bess_monotonicity_and_ac_audit(slice_24h: pd.DataFrame, cfg: dict) -> None:
    s1 = solve_scenario("s1_rigid_hvdc_baseline", slice_24h, cfg=cfg, gb_mode="rigid_historical", gb_capacity_mw=600.0)
    s2 = solve_scenario("s2_dynamic_hvdc_valve", slice_24h, cfg=cfg, gb_mode="dynamic", gb_capacity_mw=600.0)
    s3a = solve_scenario(
        "s3a_dynamic_hvdc_bess_deg20",
        slice_24h,
        cfg=cfg,
        gb_mode="dynamic",
        gb_capacity_mw=600.0,
        add_bess=True,
        bess_c_deg_eur_mwh=20.0,
    )
    s3b = solve_scenario(
        "s3b_dynamic_hvdc_bess_deg0",
        slice_24h,
        cfg=cfg,
        gb_mode="dynamic",
        gb_capacity_mw=600.0,
        add_bess=True,
        bess_c_deg_eur_mwh=0.0,
    )
    s4_300_no = solve_scenario("s4_gb300_no_bess", slice_24h, cfg=cfg, gb_mode="dynamic", gb_capacity_mw=300.0)
    s4_300_bess = solve_scenario(
        "s4_gb300_bess_deg20",
        slice_24h,
        cfg=cfg,
        gb_mode="dynamic",
        gb_capacity_mw=300.0,
        add_bess=True,
        bess_c_deg_eur_mwh=20.0,
    )
    s4_0_no = solve_scenario("s4_gb0_no_bess", slice_24h, cfg=cfg, gb_mode="dynamic", gb_capacity_mw=0.0)
    s4_0_bess = solve_scenario(
        "s4_gb0_bess_deg20",
        slice_24h,
        cfg=cfg,
        gb_mode="dynamic",
        gb_capacity_mw=0.0,
        add_bess=True,
        bess_c_deg_eur_mwh=20.0,
    )

    all_res = [s1, s2, s3a, s3b, s4_300_no, s4_300_bess, s4_0_no, s4_0_bess]
    for r in all_res:
        sm = r["summary"]
        assert sm["solver_status"] == "ok"
        assert sm["solver_condition"] == "optimal"
        assert sm["min_gen_p_mw"] >= -1e-6
        assert sm["gb_max_simultaneous_mw"] < 1e-4
        assert sm["gb_max_eff_ratio_err"] < 1e-4
        assert sm["gb_max_abs_net_mw"] <= sm["gb_capacity_mw"] + 1e-4
        assert sm["ac_pf_converged_rate"] == pytest.approx(1.0)
        assert math.isfinite(sm["ac_v_min_pu"]) and math.isfinite(sm["ac_v_max_pu"])
        assert 0.85 <= sm["ac_v_min_pu"] <= sm["ac_v_max_pu"] <= 1.15
        if sm["has_bess"]:
            assert sm["bess_max_simultaneous_mw"] < 1e-4
            assert sm["bess_cyclic_soc_err_mwh"] < 1e-4

    # Strict cost monotonicity (identical non-negative cost table, nested feasible sets).
    eps = 1e-2
    assert s3b["summary"]["total_cost_eur"] <= s3a["summary"]["total_cost_eur"] + eps
    assert s3a["summary"]["total_cost_eur"] <= s2["summary"]["total_cost_eur"] + eps
    assert s2["summary"]["total_cost_eur"] <= s1["summary"]["total_cost_eur"] + eps

    assert s4_0_no["summary"]["total_cost_eur"] >= s4_300_no["summary"]["total_cost_eur"] - eps
    assert s4_300_no["summary"]["total_cost_eur"] >= s2["summary"]["total_cost_eur"] - eps

    # BESS emergency value under Great Belt contingencies.
    assert s4_300_bess["summary"]["total_cost_eur"] <= s4_300_no["summary"]["total_cost_eur"] + eps
    assert s4_0_bess["summary"]["total_cost_eur"] <= s4_0_no["summary"]["total_cost_eur"] + eps

    # Non-vacuous stress: S1 exhibits substantial wind curtailment & S2 reduces both cost and curtailment.
    assert s1["summary"]["total_curtailment_mwh"] > 1000.0
    assert s2["summary"]["total_cost_eur"] < s1["summary"]["total_cost_eur"]
    assert s2["summary"]["total_curtailment_mwh"] < s1["summary"]["total_curtailment_mwh"]

    # Zero load shedding on this storm day across intact and contingency runs.
    assert s1["summary"]["load_shedding_mwh"] == pytest.approx(0.0, abs=1e-4)
    assert s2["summary"]["load_shedding_mwh"] == pytest.approx(0.0, abs=1e-4)

    # Complete split (0 MW) forces net HVDC to exactly 0.
    assert s4_0_no["summary"]["gb_max_abs_net_mw"] < 1e-4


def test_mode_a_hvdc_valve_lab_sweep_and_topology(storm_df: pd.DataFrame, cfg: dict) -> None:
    lab = run_mode_a_hvdc_lab(storm_df, cfg=cfg)
    sweep = lab["sweep_df"]
    nodes = lab["nodes_df"]
    edges = lab["edges_df"]

    assert sweep["hvdc_setpoint_mw"].dtype == np.float64
    assert sweep["gb_capacity_pct"].dtype == np.float64
    assert not sweep.isna().any().any()
    assert not nodes.isna().any().any()
    assert not edges.isna().any().any()

    # Base N-0 + 6 AC N-1 outages + Great Belt 50% + Great Belt 0% = 9 outage cases.
    outage_cases = sorted(sweep["outage_case"].unique().tolist())
    assert "Base N-0" in outage_cases
    assert "Great Belt 50%" in outage_cases
    assert "Great Belt 0%" in outage_cases
    assert len(outage_cases) == 9

    # Base N-0 covers full [-600..+600 step 100] = 13 float64 setpoints.
    base_pts = sorted(sweep.loc[sweep["outage_case"] == "Base N-0", "hvdc_setpoint_mw"].tolist())
    assert base_pts == [float(x) for x in range(-600, 601, 100)]

    # Great Belt 50% restricted to [-300..+300], 0% strictly 0.0.
    gb50_pts = sweep.loc[sweep["outage_case"] == "Great Belt 50%", "hvdc_setpoint_mw"]
    assert float(gb50_pts.min()) == -300.0 and float(gb50_pts.max()) == 300.0
    gb0_pts = sweep.loc[sweep["outage_case"] == "Great Belt 0%", "hvdc_setpoint_mw"]
    assert list(gb0_pts) == [0.0]

    # 100% Dual-Slack AC PF convergence across every Mode A sweep point.
    assert bool(sweep["ac_pf_converged"].all())
    assert float(sweep["v_min_pu"].min()) >= 0.85
    assert float(sweep["v_max_pu"].max()) <= 1.15
    assert int(sweep["dk1_curtailment_mw"].max()) > 100.0

    # Topology tables cover every (outage_case, hvdc_setpoint_mw) key.
    assert len(nodes) == len(sweep) * 28
    # 15 lines + 5 trafos per island = 40 AC branches + 1 Great Belt composite corridor edge = 41 edges per case.
    assert len(edges) == len(sweep) * 41
    assert set(edges["edge_type"].unique()) == {"line", "transformer", "hvdc"}


def test_direct_dual_slack_ac_audit_rejects_missing_solution(slice_24h: pd.DataFrame, cfg: dict) -> None:
    sub = slice_24h.iloc[:2].copy().reset_index(drop=True)
    n, meta = build_dk_dual_island_network(sub, cfg=cfg, gb_mode="dynamic")
    # Before optimization, generators_t.p is empty -> should raise ValueError loudly.
    with pytest.raises(ValueError, match="dispatch"):
        run_dual_slack_ac_audit(n, cfg=cfg, meta=meta)
