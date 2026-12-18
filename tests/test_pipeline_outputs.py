"""Task 4 verification tests for pipeline Parquets, kpis_summary.json, H1-H4 & path hygiene."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any
from unittest.mock import patch

import numpy as np
import pandas as pd
import pytest

from dk_grid.config import REPO_ROOT
from dk_grid.pipeline import MAX_TOTAL_PROCESSED_BYTES, _atomic_write_json, run_full_pipeline

PROC_DIR = REPO_ROOT / "data" / "processed"
EXPECTED_PARQUETS: dict[str, int] = {
    "dk_year_2025_hourly.parquet": 8760,
    "dk_storm_week_2025.parquet": 168,
    "scenario_summary.parquet": 8,
    "hourly_dispatch_168h.parquet": 1344,
    "great_belt_contingency.parquet": 6,
    "ac_physics_audit_168h.parquet": 1344,
    "ac_bus_voltage_summary.parquet": 224,
    "mode_a_hvdc_valve_sweep.parquet": 99,
    "mode_a_topology_nodes.parquet": 2772,
    "mode_a_topology_edges.parquet": 4059,
    "hypotheses_verdicts.parquet": 4,
}


@pytest.fixture(scope="module")
def kpis() -> dict[str, Any]:
    path = PROC_DIR / "kpis_summary.json"
    assert path.is_file(), "kpis_summary.json missing"
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def test_processed_artifacts_exist_zero_nans_and_size_budget(kpis: dict[str, Any]) -> None:
    expected_all = sorted(list(EXPECTED_PARQUETS.keys()) + ["kpis_summary.json"])
    actual_files = sorted(
        p.name for p in PROC_DIR.iterdir() if p.is_file() and not p.name.startswith(".")
    )
    assert actual_files == expected_all

    total_bytes = 0
    for fname, expected_rows in EXPECTED_PARQUETS.items():
        path = PROC_DIR / fname
        assert path.is_file(), f"Missing {fname}"
        total_bytes += int(path.stat().st_size)
        df = pd.read_parquet(path)
        assert len(df) == expected_rows, f"{fname}: expected {expected_rows} rows, got {len(df)}"
        null_count = int(df.isna().sum().sum())
        assert null_count == 0, f"{fname}: found {null_count} NaN values"

    total_bytes += int((PROC_DIR / "kpis_summary.json").stat().st_size)
    assert total_bytes < MAX_TOTAL_PROCESSED_BYTES, f"data/processed/ exceeds 10 MiB: {total_bytes}"

    # Fixed-point byte-exact artifact_sizes_bytes including kpis_summary.json itself.
    recorded = kpis["artifact_sizes_bytes"]
    assert sorted(recorded.keys()) == expected_all
    for fname in expected_all:
        disk_size = int((PROC_DIR / fname).stat().st_size)
        assert recorded[fname] == disk_size, f"{fname}: JSON={recorded[fname]} != disk={disk_size}"
    assert kpis["total_processed_bytes"] == sum(recorded.values()) == total_bytes
    assert kpis["metadata"]["data_rebuilt_from_eds"] is False


def test_float64_filter_keys_and_contingency_schema() -> None:
    cont = pd.read_parquet(PROC_DIR / "great_belt_contingency.parquet")
    assert cont["gb_capacity_mw"].dtype == np.float64
    assert sorted(cont["gb_capacity_mw"].unique().tolist()) == [0.0, 300.0, 600.0]
    assert set(cont["bess_enabled"].unique().tolist()) == {False, True}
    for col in (
        "cost_delta_vs_600_eur",
        "cost_delta_pct",
        "curtailment_delta_vs_600_mwh",
        "curtailment_delta_pct",
        "bess_cost_saving_eur",
        "bess_shock_buffering_pct",
        "dk1_curtailment_mwh",
        "dk2_curtailment_mwh",
        "dk1_thermal_mwh",
        "dk2_thermal_mwh",
        "dk1_peaking_mwh",
        "dk2_peaking_mwh",
    ):
        assert col in cont.columns
    assert float(cont["dk1_thermal_mwh"].min()) > 0.0
    assert float(cont["dk2_thermal_mwh"].min()) > 0.0
    assert bool((cont.loc[~cont["bess_enabled"], "bess_shock_buffering_pct"] == 0.0).all())
    assert float(cont.loc[(cont["gb_capacity_mw"] == 0.0) & (cont["bess_enabled"]), "bess_shock_buffering_pct"].iloc[0]) > 10.0

    for fname in (
        "mode_a_hvdc_valve_sweep.parquet",
        "mode_a_topology_nodes.parquet",
        "mode_a_topology_edges.parquet",
    ):
        df = pd.read_parquet(PROC_DIR / fname)
        assert df["hvdc_setpoint_mw"].dtype == np.float64, f"{fname}: hvdc_setpoint_mw not float64"
        assert df["gb_capacity_pct"].dtype == np.float64, f"{fname}: gb_capacity_pct not float64"


def test_monotonicity_physics_convergence_and_hourly_parity(kpis: dict[str, Any]) -> None:
    summary = pd.read_parquet(PROC_DIR / "scenario_summary.parquet").set_index("scenario_id")
    hourly = pd.read_parquet(PROC_DIR / "hourly_dispatch_168h.parquet")
    audit = pd.read_parquet(PROC_DIR / "ac_physics_audit_168h.parquet")
    volt = pd.read_parquet(PROC_DIR / "ac_bus_voltage_summary.parquet")
    sweep = pd.read_parquet(PROC_DIR / "mode_a_hvdc_valve_sweep.parquet")

    eps = 1e-2
    assert summary.loc["s3b_dynamic_hvdc_bess_deg0", "total_cost_eur"] <= (
        summary.loc["s3a_dynamic_hvdc_bess_deg20", "total_cost_eur"] + eps
    )
    assert summary.loc["s3a_dynamic_hvdc_bess_deg20", "total_cost_eur"] <= (
        summary.loc["s2_dynamic_hvdc_valve", "total_cost_eur"] + eps
    )
    assert summary.loc["s2_dynamic_hvdc_valve", "total_cost_eur"] <= (
        summary.loc["s1_rigid_hvdc_baseline", "total_cost_eur"] + eps
    )
    assert summary.loc["s4_gb0_no_bess", "total_cost_eur"] >= (
        summary.loc["s4_gb300_no_bess", "total_cost_eur"] - eps
    )
    assert summary.loc["s4_gb300_no_bess", "total_cost_eur"] >= (
        summary.loc["s2_dynamic_hvdc_valve", "total_cost_eur"] - eps
    )
    assert summary.loc["s4_gb300_bess_deg20", "total_cost_eur"] <= (
        summary.loc["s4_gb300_no_bess", "total_cost_eur"] + eps
    )
    assert summary.loc["s4_gb0_bess_deg20", "total_cost_eur"] <= (
        summary.loc["s4_gb0_no_bess", "total_cost_eur"] + eps
    )

    # Zero load shedding, zero loop flow, zero cyclic SOC drift, 100% AC convergence.
    assert float(summary["load_shedding_mwh"].abs().max()) == pytest.approx(0.0, abs=1e-6)
    assert float(summary["gb_max_simultaneous_mw"].max()) < 1e-4
    assert float(summary["bess_max_simultaneous_mw"].max()) < 1e-4
    assert float(summary["bess_cyclic_soc_err_mwh"].max()) < 1e-4
    assert bool((summary["ac_pf_converged_rate"] == 1.0).all())
    assert bool(audit["ac_pf_converged"].all())
    assert bool(sweep["ac_pf_converged"].all())

    # Exact hourly-to-summary sum parity across cost, curtailment, BESS, HVDC & available wind.
    for sid, row in summary.iterrows():
        sub = hourly.loc[hourly["scenario_id"] == sid]
        assert len(sub) == 168
        assert float(sub["hourly_system_cost_eur"].sum()) == pytest.approx(
            float(row["total_cost_eur"]), rel=0.0, abs=1e-2
        )
        curt_sum = float(sub["dk1_wind_curtail_mw"].sum() + sub["dk2_wind_curtail_mw"].sum())
        assert curt_sum == pytest.approx(float(row["total_curtailment_mwh"]), rel=1e-9, abs=1e-6)
        bess_dis_sum = float(sub["dk1_bess_discharge_mw"].sum() + sub["dk2_bess_discharge_mw"].sum())
        assert bess_dis_sum == pytest.approx(float(row["total_bess_discharge_mwh"]), rel=1e-9, abs=1e-6)
        bess_ch_sum = float(sub["dk1_bess_charge_mw"].sum() + sub["dk2_bess_charge_mw"].sum())
        assert bess_ch_sum == pytest.approx(float(row["total_bess_charge_mwh"]), rel=1e-9, abs=1e-6)
        assert float(sub["gb_net_flow_mw"].abs().sum()) == pytest.approx(
            float(row["gb_throughput_mwh"]), rel=1e-9, abs=1e-6
        )
        assert float(sub["dk1_wind_avail_mw"].sum()) == pytest.approx(
            float(row["dk1_wind_avail_mwh"]), rel=1e-9, abs=1e-6
        )
        assert float(sub["dk2_wind_avail_mw"].sum()) == pytest.approx(
            float(row["dk2_wind_avail_mwh"]), rel=1e-9, abs=1e-6
        )
        assert float(sub["gb_loss_mw"].sum()) == pytest.approx(
            float(row["gb_loss_mwh"]), rel=1e-9, abs=1e-6
        )

    # Disaggregated AC bus voltage summary covers 28 buses x 8 scenarios with exact totals.
    expected_v_cols = {
        "scenario",
        "bus",
        "island",
        "bus_type",
        "v_nom_kv",
        "v_min_pu",
        "v_mean_pu",
        "v_max_pu",
        "overvoltage_hours_gt_105",
        "undervoltage_hours_lt_095",
    }
    assert expected_v_cols.issubset(set(volt.columns))
    assert set(volt["bus_type"].unique()) == {"Slack", "PV", "PQ"}
    assert int(volt["overvoltage_hours_gt_105"].sum()) == int(
        kpis["h4_ac_audit"]["total_overvoltage_bus_hours_all"]
    )
    h4 = kpis["h4_ac_audit"]
    assert h4["total_overvoltage_bus_hours_hv_pq"] == 0
    assert h4["total_overvoltage_bus_hours_hv_pv"] == 0
    assert h4["total_overvoltage_bus_hours_hv_slack"] == 2688
    assert (
        h4["total_overvoltage_bus_hours_hv_slack"]
        + h4["total_overvoltage_bus_hours_hv_pv"]
        + h4["total_overvoltage_bus_hours_hv_pq"]
        + h4["total_overvoltage_bus_hours_lv_pv"]
        + h4["total_overvoltage_bus_hours_lv_pq"]
        == h4["total_overvoltage_bus_hours_all"]
    )


def test_hypotheses_and_extreme_days_schema(kpis: dict[str, Any]) -> None:
    hyp_df = pd.read_parquet(PROC_DIR / "hypotheses_verdicts.parquet")
    assert len(hyp_df) == 4
    assert hyp_df["hypothesis_id"].tolist() == ["H1", "H2", "H3", "H4"]
    valid_verdicts = {"PASS", "FAIL", "MIXED"}
    assert set(hyp_df["verdict"].unique()).issubset(valid_verdicts)
    for col in ("title", "verdict", "primary_metric", "quantitative_evidence", "summary", "caveat"):
        assert col in hyp_df.columns
        assert bool((hyp_df[col].astype(str).str.len() > 0).all())
    assert kpis["hypotheses"] == hyp_df.to_dict(orient="records")
    h4_row = hyp_df.loc[hyp_df["hypothesis_id"] == "H4"].iloc[0]
    assert "~30%" not in str(h4_row["summary"])
    assert "37.91%" in str(h4_row["summary"])

    days = kpis["extreme_days"]
    assert len(days) == 3
    dates = [d["date"] for d in days]
    assert len(set(dates)) == 3
    for d in days:
        assert "2025-06-23" <= d["date"] <= "2025-06-29"
        assert "s3a_bess_charge_mwh" in d
        assert "curtailment_saved_bess_mwh" in d

    # Mode A degeneracy note accurately reflects real LP-basis reversal diagnostics.
    note = kpis["metadata"]["mode_a_degeneracy_note"].lower()
    assert "lp bases" in note or "lp basis" in note
    assert "pivot" in note
    assert kpis["mode_a_summary"]["base_n0_dk1_basis_reversals_gt_10pp"] >= 1


def test_atomic_write_json_rejects_escape_and_symlink(tmp_path: Path) -> None:
    allowed = REPO_ROOT / "data" / "processed"
    with pytest.raises(ValueError, match="outside"):
        _atomic_write_json({"ok": True}, tmp_path / "escape.json", allowed)

    link_path = allowed / ".tmp_test_symlink_check.json"
    real_target = tmp_path / "real.json"
    real_target.write_text("{}", encoding="utf-8")
    try:
        link_path.symlink_to(real_target)
        with pytest.raises(ValueError, match="symlink"):
            _atomic_write_json({"ok": True}, link_path, allowed)
    finally:
        link_path.unlink(missing_ok=True)


def test_zero_local_user_home_paths_in_tracked_deliverables() -> None:
    forbidden = "/Users" + "/"
    targets: list[Path] = [
        PROC_DIR / "kpis_summary.json",
        REPO_ROOT / "config.yaml",
        REPO_ROOT / "Makefile",
        REPO_ROOT / "docs" / "DEVIATIONS.md",
        REPO_ROOT / "docs" / "REFERENCES.md",
    ]
    prompt_file = REPO_ROOT / "PROMPT_CLAUDE_CODE_ZH.md"
    if prompt_file.is_file():
        targets.append(prompt_file)
    targets.extend(sorted((REPO_ROOT / "reports").glob("phase_*.md")))
    targets.extend(sorted((REPO_ROOT / "src").rglob("*.py")))

    leaks: list[str] = []
    for path in targets:
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        if forbidden in text:
            leaks.append(str(path.relative_to(REPO_ROOT)))
    assert leaks == [], f"Found hardcoded local home paths in: {leaks}"


def test_run_full_pipeline_forwards_processed_dir() -> None:
    target = REPO_ROOT / ".tmp_test_proc_forward"
    captured: dict[str, Any] = {}

    class _StopAfterData(RuntimeError):
        pass

    def _fake_run_data_pipeline(*, refresh: bool = False, processed_dir: Path | None = None) -> dict[str, Any]:
        captured["refresh"] = refresh
        captured["processed_dir"] = processed_dir
        raise _StopAfterData

    try:
        with patch("dk_grid.pipeline.run_data_pipeline", side_effect=_fake_run_data_pipeline):
            with pytest.raises(_StopAfterData):
                run_full_pipeline(rebuild_data=True, processed_dir=target)
    finally:
        shutil.rmtree(target, ignore_errors=True)

    assert captured["refresh"] is True
    assert captured["processed_dir"] == target.resolve()
