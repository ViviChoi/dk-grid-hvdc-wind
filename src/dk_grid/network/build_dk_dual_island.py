"""Stylized DK1 (Continental) + DK2 (Nordic) Dual-Island AC+HVDC PyPSA network builder.

Hosts the single-source-of-truth ``pandapower.networks.case14()`` -> ``PyPSA`` mapper
(preserving per-unit impedances, IEEE-14 native 60 Hz charging susceptance, transformer
tap ratios/magnetizing admittances, and shunt admittances) so ``smoke_check.py`` and the
production benchmark share identical physics with zero duplication.
"""

from __future__ import annotations

import math
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np
import pandapower.networks as pn
import pandas as pd
import pypsa

from dk_grid.config import REPO_ROOT, load_config, resolve_within_repo

DEFAULT_STORM_WEEK_PATH = REPO_ROOT / "data" / "processed" / "dk_storm_week_2025.parquet"

# Planar, non-overlapping IEEE-14 schematic coordinates for DK1 (left island).
# Great Belt landing bus b3 sits on the eastern edge at (4.5, 1.8); DK2 mirrors around x = 5.5
# so DK2_b3 sits directly across the Storebaelt strait at (6.5, 1.8).
_DK1_BUS_COORDS: dict[int, tuple[float, float]] = {
    0: (0.4, 1.0),
    1: (1.8, 1.0),
    2: (3.1, 0.3),
    3: (4.5, 1.8),
    4: (1.9, 2.2),
    5: (1.5, 3.1),
    6: (3.8, 2.5),
    7: (4.4, 3.4),
    8: (3.1, 2.9),
    9: (2.4, 3.3),
    10: (1.4, 3.8),
    11: (0.5, 3.4),
    12: (2.1, 3.9),
    13: (3.3, 3.9),
}
_MIRROR_AXIS_X = 5.5


@lru_cache(maxsize=1)
def _get_case14_base() -> Any:
    """Load IEEE 14-bus base tables once (read-only across network builds)."""
    return pn.case14()


def _bus_xy(prefix: str, bus_idx: int) -> tuple[float, float]:
    x_left, y = _DK1_BUS_COORDS[bus_idx]
    if prefix == "DK1":
        return (x_left, y)
    if prefix == "DK2":
        return (round(2.0 * _MIRROR_AXIS_X - x_left, 4), y)
    # Fallback layout for smoke/parity temporary prefixes (e.g. "CHK").
    return (float(bus_idx % 5), float(bus_idx // 5))


def _add_pp_trafo_to_pypsa(
    net: pypsa.Network,
    tname: str,
    row: pd.Series,
    bus_names: dict[int, str],
    base_mva: float,
    scale: float,
    trafo_s_nom_base: float,
) -> None:
    """Convert one pandapower ``trafo`` row (pi-model, incl. iron/magnetizing losses) into PyPSA."""
    hb = int(row["hv_bus"])
    lb = int(row["lv_bus"])
    sn_pp = float(row["sn_mva"])
    vk_pu = float(row["vk_percent"]) / 100.0
    vkr_pu = float(row["vkr_percent"]) / 100.0
    x_pp_pu = math.sqrt(max(vk_pu**2 - vkr_pu**2, 0.0))
    # PyPSA divides r, x by s_nom and multiplies g, b by s_nom (on 1 MVA internal base).
    # Preserve exact pu impedance and shunt admittance on base_mva * scale.
    r_pu_100 = vkr_pu * (base_mva / sn_pp) if sn_pp > 0 else 0.0
    x_pu_100 = x_pp_pu * (base_mva / sn_pp) if sn_pp > 0 else 0.0
    pfe_kw = float(row["pfe_kw"]) if pd.notna(row["pfe_kw"]) else 0.0
    i0_pct = float(row["i0_percent"]) if pd.notna(row["i0_percent"]) else 0.0
    s_nom_scaled = trafo_s_nom_base * scale
    ratio_to_base = s_nom_scaled / (base_mva * scale)
    if sn_pp > 0:
        g_pp_pu = (pfe_kw / 1000.0) / sn_pp
        i0_pu = i0_pct / 100.0
        b_mag_sq = max(i0_pu**2 - g_pp_pu**2, 0.0)
        g_pu = g_pp_pu * (sn_pp / base_mva) / ratio_to_base
        b_pu = -math.sqrt(b_mag_sq) * (sn_pp / base_mva) / ratio_to_base
    else:
        g_pu = 0.0
        b_pu = 0.0

    tap_ratio = 1.0
    tap_side_str = "hv"
    if pd.notna(row.get("tap_pos")) and pd.notna(row.get("tap_step_percent")):
        tap_neutral = float(row["tap_neutral"]) if pd.notna(row["tap_neutral"]) else 0.0
        tap_ratio = 1.0 + (float(row["tap_pos"]) - tap_neutral) * (float(row["tap_step_percent"]) / 100.0)
        tap_side_str = str(row.get("tap_side") or "hv")
    shift_deg = float(row["shift_degree"]) if pd.notna(row["shift_degree"]) else 0.0

    net.add(
        "Transformer",
        tname,
        bus0=bus_names[hb],
        bus1=bus_names[lb],
        model="pi",
        r=r_pu_100 * ratio_to_base,
        x=x_pu_100 * ratio_to_base,
        g=g_pu,
        b=b_pu,
        s_nom=s_nom_scaled,
        tap_ratio=tap_ratio,
        tap_side=0 if tap_side_str == "hv" else 1,
        phase_shift=shift_deg,
    )


def _add_case14_island(
    net: pypsa.Network,
    prefix: str,
    scale: float,
    slack_bus_idx: int,
    hv_line_s_nom_base: float,
    lv_line_s_nom_base: float,
    trafo_s_nom_base: float,
    freq_hz: float | None = None,
) -> dict[str, Any]:
    """Add one scaled IEEE 14-bus AC island from ``pandapower.networks.case14()`` into ``net``."""
    base = _get_case14_base()
    base_mva = float(base.sn_mva)
    # Preserve IEEE-14's native frequency (60 Hz) so charging susceptance b_pu matches pandapower identically.
    eff_freq_hz = float(base.f_hz) if freq_hz is None else float(freq_hz)

    bus_names: dict[int, str] = {}
    for idx, row in base.bus.iterrows():
        bi = int(idx)
        bname = f"{prefix}_b{bi}"
        bus_names[bi] = bname
        bx, by = _bus_xy(prefix, bi)
        net.add(
            "Bus",
            bname,
            v_nom=float(row["vn_kv"]),
            carrier="AC",
            x=bx,
            y=by,
        )

    omega = 2.0 * math.pi * eff_freq_hz
    line_names: list[str] = []
    hv_line_names: list[str] = []
    for idx, row in base.line.iterrows():
        if "in_service" in row and not bool(row["in_service"]):
            continue
        fb = int(row["from_bus"])
        tb = int(row["to_bus"])
        vn_kv = float(base.bus.loc[fb, "vn_kv"])
        length = float(row["length_km"])
        parallel = int(row["parallel"]) if pd.notna(row.get("parallel")) else 1
        if parallel <= 0:
            continue
        r_ohm = float(row["r_ohm_per_km"]) * length / (parallel * scale)
        x_ohm = float(row["x_ohm_per_km"]) * length / (parallel * scale)
        b_siemens = omega * float(row["c_nf_per_km"]) * 1e-9 * length * parallel * scale
        g_siemens = float(row["g_us_per_km"]) * 1e-6 * length * parallel * scale
        s_base = hv_line_s_nom_base if vn_kv >= 100.0 else lv_line_s_nom_base
        lname = f"{prefix}_L{int(idx):02d}_{fb}_{tb}"
        line_names.append(lname)
        if vn_kv >= 100.0:
            hv_line_names.append(lname)
        net.add(
            "Line",
            lname,
            bus0=bus_names[fb],
            bus1=bus_names[tb],
            r=r_ohm,
            x=x_ohm,
            b=b_siemens,
            g=g_siemens,
            s_nom=s_base * scale * parallel,
        )

    trafo_names: list[str] = []
    for idx, row in base.trafo.iterrows():
        if "in_service" in row and not bool(row["in_service"]):
            continue
        hb = int(row["hv_bus"])
        lb = int(row["lv_bus"])
        tname = f"{prefix}_T{int(idx):02d}_{hb}_{lb}"
        trafo_names.append(tname)
        _add_pp_trafo_to_pypsa(
            net,
            tname=tname,
            row=row,
            bus_names=bus_names,
            base_mva=base_mva,
            scale=scale,
            trafo_s_nom_base=trafo_s_nom_base,
        )

    for idx, row in base.shunt.iterrows():
        if "in_service" in row and not bool(row["in_service"]):
            continue
        sbus = int(row["bus"])
        vn_kv = float(base.bus.loc[sbus, "vn_kv"])
        step = float(row["step"])
        # In pandapower shunt: q_mvar < 0 means capacitive injection (b > 0 in PyPSA).
        # g, b = MVAr * scale / vn_kv^2, yielding Siemens on PyPSA's 1 MVA internal base.
        v_sq = vn_kv**2
        net.add(
            "ShuntImpedance",
            f"{prefix}_SH{int(idx)}",
            bus=bus_names[sbus],
            g=float(row["p_mw"]) * step * scale / v_sq,
            b=-float(row["q_mvar"]) * step * scale / v_sq,
        )

    load_names: list[str] = []
    for idx, row in base.load.iterrows():
        if "in_service" in row and not bool(row["in_service"]):
            continue
        lbus = int(row["bus"])
        scaling = float(row["scaling"]) if pd.notna(row.get("scaling")) else 1.0
        ld_name = f"{prefix}_LD{int(idx):02d}"
        load_names.append(ld_name)
        net.add(
            "Load",
            ld_name,
            bus=bus_names[lbus],
            p_set=float(row["p_mw"]) * scaling * scale,
            q_set=float(row["q_mvar"]) * scaling * scale,
        )

    # Slack generator (p_min_pu=0.0 matches case14.ext_grid.min_p_mw and prevents paid-sink distortion).
    eg = base.ext_grid.iloc[0]
    eg_bus = int(eg["bus"])
    if eg_bus != slack_bus_idx:
        raise ValueError(f"Expected slack at bus {slack_bus_idx}, got {eg_bus}")
    slack_name = f"{prefix}_G_SLACK"
    net.add(
        "Generator",
        slack_name,
        bus=bus_names[eg_bus],
        control="Slack",
        p_nom=max(float(eg["max_p_mw"]), 350.0) * scale,
        p_min_pu=0.0,
        p_max_pu=1.0,
        marginal_cost=120.0 if prefix == "DK2" else 90.0,
        carrier="thermal",
    )
    net.buses.loc[bus_names[eg_bus], "v_mag_pu_set"] = float(eg["vm_pu"])

    # PV thermal/peaking generators (from case14 gen table)
    pv_gen_names: list[str] = []
    for idx, row in base.gen.iterrows():
        if "in_service" in row and not bool(row["in_service"]):
            continue
        gbus = int(row["bus"])
        scaling = float(row["scaling"]) if pd.notna(row.get("scaling")) else 1.0
        gname = f"{prefix}_G_PV{int(idx)}"
        pv_gen_names.append(gname)
        net.add(
            "Generator",
            gname,
            bus=bus_names[gbus],
            control="PV",
            p_nom=max(float(row["max_p_mw"]) * scaling, 100.0) * scale,
            p_min_pu=0.0,
            p_max_pu=1.0,
            marginal_cost=(105.0 if prefix == "DK2" else 75.0) + float(idx) * 2.0,
            carrier="thermal",
        )
        net.buses.loc[bus_names[gbus], "v_mag_pu_set"] = float(row["vm_pu"])

    return {
        "prefix": prefix,
        "buses": bus_names,
        "lines": line_names,
        "hv_lines": hv_line_names,
        "trafos": trafo_names,
        "loads": load_names,
        "slack_gen": slack_name,
        "pv_gens": pv_gen_names,
        "f_hz_used": eff_freq_hz,
    }


def load_storm_week(path: str | Path | None = None) -> pd.DataFrame:
    """Load the cleaned 168-hour 2025 Energinet storm week Parquet from inside ``REPO_ROOT``."""
    target = resolve_within_repo(path) if path is not None else DEFAULT_STORM_WEEK_PATH
    df = pd.read_parquet(target)
    if df.empty or int(df.isna().sum().sum()) != 0:
        raise ValueError(f"Storm week parquet invalid (rows={len(df)}, nulls={int(df.isna().sum().sum())})")
    return df.sort_values("timestamp_dk").reset_index(drop=True)


def assert_dual_island_topology(net: pypsa.Network) -> dict[str, Any]:
    """Enforce strictly 2 asynchronous AC sub-networks, 1 Slack each, and 0 cross-island AC branches."""
    net.determine_network_topology()
    n_sub = len(net.sub_networks)
    if n_sub != 2:
        raise ValueError(f"Expected strictly 2 asynchronous AC sub-networks, got {n_sub}")

    slack_counts: dict[str, int] = {}
    for sn_id in net.sub_networks.index:
        sn_buses = set(net.buses.index[net.buses["sub_network"] == sn_id])
        slacks = net.generators[(net.generators["bus"].isin(sn_buses)) & (net.generators["control"] == "Slack")]
        slack_counts[str(sn_id)] = int(len(slacks))
        if len(slacks) != 1:
            raise ValueError(f"Sub-network {sn_id} has {len(slacks)} Slack generators (expected 1)")
        if float(slacks["p_min_pu"].min()) < 0.0:
            raise ValueError(f"Slack generator on sub-network {sn_id} has negative p_min_pu")

    cross_count = 0
    for comp_name, df in [("Line", net.lines), ("Transformer", net.transformers)]:
        b0_dk1 = df["bus0"].str.startswith("DK1_")
        b1_dk1 = df["bus1"].str.startswith("DK1_")
        cross = df[b0_dk1 != b1_dk1]
        cross_count += int(len(cross))
        if len(cross) > 0:
            raise ValueError(f"Illegal cross-island {comp_name}s detected: {list(cross.index)}")

    return {
        "num_sub_networks": n_sub,
        "slack_counts": slack_counts,
        "cross_island_ac_branches": cross_count,
    }


def _apply_island_profiles(
    net: pypsa.Network,
    df: pd.DataFrame,
    snaps: pd.DatetimeIndex,
    prefix: str,
    ld_col: str,
    da_col: str,
    imb_col: str,
    scale: float,
    opt_cfg: dict[str, Any],
) -> tuple[list[str], str]:
    base = _get_case14_base()
    total_base_p = float(base.load["p_mw"].sum())
    total_ld = pd.Series(df[ld_col].to_numpy(dtype=float), index=snaps)
    voll = float(opt_cfg["voll_eur_per_mwh"])
    ls_names: list[str] = []

    for idx, row in base.load.iterrows():
        lbus = int(row["bus"])
        base_p = float(row["p_mw"])
        base_q = float(row["q_mvar"])
        share = base_p / total_base_p
        p_s = total_ld * share
        q_s = p_s * (base_q / base_p)
        net.loads_t.p_set[f"{prefix}_LD{int(idx):02d}"] = p_s
        net.loads_t.q_set[f"{prefix}_LD{int(idx):02d}"] = q_s

        ls_name = f"{prefix}_LS{int(idx):02d}"
        ls_names.append(ls_name)
        net.add(
            "Generator",
            ls_name,
            bus=f"{prefix}_b{lbus}",
            carrier="load_shedding",
            control="PQ",
            p_nom=max(float(p_s.max()) * 1.05, 1.0),
            p_min_pu=0.0,
            p_max_pu=1.0,
            marginal_cost=voll,
        )

    da_pos = np.maximum(df[da_col].to_numpy(dtype=float), 0.0)
    imb_raw = df[imb_col].to_numpy(dtype=float)
    slack_min = float(opt_cfg["slack_min_cost_eur_mwh"])
    slack_max = float(opt_cfg["slack_max_cost_eur_mwh"])
    slack_spread = float(opt_cfg["slack_da_spread_eur_mwh"])
    slack_cost = np.maximum(np.clip(imb_raw, slack_min, slack_max), da_pos + slack_spread)

    slack_name = f"{prefix}_G_SLACK"
    net.generators.loc[slack_name, "p_nom"] = 450.0 * scale
    net.generators.loc[slack_name, "carrier"] = "balancing"
    net.generators_t.marginal_cost[slack_name] = pd.Series(slack_cost, index=snaps)

    # Preserve scaled case14 PV capacities (140/100/100/100 * scale) and anchor positive merit order to 2025 DA.
    offsets_key = "da_merit_offsets_dk1" if prefix == "DK1" else "da_merit_offsets_dk2"
    offsets = [float(x) for x in opt_cfg[offsets_key]]
    pv_caps = [140.0 * scale, 100.0 * scale, 100.0 * scale, 100.0 * scale]
    for i in range(4):
        gname = f"{prefix}_G_PV{i}"
        net.generators.loc[gname, "p_nom"] = pv_caps[i]
        net.generators_t.marginal_cost[gname] = pd.Series(da_pos + offsets[i], index=snaps)

    return ls_names, slack_name


def build_dk_dual_island_network(
    storm_df: pd.DataFrame,
    cfg: dict[str, Any] | None = None,
    *,
    gb_mode: str = "dynamic",
    gb_capacity_mw: float | None = None,
    fixed_gb_setpoint_mw: float | None = None,
    add_bess: bool = False,
    bess_c_deg_eur_mwh: float = 20.0,
    outage_line_override: str | None = None,
) -> tuple[pypsa.Network, dict[str, Any]]:
    """Assemble the DK1 + DK2 dual-island AC+HVDC ``pypsa.Network`` driven by 2025 Energinet data.

    Parameters
    ----------
    gb_mode:
        - ``"dynamic"``: co-optimize bidirectional Great Belt flow within ``[-gb_capacity_mw, +gb_capacity_mw]``.
        - ``"rigid_historical"``: lock Great Belt links to real 2025 Energinet ``gb_flow_mw`` (clamped to capacity).
        - ``"fixed_setpoint"``: lock Great Belt links to ``fixed_gb_setpoint_mw`` (``+ = DK1 -> DK2``).
    """
    if gb_mode not in ("dynamic", "rigid_historical", "fixed_setpoint"):
        raise ValueError(f"Unsupported gb_mode: {gb_mode!r}")
    if bess_c_deg_eur_mwh < 0.0:
        raise ValueError(f"bess_c_deg_eur_mwh must be >= 0, got {bess_c_deg_eur_mwh}")

    config = cfg or load_config()
    net_cfg = config["network"]
    gb_cfg = config["great_belt_hvdc"]
    bess_cfg = config["bess"]
    opt_cfg = config["optimization"]

    df = storm_df.reset_index(drop=True)
    snaps = pd.DatetimeIndex(df["timestamp_dk"])

    n = pypsa.Network()
    n.set_snapshots(snaps)
    n.add("Carrier", ["AC", "thermal", "balancing", "wind", "HVDC", "BESS", "load_shedding"])

    hv_base = float(net_cfg["hv_line_s_nom_base_mva"])
    lv_base = float(net_cfg["lv_line_s_nom_base_mva"])
    tr_base = float(net_cfg["trafo_s_nom_base_mva"])
    dk1_scale = float(net_cfg["dk1_scale"])
    dk2_scale = float(net_cfg["dk2_scale"])

    dk1_info = _add_case14_island(
        n,
        prefix="DK1",
        scale=dk1_scale,
        slack_bus_idx=int(net_cfg["dk1_slack_bus_idx"]),
        hv_line_s_nom_base=hv_base,
        lv_line_s_nom_base=lv_base,
        trafo_s_nom_base=tr_base,
    )
    dk2_info = _add_case14_island(
        n,
        prefix="DK2",
        scale=dk2_scale,
        slack_bus_idx=int(net_cfg["dk2_slack_bus_idx"]),
        hv_line_s_nom_base=hv_base,
        lv_line_s_nom_base=lv_base,
        trafo_s_nom_base=tr_base,
    )

    dk1_ls, _ = _apply_island_profiles(
        n, df, snaps, "DK1", "dk1_load_mw", "dk1_price_da_eur_mwh", "dk1_imbalance_eur_mwh", dk1_scale, opt_cfg
    )
    dk2_ls, _ = _apply_island_profiles(
        n, df, snaps, "DK2", "dk2_load_mw", "dk2_price_da_eur_mwh", "dk2_imbalance_eur_mwh", dk2_scale, opt_cfg
    )

    # Distribute real 2025 offshore/onshore wind across Jutland (DK1 b1/b2/b4) and Zealand/Baltic (DK2 b1/b2/b4)
    # with marginal_cost = 0.0 EUR/MWh so LP stays non-negative and zero-wear BESS never burns phantom power.
    dk1_off = df["dk1_offshore_wind_mw"].to_numpy(dtype=float)
    dk1_on = df["dk1_onshore_wind_mw"].to_numpy(dtype=float)
    dk2_off = df["dk2_offshore_wind_mw"].to_numpy(dtype=float)
    dk2_on = df["dk2_onshore_wind_mw"].to_numpy(dtype=float)

    wind_specs: list[tuple[str, str, np.ndarray]] = [
        ("DK1_WIND_OFFSHORE_HORNS", "DK1_b2", dk1_off * 0.60),
        ("DK1_WIND_OFFSHORE_NORTH", "DK1_b1", dk1_off * 0.40),
        ("DK1_WIND_ONSHORE_WEST", "DK1_b1", dk1_on * 0.55),
        ("DK1_WIND_ONSHORE_NORTH", "DK1_b4", dk1_on * 0.45),
        ("DK2_WIND_OFFSHORE_BALTIC", "DK2_b2", dk2_off * 0.65),
        ("DK2_WIND_OFFSHORE_KATTEGAT", "DK2_b4", dk2_off * 0.35),
        ("DK2_WIND_ONSHORE_ZEALAND", "DK2_b1", dk2_on),
    ]
    wind_names: list[str] = []
    for wname, bus, arr in wind_specs:
        p_nom = max(float(np.max(arr)), 1.0)
        wind_names.append(wname)
        n.add(
            "Generator",
            wname,
            bus=bus,
            carrier="wind",
            control="PQ",
            p_nom=p_nom,
            p_min_pu=0.0,
            p_max_pu=pd.Series(np.clip(arr / p_nom, 0.0, 1.0), index=snaps),
            marginal_cost=0.0,
        )

    # Bridge asynchronous islands exclusively with paired unidirectional lossy HVDC Links.
    nominal_p_nom = float(gb_cfg["p_nom_mw"])
    eff_cap = nominal_p_nom if gb_capacity_mw is None else float(gb_capacity_mw)
    if eff_cap < 0.0:
        raise ValueError(f"gb_capacity_mw must be >= 0, got {eff_cap}")
    link_p_nom = max(nominal_p_nom, eff_cap)
    eff = float(gb_cfg["efficiency"])
    wheeling = float(gb_cfg["wheeling_cost_eur_per_mwh"])
    fwd = str(gb_cfg["forward_link"])
    rev = str(gb_cfg["reverse_link"])
    dk1_gb_bus = f"DK1_b{int(net_cfg['dk1_gb_bus_idx'])}"
    dk2_gb_bus = f"DK2_b{int(net_cfg['dk2_gb_bus_idx'])}"

    cap_pu = eff_cap / link_p_nom if link_p_nom > 0.0 else 0.0
    if gb_mode == "dynamic":
        fwd_min = np.zeros(len(snaps), dtype=float)
        fwd_max = np.full(len(snaps), cap_pu, dtype=float)
        rev_min = np.zeros(len(snaps), dtype=float)
        rev_max = np.full(len(snaps), cap_pu, dtype=float)
    elif gb_mode == "rigid_historical":
        gb_hist = df["gb_flow_mw"].to_numpy(dtype=float)
        fwd_val = np.clip(gb_hist, 0.0, eff_cap) / link_p_nom
        rev_val = np.clip(-gb_hist, 0.0, eff_cap) / link_p_nom
        fwd_min = fwd_max = fwd_val
        rev_min = rev_max = rev_val
    else:
        if fixed_gb_setpoint_mw is None:
            raise ValueError("fixed_gb_setpoint_mw required when gb_mode == 'fixed_setpoint'")
        sp = float(fixed_gb_setpoint_mw)
        if abs(sp) > eff_cap + 1e-9:
            raise ValueError(f"fixed_gb_setpoint_mw={sp} exceeds gb_capacity_mw={eff_cap}")
        fwd_val = np.full(len(snaps), max(sp, 0.0) / link_p_nom, dtype=float)
        rev_val = np.full(len(snaps), max(-sp, 0.0) / link_p_nom, dtype=float)
        fwd_min = fwd_max = fwd_val
        rev_min = rev_max = rev_val

    n.add(
        "Link",
        fwd,
        bus0=dk1_gb_bus,
        bus1=dk2_gb_bus,
        carrier="HVDC",
        p_nom=link_p_nom,
        p_min_pu=pd.Series(fwd_min, index=snaps),
        p_max_pu=pd.Series(fwd_max, index=snaps),
        efficiency=eff,
        marginal_cost=wheeling,
    )
    n.add(
        "Link",
        rev,
        bus0=dk2_gb_bus,
        bus1=dk1_gb_bus,
        carrier="HVDC",
        p_nom=link_p_nom,
        p_min_pu=pd.Series(rev_min, index=snaps),
        p_max_pu=pd.Series(rev_max, index=snaps),
        efficiency=eff,
        marginal_cost=wheeling,
    )

    bess_names: list[str] = []
    if add_bess:
        rte = float(bess_cfg["round_trip_efficiency"])
        eta_one_way = math.sqrt(rte)
        cyclic = bool(bess_cfg["cyclic_state_of_charge"]) and len(snaps) > 1
        dk1_p = float(bess_cfg["dk1_power_mw"])
        dk1_e = float(bess_cfg["dk1_energy_mwh"])
        dk2_p = float(bess_cfg["dk2_power_mw"])
        dk2_e = float(bess_cfg["dk2_energy_mwh"])
        for su_name, bus, p_mw, e_mwh in [
            ("DK1_BESS", dk1_gb_bus, dk1_p, dk1_e),
            ("DK2_BESS", dk2_gb_bus, dk2_p, dk2_e),
        ]:
            bess_names.append(su_name)
            n.add(
                "StorageUnit",
                su_name,
                bus=bus,
                carrier="BESS",
                p_nom=p_mw,
                max_hours=e_mwh / p_mw,
                efficiency_store=eta_one_way,
                efficiency_dispatch=eta_one_way,
                cyclic_state_of_charge=cyclic,
                state_of_charge_initial=0.5 * e_mwh if not cyclic else 0.0,
                marginal_cost=float(bess_c_deg_eur_mwh),
            )

    # Top-6 critical HV N-1 transmission lines (3 DK1 + 3 DK2) from config.yaml.
    outage_indices = [int(i) for i in net_cfg.get("outage_hv_line_indices", [2, 3, 5])]
    outage_lines = [dk1_info["hv_lines"][i] for i in outage_indices] + [
        dk2_info["hv_lines"][i] for i in outage_indices
    ]

    # Store intact geometry for Mode A rendering before removing any single outaged line.
    if outage_line_override is not None:
        if outage_line_override not in n.lines.index:
            raise ValueError(f"Unknown outage line {outage_line_override!r}")
        n.remove("Line", outage_line_override)

    topo_info = assert_dual_island_topology(n)

    meta: dict[str, Any] = {
        "dk1": dk1_info,
        "dk2": dk2_info,
        "topology": topo_info,
        "forward_link": fwd,
        "reverse_link": rev,
        "gb_link_p_nom_mw": link_p_nom,
        "gb_capacity_mw": eff_cap,
        "gb_nominal_mw": nominal_p_nom,
        "gb_efficiency": eff,
        "gb_wheeling_cost": wheeling,
        "gb_mode": gb_mode,
        "dk1_gb_bus": dk1_gb_bus,
        "dk2_gb_bus": dk2_gb_bus,
        "wind_gens": wind_names,
        "dk1_wind_gens": [w for w in wind_names if w.startswith("DK1_")],
        "dk2_wind_gens": [w for w in wind_names if w.startswith("DK2_")],
        "load_shedding_gens": dk1_ls + dk2_ls,
        "bess_units": bess_names,
        "bess_c_deg_eur_mwh": float(bess_c_deg_eur_mwh) if add_bess else 0.0,
        "outage_lines": outage_lines,
        "outage_line_override": outage_line_override,
    }
    return n, meta
