"""Hardened Energi Data Service probe and PyPSA dual-island HVDC + Dual-Slack AC smoke check."""

from __future__ import annotations

import argparse
import json
import math
import re
import time
import warnings
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import numpy as np
import pandapower as pp
import pandapower.networks as pn
import pandas as pd
import pypsa
import requests
import yaml

from dk_grid.config import REPO_ROOT, load_config, resolve_within_repo

ALLOWED_EDS_HOSTS: frozenset[str] = frozenset({"api.energidataservice.dk"})
MAX_RETRY_AFTER_SECONDS: int = 360
DATASET_NAME_RE: re.Pattern[str] = re.compile(r"[A-Za-z0-9_-]+")
ASCII_DIGITS_RE: re.Pattern[str] = re.compile(r"[0-9]+")

_EXCHANGE_KEYWORDS: tuple[str, ...] = (
    "transmission",
    "exchange",
    "foreign",
    "great",
    "belt",
    "storebaelt",
    "storebælt",
    "interconnect",
    "balance",
    "flow",
    "dk1",
    "dk2",
    "link",
    "border",
)


def validate_eds_base_url(
    base_url: str,
    allowed_hosts: frozenset[str] = ALLOWED_EDS_HOSTS,
) -> str:
    """Validate Energi Data Service base URL against strict HTTPS + closed host allowlist."""
    if not allowed_hosts or not set(allowed_hosts).issubset(ALLOWED_EDS_HOSTS):
        raise ValueError(
            f"allowed_hosts must be a non-empty subset of {sorted(ALLOWED_EDS_HOSTS)}, got {sorted(allowed_hosts)}"
        )
    if not isinstance(base_url, str) or not base_url.strip():
        raise ValueError("EDS base_url must be a non-empty string")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in base_url):
        raise ValueError("Control characters in base_url are disallowed")
    parsed = urlparse(base_url.strip())
    if parsed.scheme != "https":
        raise ValueError(f"Disallowed URL scheme {parsed.scheme!r}; only https is permitted")
    if "@" in parsed.netloc or parsed.username or parsed.password:
        raise ValueError("Embedded credentials or '@' in base_url are disallowed")
    if parsed.hostname not in allowed_hosts:
        raise ValueError(f"Disallowed host {parsed.hostname!r}; expected one of {sorted(allowed_hosts)}")
    if parsed.port not in (None, 443):
        raise ValueError(f"Disallowed port {parsed.port!r}; only 443 is permitted")
    if parsed.params or parsed.query or parsed.fragment:
        raise ValueError("params, query, and fragment are disallowed in base_url")
    if parsed.path not in ("", "/"):
        raise ValueError(f"Unexpected path {parsed.path!r} in base_url")
    return f"https://{parsed.hostname}"


def validate_dataset_name(dataset_name: str) -> str:
    """Validate EDS dataset identifier strictly against ``[A-Za-z0-9_-]+``."""
    if not isinstance(dataset_name, str) or not DATASET_NAME_RE.fullmatch(dataset_name):
        raise ValueError(f"Invalid EDS dataset name: {dataset_name!r}")
    return dataset_name


def parse_retry_after(
    header_value: str | None,
    max_seconds: int = MAX_RETRY_AFTER_SECONDS,
) -> int:
    """Parse HTTP ``Retry-After`` using ASCII-only digits or ASCII HTTP-date, capped at ``max_seconds``."""
    if header_value is None:
        return 0
    raw = str(header_value).strip()
    if not raw:
        return 0
    if not raw.isascii():
        raise ValueError(f"Non-ASCII Retry-After header rejected: {raw!r}")
    if ASCII_DIGITS_RE.fullmatch(raw):
        if len(raw) > 10:
            raise ValueError(f"Retry-After digit header too long ({len(raw)} chars)")
        seconds = int(raw)
        if seconds > max_seconds:
            raise RuntimeError(
                f"Server demanded Retry-After={seconds}s exceeding safety cap {max_seconds}s"
            )
        return seconds
    try:
        dt = parsedate_to_datetime(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Malformed Retry-After header: {raw!r}") from exc
    if dt is None:
        raise ValueError(f"Malformed Retry-After header: {raw!r}")
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    delta = math.ceil((dt - datetime.now(timezone.utc)).total_seconds())
    seconds = max(0, delta)
    if seconds > max_seconds:
        raise RuntimeError(
            f"Server demanded Retry-After={seconds}s (HTTP-date) exceeding safety cap {max_seconds}s"
        )
    return seconds


class PoliteEdsSession:
    """Minimal hardened GET client for Energi Data Service."""

    def __init__(self, cfg: dict[str, Any]) -> None:
        eds = cfg["eds"]
        raw_hosts = eds.get("allowed_hosts")
        if raw_hosts is None:
            allowed = ALLOWED_EDS_HOSTS
        else:
            if not isinstance(raw_hosts, (list, tuple, set, frozenset)) or not raw_hosts:
                raise ValueError("eds.allowed_hosts must be a non-empty collection of hostnames")
            if not all(isinstance(h, str) and h.strip() for h in raw_hosts):
                raise ValueError("eds.allowed_hosts entries must be non-empty strings")
            allowed = frozenset(h.strip() for h in raw_hosts)
            if not allowed.issubset(ALLOWED_EDS_HOSTS):
                raise ValueError(
                    f"eds.allowed_hosts cannot expand beyond {sorted(ALLOWED_EDS_HOSTS)}: {sorted(allowed)}"
                )
        self.base_url = validate_eds_base_url(eds["base_url"], allowed_hosts=allowed)
        self.max_retry_after = min(int(eds["max_retry_after_seconds"]), MAX_RETRY_AFTER_SECONDS)
        self.min_interval = max(float(eds["min_interval_seconds"]), 1.1)
        self.timeout = (
            float(eds["timeout_connect_seconds"]),
            float(eds["timeout_read_seconds"]),
        )
        self._last_request_ts = 0.0
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": "dk-grid-benchmark/0.1 (research; polite-probe)"})

    def _pace(self) -> None:
        elapsed = time.monotonic() - self._last_request_ts
        if elapsed < self.min_interval:
            time.sleep(self.min_interval - elapsed)

    def get_json(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any] | list[Any]:
        if (
            not isinstance(path, str)
            or not path.startswith("/")
            or path.startswith("//")
            or "\\" in path
            or "://" in path
            or ".." in path
            or any(ord(ch) < 32 or ord(ch) == 127 for ch in path)
        ):
            raise ValueError(f"Unsafe EDS API path: {path!r}")
        url = f"{self.base_url}{path}"
        for attempt in range(2):
            self._pace()
            self._last_request_ts = time.monotonic()
            resp = self.session.get(
                url,
                params=params,
                timeout=self.timeout,
                allow_redirects=False,
            )
            if 300 <= resp.status_code < 400:
                raise RuntimeError(
                    f"Redirect HTTP {resp.status_code} refused for {path} (location={resp.headers.get('Location')!r})"
                )
            if resp.status_code in (429, 503):
                wait_s = parse_retry_after(resp.headers.get("Retry-After"), self.max_retry_after)
                if attempt == 0:
                    time.sleep(max(wait_s, 2))
                    continue
                raise RuntimeError(
                    f"EDS HTTP {resp.status_code} persisted for {path} after waiting {wait_s}s"
                )
            resp.raise_for_status()
            payload = resp.json()
            if not isinstance(payload, (dict, list)):
                raise RuntimeError(f"Unexpected JSON root type {type(payload).__name__} from {path}")
            return payload
        raise RuntimeError(f"Exhausted retries for {path}")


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
    shift_deg = float(row["shift_degree"]) if pd.notna(row.get("shift_degree")) else 0.0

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
    base = pn.case14()
    base_mva = float(base.sn_mva)
    # Preserve IEEE-14's native frequency (60 Hz) so charging susceptance b_pu matches pandapower identically.
    eff_freq_hz = float(base.f_hz) if freq_hz is None else float(freq_hz)

    bus_names: dict[int, str] = {}
    for idx, row in base.bus.iterrows():
        bname = f"{prefix}_b{int(idx)}"
        bus_names[int(idx)] = bname
        net.add(
            "Bus",
            bname,
            v_nom=float(row["vn_kv"]),
            carrier="AC",
            x=float(idx % 5) + (0.0 if prefix == "DK1" else 7.0),
            y=float(idx // 5),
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

    for idx, row in base.load.iterrows():
        if "in_service" in row and not bool(row["in_service"]):
            continue
        lbus = int(row["bus"])
        scaling = float(row["scaling"]) if pd.notna(row.get("scaling")) else 1.0
        net.add(
            "Load",
            f"{prefix}_LD{int(idx):02d}",
            bus=bus_names[lbus],
            p_set=float(row["p_mw"]) * scaling * scale,
            q_set=float(row["q_mvar"]) * scaling * scale,
        )

    # Slack generator (from ext_grid; p_min_pu=0.0 matches case14 ext_grid.min_p_mw and avoids phantom negative cost).
    eg = base.ext_grid.iloc[0]
    eg_bus = int(eg["bus"])
    assert eg_bus == slack_bus_idx, f"Expected slack at bus {slack_bus_idx}, got {eg_bus}"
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
    for idx, row in base.gen.iterrows():
        if "in_service" in row and not bool(row["in_service"]):
            continue
        gbus = int(row["bus"])
        scaling = float(row["scaling"]) if pd.notna(row.get("scaling")) else 1.0
        net.add(
            "Generator",
            f"{prefix}_G_PV{int(idx)}",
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
        "slack_gen": slack_name,
        "f_hz_used": eff_freq_hz,
    }


def verify_case14_ac_parity(tol_v_pu: float = 1e-6, tol_p_mw: float = 1e-4) -> dict[str, float]:
    """Verify our case14->PyPSA mapper matches ``pandapower.runpp`` at scale=1.0 to solver precision."""
    pp_net = pn.case14()
    with warnings.catch_warnings():
        # pandapower 3.5.6's built-in case14() omits tap_dependency_table column internally.
        warnings.filterwarnings(
            "ignore",
            message=r"tap_dependency_table is missing in net.*",
            category=DeprecationWarning,
        )
        pp.runpp(pp_net, numba=False)

    test_net = pypsa.Network()
    test_net.set_snapshots(["t0"])
    info = _add_case14_island(
        test_net,
        prefix="CHK",
        scale=1.0,
        slack_bus_idx=0,
        hv_line_s_nom_base=220.0,
        lv_line_s_nom_base=60.0,
        trafo_s_nom_base=80.0,
    )
    for idx, row in pp_net.gen.iterrows():
        test_net.generators.loc[f"CHK_G_PV{int(idx)}", "p_set"] = float(row["p_mw"])
    test_net.generators.loc[info["slack_gen"], "p_set"] = float(pp_net.res_ext_grid.loc[0, "p_mw"])
    res = test_net.pf()
    converged = bool(res["converged"].to_numpy().all())
    if not converged:
        raise RuntimeError("Case14 parity PyPSA AC PF did not converge")

    ordered_buses = [f"CHK_b{i}" for i in range(len(pp_net.bus))]
    v_pypsa = test_net.buses_t.v_mag_pu.loc["t0", ordered_buses].to_numpy(dtype=float)
    v_pp = pp_net.res_bus["vm_pu"].to_numpy(dtype=float)
    max_dv = float(np.max(np.abs(v_pypsa - v_pp)))

    p_pypsa = test_net.lines_t.p0.loc["t0", info["lines"]].to_numpy(dtype=float)
    p_pp = pp_net.res_line["p_from_mw"].to_numpy(dtype=float)
    max_dp = float(np.max(np.abs(p_pypsa - p_pp)))

    if max_dv > tol_v_pu or max_dp > tol_p_mw:
        raise RuntimeError(
            f"Case14 parity failed: max_dv={max_dv:.6e} p.u. (tol {tol_v_pu}), "
            f"max_dp={max_dp:.6e} MW (tol {tol_p_mw})"
        )
    return {"max_dv_pu": max_dv, "max_dp_mw": max_dp, "f_hz_used": info["f_hz_used"]}


def build_smoke_dual_island_network(cfg: dict[str, Any] | None = None) -> tuple[pypsa.Network, dict[str, Any]]:
    """Build 3-snapshot Dual-Island (2x case14) + paired 600 MW lossy Great Belt HVDC smoke network."""
    config = cfg or load_config()
    net_cfg = config["network"]
    gb_cfg = config["great_belt_hvdc"]

    n = pypsa.Network()
    snapshots = pd.date_range("2025-06-01 00:00", periods=3, freq="h")
    n.set_snapshots(snapshots)
    n.add("Carrier", ["AC", "thermal", "wind", "HVDC"])

    dk1_info = _add_case14_island(
        n,
        prefix="DK1",
        scale=float(net_cfg["dk1_scale"]),
        slack_bus_idx=int(net_cfg["dk1_slack_bus_idx"]),
        hv_line_s_nom_base=float(net_cfg["hv_line_s_nom_base_mva"]),
        lv_line_s_nom_base=float(net_cfg["lv_line_s_nom_base_mva"]),
        trafo_s_nom_base=float(net_cfg["trafo_s_nom_base_mva"]),
    )
    dk2_info = _add_case14_island(
        n,
        prefix="DK2",
        scale=float(net_cfg["dk2_scale"]),
        slack_bus_idx=int(net_cfg["dk2_slack_bus_idx"]),
        hv_line_s_nom_base=float(net_cfg["hv_line_s_nom_base_mva"]),
        lv_line_s_nom_base=float(net_cfg["lv_line_s_nom_base_mva"]),
        trafo_s_nom_base=float(net_cfg["trafo_s_nom_base_mva"]),
    )

    # Add wind generators on DK1 (excess at t0/t1 -> DK1->DK2) and DK2 (excess at t2 -> DK2->DK1).
    n.add(
        "Generator",
        "DK1_WIND_WEST",
        bus="DK1_b1",
        carrier="wind",
        control="PQ",
        p_nom=1600.0,
        p_max_pu=pd.Series([0.95, 0.90, 0.15], index=snapshots),
        marginal_cost=-5.0,
    )
    n.add(
        "Generator",
        "DK1_WIND_HUB",
        bus="DK1_b3",
        carrier="wind",
        control="PQ",
        p_nom=1200.0,
        p_max_pu=pd.Series([0.90, 0.85, 0.15], index=snapshots),
        marginal_cost=-5.0,
    )
    n.add(
        "Generator",
        "DK2_WIND_OFFSHORE",
        bus="DK2_b3",
        carrier="wind",
        control="PQ",
        p_nom=2000.0,
        p_max_pu=pd.Series([0.15, 0.18, 0.95], index=snapshots),
        marginal_cost=-5.0,
    )

    # Scale loads slightly across 3 snapshots so both DK1->DK2 (t0, t1) and DK2->DK1 (t2) trigger.
    dk1_loads = [c for c in n.loads.index if c.startswith("DK1_")]
    dk2_loads = [c for c in n.loads.index if c.startswith("DK2_")]
    dk1_mult = pd.Series([0.72, 0.78, 1.05], index=snapshots)
    dk2_mult = pd.Series([1.05, 1.02, 0.65], index=snapshots)
    for ld in dk1_loads:
        n.loads_t.p_set[ld] = float(n.loads.loc[ld, "p_set"]) * dk1_mult
        n.loads_t.q_set[ld] = float(n.loads.loc[ld, "q_set"]) * dk1_mult
    for ld in dk2_loads:
        n.loads_t.p_set[ld] = float(n.loads.loc[ld, "p_set"]) * dk2_mult
        n.loads_t.q_set[ld] = float(n.loads.loc[ld, "q_set"]) * dk2_mult

    # Bridge islands EXCLUSIVELY with paired unidirectional lossy HVDC Links.
    dk1_gb_bus = f"DK1_b{int(net_cfg['dk1_gb_bus_idx'])}"
    dk2_gb_bus = f"DK2_b{int(net_cfg['dk2_gb_bus_idx'])}"
    p_nom = float(gb_cfg["p_nom_mw"])
    eff = float(gb_cfg["efficiency"])
    wheeling = float(gb_cfg["wheeling_cost_eur_per_mwh"])
    fwd = str(gb_cfg["forward_link"])
    rev = str(gb_cfg["reverse_link"])

    n.add(
        "Link",
        fwd,
        bus0=dk1_gb_bus,
        bus1=dk2_gb_bus,
        carrier="HVDC",
        p_nom=p_nom,
        p_min_pu=0.0,
        p_max_pu=1.0,
        efficiency=eff,
        marginal_cost=wheeling,
    )
    n.add(
        "Link",
        rev,
        bus0=dk2_gb_bus,
        bus1=dk1_gb_bus,
        carrier="HVDC",
        p_nom=p_nom,
        p_min_pu=0.0,
        p_max_pu=1.0,
        efficiency=eff,
        marginal_cost=wheeling,
    )

    n.determine_network_topology()
    outage_lines = [dk1_info["hv_lines"][2], dk1_info["hv_lines"][3], dk2_info["hv_lines"][2]]
    meta = {
        "dk1": dk1_info,
        "dk2": dk2_info,
        "forward_link": fwd,
        "reverse_link": rev,
        "p_nom_mw": p_nom,
        "efficiency": eff,
        "outage_lines": outage_lines,
    }
    return n, meta


def run_pypsa_dual_island_smoke(cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    """Execute parity check, Dual-Island topology assert, SCLOPF, lossy HVDC check, and Dual-Slack AC PF."""
    config = cfg or load_config()
    parity = verify_case14_ac_parity()
    n, meta = build_smoke_dual_island_network(config)

    n_sub = len(n.sub_networks)
    if n_sub != 2:
        raise RuntimeError(f"Expected strictly 2 asynchronous AC sub-networks, got {n_sub}")

    # Verify strictly 1 Slack generator per sub-network.
    slack_counts: dict[str, int] = {}
    for sn_id in n.sub_networks.index:
        sn_buses = set(n.buses.index[n.buses["sub_network"] == sn_id])
        slacks = n.generators[(n.generators["bus"].isin(sn_buses)) & (n.generators["control"] == "Slack")]
        slack_counts[str(sn_id)] = int(len(slacks))
        if len(slacks) != 1:
            raise RuntimeError(f"Sub-network {sn_id} has {len(slacks)} Slack generators (expected 1)")

    # Verify ZERO AC branches bridge DK1 and DK2.
    for comp_name, df in [("Line", n.lines), ("Transformer", n.transformers)]:
        b0_dk1 = df["bus0"].str.startswith("DK1_")
        b1_dk1 = df["bus1"].str.startswith("DK1_")
        cross = df[b0_dk1 != b1_dk1]
        if len(cross) > 0:
            raise RuntimeError(f"Illegal cross-island {comp_name}s detected: {list(cross.index)}")

    solver = str(config["optimization"]["solver"])
    status, condition = n.optimize.optimize_security_constrained(
        branch_outages=meta["outage_lines"],
        solver_name=solver,
        model_kwargs={"include_objective_constant": False},
    )
    if (status, condition) != ("ok", "optimal"):
        raise RuntimeError(f"SCLOPF failed: status={status!r}, condition={condition!r}")

    fwd = meta["forward_link"]
    rev = meta["reverse_link"]
    p12 = n.links_t.p0[fwd].to_numpy(dtype=float)
    p21 = n.links_t.p0[rev].to_numpy(dtype=float)
    p12_recv = n.links_t.p1[fwd].to_numpy(dtype=float)
    p21_recv = n.links_t.p1[rev].to_numpy(dtype=float)
    net_hvdc = p12 - p21
    max_simultaneous = float(np.max(np.minimum(p12, p21)))
    if max_simultaneous >= 1e-4:
        raise RuntimeError(f"Simultaneous HVDC loop flow detected: {max_simultaneous:.6f} MW")
    p_nom = meta["p_nom_mw"]
    if float(np.max(np.abs(net_hvdc))) > p_nom + 1e-4:
        raise RuntimeError(f"Net HVDC exceeds ±{p_nom} MW: {net_hvdc.tolist()}")

    # Guard against paid-sink negative generator dispatch in LP solution.
    min_gen_p_mw = float(n.generators_t.p.min().min())
    if min_gen_p_mw < -1e-6:
        raise RuntimeError(f"Negative generator dispatch detected in SCLOPF: {min_gen_p_mw:.6f} MW")

    # Check exact lossy efficiency ratio whenever flowing > 1 MW, and confirm BOTH directions exercised.
    eff = meta["efficiency"]
    max_eff_err = 0.0
    for p_send, p_recv in [(p12, p12_recv), (p21, p21_recv)]:
        active = p_send > 1.0
        if np.any(active):
            ratio_err = np.abs(p_recv[active] / p_send[active] + eff)
            max_eff_err = max(max_eff_err, float(np.max(ratio_err)))
    if max_eff_err >= 1e-4:
        raise RuntimeError(f"HVDC lossy efficiency mismatch: max_err={max_eff_err:.6e}")
    if float(np.max(p12)) <= 10.0 or float(np.max(p21)) <= 10.0:
        raise RuntimeError(
            f"Smoke network must exercise BOTH HVDC directions >10 MW: p12={p12.tolist()}, p21={p21.tolist()}"
        )

    # Fix optimal active dispatch and link flows for Dual-Slack AC PF audit.
    n.generators_t.p_set = n.generators_t.p.copy()
    n.links_t.p_set = n.links_t.p0.copy()
    # Keep PV bus voltage setpoints and run full AC PF using seed across both islands.
    pf_res = n.pf(use_seed=True)
    conv_df = pf_res["converged"]
    conv_rate = float(conv_df.to_numpy().mean())
    if not bool(conv_df.to_numpy().all()):
        raise RuntimeError(f"Dual-Slack AC PF did not converge everywhere:\n{conv_df}")

    v_pu = n.buses_t.v_mag_pu
    if not bool(np.isfinite(v_pu.to_numpy()).all()):
        raise RuntimeError("Non-finite bus voltages in Dual-Slack AC PF")
    v_min = float(v_pu.min().min())
    v_max = float(v_pu.max().max())
    lo = float(config["voltage_audit"]["smoke_v_min_pu"])
    hi = float(config["voltage_audit"]["smoke_v_max_pu"])
    if v_min < lo or v_max > hi:
        raise RuntimeError(f"AC PF voltage {v_min:.4f}..{v_max:.4f} p.u. outside [{lo}, {hi}]")

    slack_gens = [meta["dk1"]["slack_gen"], meta["dk2"]["slack_gen"]]
    slack_delta_mw = (n.generators_t.p[slack_gens] - n.generators_t.p_set[slack_gens]).to_dict(orient="list")

    return {
        "case14_parity": parity,
        "num_sub_networks": n_sub,
        "slack_counts": slack_counts,
        "sclopf_status": [status, condition],
        "outage_lines": meta["outage_lines"],
        "min_gen_p_mw": min_gen_p_mw,
        "snapshots": [str(ts) for ts in n.snapshots],
        "gb_p12_mw": [round(float(x), 3) for x in p12],
        "gb_p21_mw": [round(float(x), 3) for x in p21],
        "gb_net_mw": [round(float(x), 3) for x in net_hvdc],
        "gb_max_simultaneous_mw": max_simultaneous,
        "gb_max_eff_ratio_err": max_eff_err,
        "ac_pf_converged_rate": conv_rate,
        "ac_pf_converged_matrix": {str(k): {str(sk): bool(sv) for sk, sv in v.items()} for k, v in conv_df.to_dict().items()},
        "ac_pf_v_min_pu": round(v_min, 5),
        "ac_pf_v_max_pu": round(v_max, 5),
        "ac_pf_slack_loss_absorption_mw": {
            k: [round(float(x), 3) for x in vals] for k, vals in slack_delta_mw.items()
        },
        "objective_eur": round(float(n.objective), 2),
    }


def _summarize_meta_entry(entry: dict[str, Any]) -> dict[str, Any]:
    cols = entry.get("columns") or []
    col_names = [c.get("name") if isinstance(c, dict) else str(c) for c in cols]
    return {
        "datasetName": entry.get("datasetName"),
        "title": entry.get("title"),
        "description": (entry.get("description") or "")[:300],
        "dateFrom": entry.get("dateFrom") or entry.get("firstDate"),
        "dateTo": entry.get("dateTo") or entry.get("lastDate"),
        "updateFrequency": entry.get("updateFrequency"),
        "columns": col_names,
    }


def _audit_dkk_eur(records: list[dict[str, Any]], dkk_col: str, eur_col: str, cfg: dict[str, Any]) -> dict[str, Any]:
    lo = float(cfg["currency"]["dkk_eur_min"])
    hi = float(cfg["currency"]["dkk_eur_max"])
    ratios: list[float] = []
    for rec in records:
        dkk = rec.get(dkk_col)
        eur = rec.get(eur_col)
        if dkk is None or eur is None:
            continue
        if abs(float(eur)) < 1.0:
            continue
        ratios.append(float(dkk) / float(eur))
    if not ratios:
        return {"count": 0, "ok": False, "note": "No valid |EUR| >= 1 pairs"}
    r_min = float(min(ratios))
    r_max = float(max(ratios))
    r_med = float(np.median(ratios))
    return {
        "count": len(ratios),
        "min": round(r_min, 5),
        "median": round(r_med, 5),
        "max": round(r_max, 5),
        "erm_ii_ref": float(cfg["currency"]["erm_ii_dkk_per_eur"]),
        "ok": lo <= r_min and r_max <= hi,
    }


def probe_eds_live(
    cfg: dict[str, Any] | None = None,
    schema_out: Path | None = None,
) -> dict[str, Any]:
    """Query ``/meta/dataset`` ONCE, discover 2025 active tables incl. Great Belt, and run 2-day probes."""
    config = cfg or load_config()
    client = PoliteEdsSession(config)
    start = str(config["data"]["probe_start"])
    end = str(config["data"]["probe_end"])

    meta_payload = client.get_json("/meta/dataset")
    if isinstance(meta_payload, dict):
        items = meta_payload.get("dataset") or meta_payload.get("records") or list(meta_payload.values())
    else:
        items = meta_payload
    if not isinstance(items, list):
        raise RuntimeError(f"Unexpected /meta/dataset structure: {type(items).__name__}")

    by_name: dict[str, dict[str, Any]] = {}
    exchange_candidates: list[dict[str, Any]] = []
    for raw in items:
        if not isinstance(raw, dict):
            continue
        name = raw.get("datasetName") or raw.get("name")
        if not name or not isinstance(name, str):
            continue
        by_name[name] = raw
        haystack = " ".join(
            [
                name.lower(),
                str(raw.get("title") or "").lower(),
                str(raw.get("description") or "").lower(),
            ]
        )
        if any(kw in haystack for kw in _EXCHANGE_KEYWORDS):
            exchange_candidates.append(_summarize_meta_entry(raw))

    # Include likely Great Belt exchange datasets discovered dynamically from /meta/dataset.
    likely_exchange: list[str] = []
    for cand in exchange_candidates:
        nm = str(cand["datasetName"])
        nl = nm.lower()
        cols_l = " ".join(str(c).lower() for c in cand["columns"])
        if (
            "transmissionline" in nl
            or "electricitybalance" in nl
            or "foreignexchange" in nl
            or "physicalflow" in nl
            or "exchange" in nl
            or ("greatbelt" in nl)
            or ("connectedarea" in cols_l)
            or ("exchange" in cols_l and ("pricearea" in cols_l or "zone" in cols_l))
        ):
            likely_exchange.append(nm)

    # Probe exact core tables (1 request per dataset, short 2-day range) plus top exchange tables.
    probe_targets: list[tuple[str, str, str]] = [
        ("Elspotprices", "2025-06-01", "2025-06-03"),
        ("DayAheadPrices", "2025-10-05", "2025-10-07"),
        ("ProductionConsumptionSettlement", start, end),
        ("RegulatingBalancePowerdata", "2025-02-01", "2025-02-03"),
        ("ImbalancePrice", start, end),
    ]
    seen_targets = {t[0] for t in probe_targets}
    for nm in sorted(set(likely_exchange)):
        if nm not in seen_targets and nm in by_name:
            probe_targets.append((nm, start, end))
            seen_targets.add(nm)

    probes: dict[str, Any] = {}
    for raw_name, s_dt, e_dt in probe_targets:
        ds = validate_dataset_name(raw_name)
        meta_entry = by_name.get(ds)
        if meta_entry is None:
            probes[ds] = {"present_in_meta": False}
            continue
        meta_summary = _summarize_meta_entry(meta_entry)
        try:
            payload = client.get_json(
                f"/dataset/{ds}",
                params={
                    "start": s_dt,
                    "end": e_dt,
                    "limit": 200,
                },
            )
            records = payload.get("records", []) if isinstance(payload, dict) else []
            sample_cols = sorted(records[0].keys()) if records else []
            total = payload.get("total") if isinstance(payload, dict) else len(records)
            info: dict[str, Any] = {
                "present_in_meta": True,
                "probe_window": f"{s_dt}..{e_dt}",
                "total_in_window": total,
                "sample_count": len(records),
                "meta": meta_summary,
                "sample_columns": sample_cols,
                "sample_row": records[0] if records else None,
            }
            if ds == "Elspotprices" and records:
                info["currency_audit"] = _audit_dkk_eur(records, "SpotPriceDKK", "SpotPriceEUR", config)
            elif ds == "DayAheadPrices" and records:
                info["currency_audit"] = _audit_dkk_eur(records, "DayAheadPriceDKK", "DayAheadPriceEUR", config)
            elif ds == "RegulatingBalancePowerdata" and records:
                info["currency_audit"] = _audit_dkk_eur(records, "ImbalancePriceDKK", "ImbalancePriceEUR", config)
            elif ds == "ImbalancePrice" and records:
                info["currency_audit"] = _audit_dkk_eur(records, "ImbalancePriceDKK", "ImbalancePriceEUR", config)
            probes[ds] = info
        except Exception as exc:
            probes[ds] = {
                "present_in_meta": True,
                "probe_window": f"{s_dt}..{e_dt}",
                "error": f"{type(exc).__name__}: {exc}",
                "meta": meta_summary,
            }

    result = {
        "probed_at_utc": datetime.now(timezone.utc).isoformat(),
        "base_url": client.base_url,
        "total_datasets_in_meta": len(by_name),
        "all_exchange_candidates": [
            {"datasetName": c["datasetName"], "title": c["title"], "columns": c["columns"]}
            for c in sorted(exchange_candidates, key=lambda x: str(x["datasetName"]))
        ],
        "probes": probes,
    }

    if schema_out is not None:
        safe_out = resolve_within_repo(schema_out)
        safe_out.parent.mkdir(parents=True, exist_ok=True)
        with safe_out.open("w", encoding="utf-8") as fh:
            yaml.safe_dump(result, fh, sort_keys=False, allow_unicode=True)

    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Task 1 smoke checks for 06_DK_grid_hvdc_wind")
    parser.add_argument("--mode", choices=["pypsa", "eds", "all"], default="all")
    parser.add_argument(
        "--probe-out",
        default=str(REPO_ROOT / "config" / "eds_schema_raw_probe.yaml"),
        help="Path (inside repo) for raw EDS /meta/dataset probe dump",
    )
    args = parser.parse_args(argv)

    cfg = load_config()
    if args.mode in ("pypsa", "all"):
        smoke_res = run_pypsa_dual_island_smoke(cfg)
        print("=== PYPSA DUAL-ISLAND SMOKE ===")
        print(json.dumps(smoke_res, indent=2))
    if args.mode in ("eds", "all"):
        eds_res = probe_eds_live(cfg, schema_out=Path(args.probe_out))
        print("=== ENERGINET EDS LIVE PROBE ===")
        print(f"Total datasets in /meta/dataset: {eds_res['total_datasets_in_meta']}")
        print(f"Exchange candidates ({len(eds_res['all_exchange_candidates'])}):")
        for c in eds_res["all_exchange_candidates"]:
            print(f"  - {c['datasetName']}: {c['title']} | cols={c['columns'][:10]}")
        print("Probed datasets:")
        for name, info in eds_res["probes"].items():
            err = info.get("error")
            tot = info.get("total_in_window")
            aud = info.get("currency_audit")
            print(f"  * {name}: total={tot} err={err} cols={info.get('sample_columns')} currency={aud}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
