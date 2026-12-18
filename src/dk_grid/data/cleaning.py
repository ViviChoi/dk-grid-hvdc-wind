"""2025 Energinet cleaning: EUR audit, DST normalization, cutover stitching & 168h Storm Week selection."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from dk_grid import config as _config
from dk_grid.data.eds_client import EDSClient, atomic_write_parquet

TZ_DK = "Europe/Copenhagen"
FETCH_START = "2024-12-31"
FETCH_END = "2026-01-02"
PRICE_AREAS: tuple[str, ...] = ("DK1", "DK2")
DA_CUTOVER_DK = pd.Timestamp("2025-10-01 00:00:00")
DST_SPRING_FORWARD_HOUR = pd.Timestamp("2025-03-30 02:00:00")
DST_FALL_BACK_HOUR = pd.Timestamp("2025-10-26 02:00:00")
MAX_INTERP_GAP_HOURS = 2


def build_2025_spine(year: int = 2025) -> pd.DatetimeIndex:
    """Return complete tz-naive local hourly spine (8,760 hours for non-leap year 2025)."""
    return pd.date_range(f"{year}-01-01 00:00", f"{year}-12-31 23:00", freq="h")


def _to_dk_local_hour(df: pd.DataFrame, utc_col: str) -> tuple[pd.Series, pd.Series]:
    """Convert UTC timestamp column to UTC-floored Timestamp and tz-naive Copenhagen hour."""
    if utc_col not in df.columns:
        raise ValueError(f"Missing UTC timestamp column {utc_col!r}; got {list(df.columns)}")
    ts_utc = pd.to_datetime(df[utc_col], utc=True, errors="raise")
    ts_utc_hour = ts_utc.dt.floor("h")
    # Convert AFTER flooring in UTC to avoid AmbiguousTimeError on DST fall-back 02:00.
    ts_dk_hour = ts_utc_hour.dt.tz_convert(TZ_DK).dt.tz_localize(None)
    return ts_utc_hour, ts_dk_hour


def audit_and_select_eur(
    df: pd.DataFrame,
    eur_col: str | None,
    dkk_col: str | None,
    dataset_name: str,
    cfg: dict[str, Any],
) -> tuple[pd.Series, dict[str, Any]]:
    """Audit native EUR vs DKK against ERM II ``7.46038`` (bounds ``[7.2, 7.7]``) with DKK fallback."""
    erm_ii = float(cfg["currency"]["erm_ii_dkk_per_eur"])
    lo = float(cfg["currency"]["dkk_eur_min"])
    hi = float(cfg["currency"]["dkk_eur_max"])

    has_eur = eur_col is not None and eur_col in df.columns
    has_dkk = dkk_col is not None and dkk_col in df.columns
    if not has_eur and not has_dkk:
        raise ValueError(f"{dataset_name}: neither EUR column {eur_col!r} nor DKK column {dkk_col!r} present")

    eur_s = (
        pd.to_numeric(df[eur_col], errors="coerce").astype(float)
        if has_eur and eur_col is not None
        else pd.Series(np.nan, index=df.index, dtype=float)
    )
    dkk_s = (
        pd.to_numeric(df[dkk_col], errors="coerce").astype(float)
        if has_dkk and dkk_col is not None
        else pd.Series(np.nan, index=df.index, dtype=float)
    )

    valid_pair = eur_s.notna() & dkk_s.notna() & (eur_s.abs() >= 1.0)
    pair_count = int(valid_pair.sum())
    if pair_count > 0:
        ratios = (dkk_s.loc[valid_pair] / eur_s.loc[valid_pair]).to_numpy(dtype=float)
        r_min = float(np.min(ratios))
        r_med = float(np.median(ratios))
        r_max = float(np.max(ratios))
        if not (lo <= r_min and r_max <= hi):
            raise ValueError(
                f"{dataset_name}: DKK/EUR ratio out of bounds [{lo}, {hi}]: "
                f"min={r_min:.5f}, median={r_med:.5f}, max={r_max:.5f} (n={pair_count})"
            )
        audit_stats: dict[str, Any] = {
            "dataset": dataset_name,
            "count": pair_count,
            "min": round(r_min, 5),
            "median": round(r_med, 5),
            "max": round(r_max, 5),
            "erm_ii_ref": erm_ii,
            "ok": True,
        }
    else:
        audit_stats = {
            "dataset": dataset_name,
            "count": 0,
            "min": None,
            "median": None,
            "max": None,
            "erm_ii_ref": erm_ii,
            "ok": bool(has_dkk and dkk_s.notna().any()),
        }

    fallback_mask = eur_s.isna() & dkk_s.notna()
    fallback_rows = int(fallback_mask.sum())
    selected = eur_s.where(~fallback_mask, dkk_s / erm_ii)

    if not has_eur or eur_s.isna().all():
        mode = "dkk_fallback"
    elif fallback_rows > 0:
        mode = "native_eur_with_dkk_fallback"
    else:
        mode = "native_eur"

    audit_stats["mode"] = mode
    audit_stats["dkk_fallback_rows"] = fallback_rows
    audit_stats["null_after_fallback"] = int(selected.isna().sum())
    return selected, audit_stats


def _filter_areas(df: pd.DataFrame) -> pd.DataFrame:
    if "PriceArea" not in df.columns:
        raise ValueError(f"Missing 'PriceArea' column; got {list(df.columns)}")
    return df.loc[df["PriceArea"].isin(PRICE_AREAS)].copy()


def _aggregate_price_table(
    df: pd.DataFrame,
    utc_col: str,
    eur_col: str,
    dkk_col: str,
    dataset_name: str,
    cfg: dict[str, Any],
) -> tuple[pd.DataFrame, dict[str, Any]]:
    work = _filter_areas(df)
    eur_s, audit = audit_and_select_eur(work, eur_col, dkk_col, dataset_name, cfg)
    ts_utc_hour, ts_dk_hour = _to_dk_local_hour(work, utc_col)
    work = work.assign(
        _ts_utc_hour=ts_utc_hour,
        timestamp_dk=ts_dk_hour,
        _price_eur=eur_s,
    )
    work = work.loc[work["_price_eur"].notna()].copy()
    agg = (
        work.groupby(["PriceArea", "timestamp_dk"], as_index=False)
        .agg(
            price_sum=("_price_eur", "sum"),
            price_cnt=("_price_eur", "count"),
            n_utc_hours=("_ts_utc_hour", "nunique"),
        )
    )
    agg["price_mean"] = agg["price_sum"] / agg["price_cnt"]
    return agg, audit


def _max_contiguous_true_run(mask: np.ndarray) -> int:
    max_run = 0
    cur = 0
    for flag in mask:
        if flag:
            cur += 1
            if cur > max_run:
                max_run = cur
        else:
            cur = 0
    return max_run


def _reindex_and_interpolate_area(
    series: pd.Series,
    spine: pd.DatetimeIndex,
    label: str,
    max_gap_hours: int = MAX_INTERP_GAP_HOURS,
) -> tuple[pd.Series, list[pd.Timestamp]]:
    reindexed = series.reindex(spine).astype(float)
    is_na = reindexed.isna().to_numpy()
    missing_ts = list(reindexed.index[is_na])
    if missing_ts:
        if is_na[0] or is_na[-1]:
            raise ValueError(
                f"Boundary NaN detected in {label} ({missing_ts[0]}..{missing_ts[-1]}); "
                "refusing silent bfill/ffill"
            )
        max_run = _max_contiguous_true_run(is_na)
        if max_run > max_gap_hours:
            raise ValueError(
                f"Contiguous missing run of {max_run}h in {label} exceeds max_interp_gap_hours={max_gap_hours}"
            )
        reindexed = reindexed.interpolate(method="linear", limit_area="inside")
    if reindexed.isna().any():
        raise ValueError(f"Unfillable NaNs remain in {label}")
    return reindexed, missing_ts


def merge_dst_flags(
    spine: pd.DatetimeIndex,
    dst_avg_hours: set[str],
    missing_hours_all: set[str],
) -> np.ndarray:
    """Assign unified ``dst_flag`` across all zones and tables (``dst_avg`` > ``dst_interp`` > ``gap_interp``)."""
    spring_str = DST_SPRING_FORWARD_HOUR.strftime("%Y-%m-%d %H:%M")
    ts_strs = spine.strftime("%Y-%m-%d %H:%M")
    flags = np.full(len(spine), "ok", dtype=object)
    for idx, ts_str in enumerate(ts_strs):
        if ts_str in dst_avg_hours:
            flags[idx] = "dst_avg"
        elif ts_str in missing_hours_all:
            flags[idx] = "dst_interp" if ts_str == spring_str else "gap_interp"
    return flags


def stitch_day_ahead_hourly(
    pre_df: pd.DataFrame,
    post_df: pd.DataFrame,
    cfg: dict[str, Any],
    spine: pd.DatetimeIndex | None = None,
    cutover_dk: pd.Timestamp = DA_CUTOVER_DK,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Stitch ``Elspotprices`` (PT1H) and ``DayAheadPrices`` (PT15M hourly mean) at ``2025-10-01 00:00`` DK."""
    target_spine = spine if spine is not None else build_2025_spine(int(cfg["data"]["year"]))
    pre_agg, pre_audit = _aggregate_price_table(
        pre_df, "HourUTC", "SpotPriceEUR", "SpotPriceDKK", "Elspotprices", cfg
    )
    post_agg, post_audit = _aggregate_price_table(
        post_df, "TimeUTC", "DayAheadPriceEUR", "DayAheadPriceDKK", "DayAheadPrices", cfg
    )

    pre_cut = pre_agg.loc[pre_agg["timestamp_dk"] < cutover_dk].copy()
    post_cut = post_agg.loc[post_agg["timestamp_dk"] >= cutover_dk].copy()
    pre_cut["da_source"] = "Elspotprices"
    post_cut["da_source"] = "DayAheadPrices"
    combined = pd.concat([pre_cut, post_cut], ignore_index=True)

    # Identify DST fall-back quarter count from post-cutover DayAheadPrices
    fb_rows = post_cut.loc[(post_cut["timestamp_dk"] == DST_FALL_BACK_HOUR) & (post_cut["PriceArea"] == "DK1")]
    fb_quarters = int(fb_rows["price_cnt"].iloc[0]) if not fb_rows.empty else 0

    out = pd.DataFrame({"timestamp_dk": target_spine})
    dst_avg_set: set[pd.Timestamp] = set()
    missing_map: dict[str, list[str]] = {}
    src_by_area: dict[str, pd.Series] = {}

    for area in PRICE_AREAS:
        sub = combined.loc[combined["PriceArea"] == area].set_index("timestamp_dk")
        if sub.index.has_duplicates:
            raise ValueError(f"Duplicate timestamps after DA cutover stitching for {area}")
        dst_avg_set.update(sub.index[sub["n_utc_hours"] >= 2].tolist())
        vals, missing_ts = _reindex_and_interpolate_area(sub["price_mean"], target_spine, f"{area}_da_price")
        out[f"{area.lower()}_price_da_eur_mwh"] = vals.to_numpy(dtype=float)
        missing_map[area] = [ts.strftime("%Y-%m-%d %H:%M") for ts in missing_ts]
        src_by_area[area] = sub["da_source"].reindex(target_spine)

    default_src = pd.Series(
        np.where(target_spine < cutover_dk, "Elspotprices", "DayAheadPrices"),
        index=target_spine,
        dtype=object,
    )
    s1 = src_by_area["DK1"].where(src_by_area["DK1"].notna(), default_src)
    s2 = src_by_area["DK2"].where(src_by_area["DK2"].notna(), default_src)
    out["da_source"] = np.where(s1 == s2, s1, s1.astype(str) + "|" + s2.astype(str))

    dst_avg_strs = {ts.strftime("%Y-%m-%d %H:%M") for ts in dst_avg_set}
    missing_all_strs = set(missing_map["DK1"]) | set(missing_map["DK2"])
    out["dst_flag"] = merge_dst_flags(target_spine, dst_avg_strs, missing_all_strs)

    meta = {
        "cutover_dk": cutover_dk.strftime("%Y-%m-%d %H:%M"),
        "pre_currency_audit": pre_audit,
        "post_currency_audit": post_audit,
        "pre_rows_used": int(len(pre_cut)),
        "post_rows_used": int(len(post_cut)),
        "cutover_dst_avg_quarters": fb_quarters,
        "dst_avg_hours": sorted(ts.strftime("%Y-%m-%d %H:%M") for ts in dst_avg_set),
        "missing_interpolated": missing_map,
    }
    return out, meta


def stitch_imbalance_hourly(
    pre_df: pd.DataFrame,
    post_df: pd.DataFrame,
    cfg: dict[str, Any],
    spine: pd.DatetimeIndex | None = None,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Observation-weighted stitching of ``RegulatingBalancePowerdata`` (PT1H) and ``ImbalancePrice`` (PT15M).

    At the cutover hour containing 1 pre-cutover PT1H observation and 3 post-cutover PT15M observations
    (``2025-03-04 12:00`` DK), unweighted mean over the 4 observations yields exact ``25% / 75%`` weighting.
    """
    target_spine = spine if spine is not None else build_2025_spine(int(cfg["data"]["year"]))
    pre_agg, pre_audit = _aggregate_price_table(
        pre_df, "HourUTC", "ImbalancePriceEUR", "ImbalancePriceDKK", "RegulatingBalancePowerdata", cfg
    )
    post_agg, post_audit = _aggregate_price_table(
        post_df, "TimeUTC", "ImbalancePriceEUR", "ImbalancePriceDKK", "ImbalancePrice", cfg
    )

    pre_ren = pre_agg.rename(
        columns={"price_sum": "pre_sum", "price_cnt": "pre_cnt", "n_utc_hours": "pre_utc_hrs"}
    )[["PriceArea", "timestamp_dk", "pre_sum", "pre_cnt", "pre_utc_hrs"]]
    post_ren = post_agg.rename(
        columns={"price_sum": "post_sum", "price_cnt": "post_cnt", "n_utc_hours": "post_utc_hrs"}
    )[["PriceArea", "timestamp_dk", "post_sum", "post_cnt", "post_utc_hrs"]]

    merged = pre_ren.merge(post_ren, on=["PriceArea", "timestamp_dk"], how="outer")
    for col in ("pre_sum", "post_sum"):
        merged[col] = merged[col].fillna(0.0)
    for col in ("pre_cnt", "post_cnt", "pre_utc_hrs", "post_utc_hrs"):
        merged[col] = merged[col].fillna(0).astype(int)

    total_cnt = merged["pre_cnt"] + merged["post_cnt"]
    merged["price_mean"] = (merged["pre_sum"] + merged["post_sum"]) / total_cnt.where(total_cnt > 0, np.nan)

    def _source_label(row: pd.Series) -> str:
        pc = int(row["pre_cnt"])
        qc = int(row["post_cnt"])
        if pc > 0 and qc > 0:
            if pc == 1 and qc == 3:
                return "stitched_25_75"
            return f"stitched_{pc}_{qc}"
        if qc > 0:
            return "ImbalancePrice"
        return "RegulatingBalancePowerdata"

    merged["imbalance_source"] = merged.apply(_source_label, axis=1)
    overlap_mask = (merged["pre_cnt"] > 0) & (merged["post_cnt"] > 0)
    overlap_dk1 = merged.loc[overlap_mask & (merged["PriceArea"] == "DK1")].sort_values("timestamp_dk")

    out = pd.DataFrame({"timestamp_dk": target_spine})
    dst_avg_set: set[pd.Timestamp] = set()
    missing_map: dict[str, list[str]] = {}
    src_by_area: dict[str, pd.Series] = {}

    for area in PRICE_AREAS:
        sub = merged.loc[merged["PriceArea"] == area].set_index("timestamp_dk")
        dst_avg_set.update(sub.index[(sub["pre_utc_hrs"] >= 2) | (sub["post_utc_hrs"] >= 2)].tolist())
        vals, missing_ts = _reindex_and_interpolate_area(
            sub["price_mean"], target_spine, f"{area}_imbalance_price"
        )
        out[f"{area.lower()}_imbalance_eur_mwh"] = vals.to_numpy(dtype=float)
        missing_map[area] = [ts.strftime("%Y-%m-%d %H:%M") for ts in missing_ts]
        src_by_area[area] = sub["imbalance_source"].reindex(target_spine)

    s1 = src_by_area["DK1"].fillna("interpolated")
    s2 = src_by_area["DK2"].fillna("interpolated")
    out["imbalance_source"] = np.where(s1 == s2, s1, s1.astype(str) + "|" + s2.astype(str))
    source_area_mismatch_hours = int((s1 != s2).sum())

    meta = {
        "pre_currency_audit": pre_audit,
        "post_currency_audit": post_audit,
        "overlap_hours": int(len(overlap_dk1)),
        "overlap_details": [
            {
                "timestamp_dk": r["timestamp_dk"].strftime("%Y-%m-%d %H:%M"),
                "pre_cnt": int(r["pre_cnt"]),
                "post_cnt": int(r["post_cnt"]),
                "source": str(r["imbalance_source"]),
            }
            for _, r in overlap_dk1.iterrows()
        ],
        "dst_avg_hours": sorted(ts.strftime("%Y-%m-%d %H:%M") for ts in dst_avg_set),
        "missing_interpolated": missing_map,
        "source_area_mismatch_hours": source_area_mismatch_hours,
    }
    return out, meta


def clean_production_consumption_hourly(
    df: pd.DataFrame,
    schema: dict[str, Any],
    spine: pd.DatetimeIndex,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Aggregate ``ProductionConsumptionSettlement`` (wind, solar, load, Great Belt) to 8,760h panel."""
    pcs_schema = schema["datasets"]["production_consumption_great_belt"]
    wind_cols: list[str] = list(pcs_schema["wind_cols"])
    solar_cols: list[str] = list(pcs_schema["solar_cols"])
    load_col: str = str(pcs_schema["load_col"])
    gb_col: str = str(pcs_schema["great_belt_col"])
    offshore_cols = [c for c in wind_cols if c.startswith("Offshore")]
    onshore_cols = [c for c in wind_cols if c.startswith("Onshore")]

    work = _filter_areas(df)
    required_cols = wind_cols + solar_cols + [load_col, gb_col]
    missing_cols = [c for c in required_cols if c not in work.columns]
    if missing_cols:
        raise ValueError(f"ProductionConsumptionSettlement missing columns: {missing_cols}")

    raw_null_counts = {c: int(pd.to_numeric(work[c], errors="coerce").isna().sum()) for c in required_cols}
    ts_utc_hour, ts_dk_hour = _to_dk_local_hour(work, "HourUTC")
    work = work.assign(_ts_utc_hour=ts_utc_hour, timestamp_dk=ts_dk_hour)

    for col in required_cols:
        work[col] = pd.to_numeric(work[col], errors="coerce").astype(float)

    # Zero-fill strictly missing component sub-categories only when reporting exact counts.
    work["offshore_wind_mw"] = work[offshore_cols].sum(axis=1, min_count=1)
    work["onshore_wind_mw"] = work[onshore_cols].sum(axis=1, min_count=1)
    work["wind_mw"] = work[wind_cols].sum(axis=1, min_count=1)
    work["solar_mw"] = work[solar_cols].sum(axis=1, min_count=1)
    work["load_mw"] = work[load_col]
    work["gb_exchange_mwh"] = work[gb_col]

    agg_cols = ["offshore_wind_mw", "onshore_wind_mw", "wind_mw", "solar_mw", "load_mw", "gb_exchange_mwh"]
    agg = (
        work.groupby(["PriceArea", "timestamp_dk"], as_index=False)[agg_cols]
        .mean()
    )
    utc_counts = (
        work.groupby(["PriceArea", "timestamp_dk"], as_index=False)["_ts_utc_hour"]
        .nunique()
        .rename(columns={"_ts_utc_hour": "n_utc_hours"})
    )
    agg = agg.merge(utc_counts, on=["PriceArea", "timestamp_dk"], how="left")

    out = pd.DataFrame({"timestamp_dk": spine})
    missing_map: dict[str, dict[str, int]] = {}
    missing_ts_union: set[str] = set()
    dst_avg_set: set[pd.Timestamp] = set()

    for area in PRICE_AREAS:
        sub = agg.loc[agg["PriceArea"] == area].set_index("timestamp_dk")
        dst_avg_set.update(sub.index[sub["n_utc_hours"] >= 2].tolist())
        ap = area.lower()
        area_missing: dict[str, int] = {}
        for col in ("offshore_wind_mw", "onshore_wind_mw", "wind_mw", "solar_mw", "load_mw"):
            vals, m_ts = _reindex_and_interpolate_area(sub[col], spine, f"{ap}_{col}")
            out[f"{ap}_{col}"] = vals.to_numpy(dtype=float)
            area_missing[col] = len(m_ts)
            missing_ts_union.update(ts.strftime("%Y-%m-%d %H:%M") for ts in m_ts)
        # Recompute wind_mw & penetration cleanly from components so offshore + onshore == wind exactly.
        out[f"{ap}_wind_mw"] = out[f"{ap}_offshore_wind_mw"] + out[f"{ap}_onshore_wind_mw"]
        if (out[f"{ap}_load_mw"] <= 0).any():
            raise ValueError(f"Non-positive load detected in {area}")
        out[f"{ap}_wind_penetration_pct"] = 100.0 * out[f"{ap}_wind_mw"] / out[f"{ap}_load_mw"]

        gb_vals, gb_miss = _reindex_and_interpolate_area(sub["gb_exchange_mwh"], spine, f"gb_{ap}_exchange_mwh")
        out[f"gb_{ap}_exchange_mwh"] = gb_vals.to_numpy(dtype=float)
        area_missing["gb_exchange_mwh"] = len(gb_miss)
        missing_ts_union.update(ts.strftime("%Y-%m-%d %H:%M") for ts in gb_miss)
        missing_map[area] = area_missing

    # Model convention locked in eds_schema_verified.yaml: + = DK1 -> DK2 sending flow.
    out["gb_flow_mw"] = -out["gb_dk1_exchange_mwh"]
    out["gb_implied_loss_mw"] = (out["gb_dk1_exchange_mwh"] + out["gb_dk2_exchange_mwh"]).abs()

    meta = {
        "raw_rows_dk1_dk2": int(len(work)),
        "raw_null_counts": raw_null_counts,
        "missing_interpolated_counts": missing_map,
        "missing_interpolated_hours": sorted(missing_ts_union),
        "dst_avg_hours": sorted(ts.strftime("%Y-%m-%d %H:%M") for ts in dst_avg_set),
    }
    return out, meta


def verify_pcs_energy_balance(raw_pcs_df: pd.DataFrame) -> dict[str, Any]:
    """Verify ``ProductionConsumptionSettlement`` exchange sign via hourly energy balance."""
    gen_cols = [
        "CentralPowerMWh",
        "LocalPowerMWh",
        "CommercialPowerMWh",
        "LocalPowerSelfConMWh",
        "OffshoreWindGe100MW_MWh",
        "OffshoreWindLt100MW_MWh",
        "OnshoreWindGe50kW_MWh",
        "OnshoreWindLt50kW_MWh",
        "HydroPowerMWh",
        "SolarPowerLt10kW_MWh",
        "SolarPowerGe10Lt40kW_MWh",
        "SolarPowerGe40kW_MWh",
        "SolarPowerSelfConMWh",
    ]
    ex_cols = [c for c in raw_pcs_df.columns if c.startswith("Exchange")]
    work = _filter_areas(raw_pcs_df)
    gen_sum = sum(pd.to_numeric(work[c], errors="coerce").fillna(0.0) for c in gen_cols if c in work.columns)
    ex_sum = sum(pd.to_numeric(work[c], errors="coerce").fillna(0.0) for c in ex_cols)
    load = pd.to_numeric(work["GrossConsumptionMWh"], errors="coerce").fillna(0.0)
    resid_import = float((gen_sum + ex_sum - load).abs().median())
    resid_export = float((gen_sum - ex_sum - load).abs().median())
    return {
        "rows_checked": int(len(work)),
        "exchange_cols": ex_cols,
        "median_abs_resid_if_plus_import_mwh": round(resid_import, 3),
        "median_abs_resid_if_plus_export_mwh": round(resid_export, 3),
        "sign_confirmed": "plus_is_import" if resid_import < resid_export else "plus_is_export",
    }


def audit_great_belt(df: pd.DataFrame, max_abs_mw: float = 650.0) -> dict[str, Any]:
    """Audit Great Belt sign convention, physical bounds, implied loss, price-spread & wind-surplus stats."""
    gb_flow = df["gb_flow_mw"].to_numpy(dtype=float)
    dk1_ex = df["gb_dk1_exchange_mwh"].to_numpy(dtype=float)
    dk2_ex = df["gb_dk2_exchange_mwh"].to_numpy(dtype=float)
    loss_mw = df["gb_implied_loss_mw"].to_numpy(dtype=float)
    dk1_surplus = (df["dk1_wind_mw"] - df["dk1_load_mw"]).to_numpy(dtype=float)

    min_flow = float(np.min(gb_flow))
    max_flow = float(np.max(gb_flow))
    bounds_ok = bool(min_flow >= -max_abs_mw and max_flow <= max_abs_mw)

    active_sign = (np.abs(dk1_ex) > 20.0) & (np.abs(dk2_ex) > 20.0)
    n_active_sign = int(np.sum(active_sign))
    if n_active_sign > 0:
        anti_sign_rate = float(np.mean(np.sign(dk1_ex[active_sign]) == -np.sign(dk2_ex[active_sign])))
    else:
        anti_sign_rate = 0.0

    signed_sum = dk1_ex + dk2_ex
    active_loss = np.maximum(np.abs(dk1_ex), np.abs(dk2_ex)) >= 50.0
    if int(np.sum(active_loss)) > 0:
        sending_mag = np.maximum(np.abs(dk1_ex[active_loss]), np.abs(dk2_ex[active_loss]))
        loss_pct = 100.0 * loss_mw[active_loss] / sending_mag
        mean_loss_pct = float(np.mean(loss_pct))
        median_loss_pct = float(np.median(loss_pct))
        p95_loss_pct = float(np.percentile(loss_pct, 95))
        pct_non_positive_sum = float(np.mean(signed_sum[active_loss] <= 1e-6) * 100.0)
    else:
        mean_loss_pct = median_loss_pct = p95_loss_pct = pct_non_positive_sum = 0.0

    corr_wind = (
        float(np.corrcoef(gb_flow, dk1_surplus)[0, 1])
        if np.std(gb_flow) > 0 and np.std(dk1_surplus) > 0
        else 0.0
    )
    abs_flow = np.abs(gb_flow)
    result: dict[str, Any] = {
        "bounds_ok": bounds_ok,
        "max_abs_limit_mw": max_abs_mw,
        "gb_flow_min_mw": round(min_flow, 2),
        "gb_flow_max_mw": round(max_flow, 2),
        "gb_flow_mean_mw": round(float(np.mean(gb_flow)), 2),
        "gb_abs_flow_mean_mw": round(float(np.mean(abs_flow)), 2),
        "gb_abs_flow_p95_mw": round(float(np.percentile(abs_flow, 95)), 2),
        "gb_mean_utilization_pct": round(100.0 * float(np.mean(abs_flow)) / 600.0, 2),
        "gb_hours_ge_450mw": int(np.sum(abs_flow >= 450.0)),
        "gb_hours_gt_600mw_sending": int(np.sum(np.maximum(np.abs(dk1_ex), np.abs(dk2_ex)) > 600.0)),
        "gb_hours_dk1_to_dk2": int(np.sum(gb_flow > 1.0)),
        "gb_hours_dk2_to_dk1": int(np.sum(gb_flow < -1.0)),
        "anti_sign_checked_hours": n_active_sign,
        "anti_sign_match_rate": round(anti_sign_rate, 5),
        "pct_active_loss_physical_sign": round(pct_non_positive_sum, 2),
        "mean_loss_pct": round(mean_loss_pct, 3),
        "median_loss_pct": round(median_loss_pct, 3),
        "p95_loss_pct": round(p95_loss_pct, 3),
        "corr_with_dk1_wind_surplus": round(corr_wind, 4),
    }

    if "dk1_price_da_eur_mwh" in df.columns and "dk2_price_da_eur_mwh" in df.columns:
        spread = (df["dk2_price_da_eur_mwh"] - df["dk1_price_da_eur_mwh"]).to_numpy(dtype=float)
        result["corr_with_price_spread_dk2_minus_dk1"] = round(
            float(np.corrcoef(gb_flow, spread)[0, 1]) if np.std(gb_flow) > 0 and np.std(spread) > 0 else 0.0,
            4,
        )
        nz = np.abs(spread) > 1.0
        result["corr_with_price_spread_gt1eur"] = round(
            float(np.corrcoef(gb_flow[nz], spread[nz])[0, 1]) if int(np.sum(nz)) > 2 else 0.0,
            4,
        )
        dk2_hi = spread > 10.0
        dk1_hi = spread < -10.0
        result["n_hours_dk2_pricier_10eur"] = int(np.sum(dk2_hi))
        result["n_hours_dk1_pricier_10eur"] = int(np.sum(dk1_hi))
        result["mean_gb_flow_dk2_pricier_10eur"] = round(
            float(np.mean(gb_flow[dk2_hi])) if np.any(dk2_hi) else 0.0, 2
        )
        result["mean_gb_flow_dk1_pricier_10eur"] = round(
            float(np.mean(gb_flow[dk1_hi])) if np.any(dk1_hi) else 0.0, 2
        )

    return result


def _minmax_norm(values: np.ndarray) -> np.ndarray:
    lo = float(np.min(values))
    hi = float(np.max(values))
    span = hi - lo
    if span <= 1e-12:
        return np.zeros_like(values, dtype=float)
    return (values - lo) / span


def select_storm_week(df: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Deterministically select the highest-stress non-DST 168h calendar-aligned storm week."""
    ordered = df.sort_values("timestamp_dk").reset_index(drop=True)
    n_days = len(ordered) // 24
    if n_days < 7:
        raise ValueError(f"Need at least 7 days (168h) to select storm week, got {len(ordered)} rows")

    records: list[dict[str, Any]] = []
    skipped_dst = 0
    for day_idx in range(n_days - 6):
        start_i = day_idx * 24
        end_i = start_i + 168
        win = ordered.iloc[start_i:end_i]
        if len(win) != 168:
            continue
        if int(win["timestamp_dk"].iloc[0].hour) != 0:
            continue
        if "dst_flag" in win.columns and (win["dst_flag"] != "ok").any():
            skipped_dst += 1
            continue

        dk1_surplus_hrs = int((win["dk1_wind_mw"] > win["dk1_load_mw"]).sum())
        dk2_surplus_hrs = int((win["dk2_wind_mw"] > win["dk2_load_mw"]).sum())
        neg_da_hrs = int(((win["dk1_price_da_eur_mwh"] < 0) | (win["dk2_price_da_eur_mwh"] < 0)).sum())
        neg_imb_hrs = int(((win["dk1_imbalance_eur_mwh"] < 0) | (win["dk2_imbalance_eur_mwh"] < 0)).sum())
        imb_spread_dk1 = float(
            np.percentile(win["dk1_imbalance_eur_mwh"], 95) - np.percentile(win["dk1_imbalance_eur_mwh"], 5)
        )
        imb_spread_dk2 = float(
            np.percentile(win["dk2_imbalance_eur_mwh"], 95) - np.percentile(win["dk2_imbalance_eur_mwh"], 5)
        )
        imb_spread_mean = 0.5 * (imb_spread_dk1 + imb_spread_dk2)
        gb_abs = win["gb_flow_mw"].abs().to_numpy(dtype=float)
        gb_util_mean = float(np.mean(gb_abs)) / 600.0
        gb_high_frac = float(np.mean(gb_abs >= 450.0))

        records.append(
            {
                "start_i": start_i,
                "end_i": end_i,
                "start_date": win["timestamp_dk"].iloc[0].strftime("%Y-%m-%d"),
                "end_date": win["timestamp_dk"].iloc[-1].strftime("%Y-%m-%d"),
                "dk1_surplus_hrs": dk1_surplus_hrs,
                "dk2_surplus_hrs": dk2_surplus_hrs,
                "wind_raw": dk1_surplus_hrs + 0.5 * dk2_surplus_hrs,
                "dk1_max_wind_penetration_pct": float(win["dk1_wind_penetration_pct"].max()),
                "dk2_max_wind_penetration_pct": float(win["dk2_wind_penetration_pct"].max()),
                "neg_da_hrs": neg_da_hrs,
                "neg_imb_hrs": neg_imb_hrs,
                "neg_price_raw": 0.5 * neg_da_hrs + 0.5 * neg_imb_hrs,
                "imb_spread_p95_p05_eur": imb_spread_mean,
                "gb_util_mean": gb_util_mean,
                "gb_high_hrs": int(np.sum(gb_abs >= 450.0)),
                "gb_raw": 0.5 * gb_util_mean + 0.5 * gb_high_frac,
            }
        )

    if not records:
        raise RuntimeError("No eligible non-DST 168h windows found")

    cand = pd.DataFrame(records)
    cand["wind_axis"] = _minmax_norm(cand["wind_raw"].to_numpy(dtype=float))
    cand["neg_price_axis"] = _minmax_norm(cand["neg_price_raw"].to_numpy(dtype=float))
    cand["volatility_axis"] = _minmax_norm(cand["imb_spread_p95_p05_eur"].to_numpy(dtype=float))
    cand["gb_stress_axis"] = _minmax_norm(cand["gb_raw"].to_numpy(dtype=float))
    cand["storm_stress_score"] = (
        0.35 * cand["wind_axis"]
        + 0.25 * cand["neg_price_axis"]
        + 0.15 * cand["volatility_axis"]
        + 0.25 * cand["gb_stress_axis"]
    )
    cand = cand.sort_values(
        by=["storm_stress_score", "start_date"],
        ascending=[False, True],
        kind="mergesort",
    ).reset_index(drop=True)

    best = cand.iloc[0]
    storm_df = ordered.iloc[int(best["start_i"]) : int(best["end_i"])].copy().reset_index(drop=True)
    storm_df.insert(1, "hour_idx", np.arange(168, dtype=np.int64))

    # Deterministic Peak Wind Stress Hour inside the winning 168h window.
    h_surplus = _minmax_norm((storm_df["dk1_wind_mw"] - storm_df["dk1_load_mw"]).to_numpy(dtype=float))
    h_gb = _minmax_norm(storm_df["gb_flow_mw"].abs().to_numpy(dtype=float))
    h_neg_da = _minmax_norm((-storm_df["dk1_price_da_eur_mwh"]).to_numpy(dtype=float))
    h_score = 0.45 * h_surplus + 0.30 * h_gb + 0.25 * h_neg_da
    peak_idx = int(np.argmax(h_score))  # argmax breaks exact ties to earliest hour_idx
    storm_df["hourly_stress_score"] = np.round(h_score, 6)
    storm_df["is_peak_stress_hour"] = np.arange(168) == peak_idx

    peak = storm_df.iloc[peak_idx]
    top5 = [
        {
            "rank": idx + 1,
            "start_date": str(r["start_date"]),
            "end_date": str(r["end_date"]),
            "storm_stress_score": round(float(r["storm_stress_score"]), 4),
            "dk1_surplus_hrs": int(r["dk1_surplus_hrs"]),
            "dk2_surplus_hrs": int(r["dk2_surplus_hrs"]),
            "dk1_max_wind_penetration_pct": round(float(r["dk1_max_wind_penetration_pct"]), 2),
            "neg_da_hrs": int(r["neg_da_hrs"]),
            "neg_imb_hrs": int(r["neg_imb_hrs"]),
            "imb_spread_p95_p05_eur": round(float(r["imb_spread_p95_p05_eur"]), 2),
            "gb_util_mean_pct": round(100.0 * float(r["gb_util_mean"]), 2),
            "gb_high_hrs": int(r["gb_high_hrs"]),
        }
        for idx, r in cand.head(5).iterrows()
    ]

    meta = {
        "total_calendar_windows": int(n_days - 6),
        "eligible_non_dst_windows": int(len(cand)),
        "skipped_dst_windows": int(skipped_dst),
        "weights": {
            "wind_surplus": 0.35,
            "neg_price_hours": 0.25,
            "imbalance_volatility": 0.15,
            "great_belt_stress": 0.25,
        },
        "peak_hour_weights": {
            "dk1_wind_surplus": 0.45,
            "great_belt_abs_flow": 0.30,
            "neg_dk1_da_price": 0.25,
        },
        "selected": top5[0],
        "dk1_max_wind_penetration_pct": round(float(storm_df["dk1_wind_penetration_pct"].max()), 2),
        "dk2_max_wind_penetration_pct": round(float(storm_df["dk2_wind_penetration_pct"].max()), 2),
        "gb_mean_flow_mw": round(float(storm_df["gb_flow_mw"].mean()), 2),
        "gb_abs_mean_flow_mw": round(float(storm_df["gb_flow_mw"].abs().mean()), 2),
        "gb_min_flow_mw": round(float(storm_df["gb_flow_mw"].min()), 2),
        "gb_max_flow_mw": round(float(storm_df["gb_flow_mw"].max()), 2),
        "dk1_price_da_min_eur": round(float(storm_df["dk1_price_da_eur_mwh"].min()), 2),
        "dk1_price_da_max_eur": round(float(storm_df["dk1_price_da_eur_mwh"].max()), 2),
        "dk1_imbalance_min_eur": round(float(storm_df["dk1_imbalance_eur_mwh"].min()), 2),
        "dk1_imbalance_max_eur": round(float(storm_df["dk1_imbalance_eur_mwh"].max()), 2),
        "dk2_imbalance_min_eur": round(float(storm_df["dk2_imbalance_eur_mwh"].min()), 2),
        "dk2_imbalance_max_eur": round(float(storm_df["dk2_imbalance_eur_mwh"].max()), 2),
        "peak_stress_hour": {
            "hour_idx": int(peak["hour_idx"]),
            "timestamp_dk": peak["timestamp_dk"].strftime("%Y-%m-%d %H:%M"),
            "hourly_stress_score": round(float(peak["hourly_stress_score"]), 4),
            "dk1_wind_mw": round(float(peak["dk1_wind_mw"]), 2),
            "dk1_load_mw": round(float(peak["dk1_load_mw"]), 2),
            "dk1_wind_penetration_pct": round(float(peak["dk1_wind_penetration_pct"]), 2),
            "dk2_wind_mw": round(float(peak["dk2_wind_mw"]), 2),
            "dk2_load_mw": round(float(peak["dk2_load_mw"]), 2),
            "dk2_wind_penetration_pct": round(float(peak["dk2_wind_penetration_pct"]), 2),
            "dk1_price_da_eur_mwh": round(float(peak["dk1_price_da_eur_mwh"]), 2),
            "dk2_price_da_eur_mwh": round(float(peak["dk2_price_da_eur_mwh"]), 2),
            "dk1_imbalance_eur_mwh": round(float(peak["dk1_imbalance_eur_mwh"]), 2),
            "dk2_imbalance_eur_mwh": round(float(peak["dk2_imbalance_eur_mwh"]), 2),
            "gb_flow_mw": round(float(peak["gb_flow_mw"]), 2),
        },
        "top_5_candidates": top5,
    }
    return storm_df, meta


def _compact_round_panel(df: pd.DataFrame) -> pd.DataFrame:
    """Round floats cleanly (0.01 MW/%, 0.0001 EUR/MWh) preserving exact component sums for compact Parquet."""
    out = df.copy()
    price_cols = [
        "dk1_price_da_eur_mwh",
        "dk2_price_da_eur_mwh",
        "dk1_imbalance_eur_mwh",
        "dk2_imbalance_eur_mwh",
    ]
    mw_cols = [
        "dk1_offshore_wind_mw",
        "dk1_onshore_wind_mw",
        "dk1_solar_mw",
        "dk1_load_mw",
        "dk2_offshore_wind_mw",
        "dk2_onshore_wind_mw",
        "dk2_solar_mw",
        "dk2_load_mw",
        "gb_dk1_exchange_mwh",
        "gb_dk2_exchange_mwh",
    ]
    for col in price_cols:
        out[col] = out[col].round(4)
    for col in mw_cols:
        out[col] = out[col].round(2)
    out["dk1_wind_mw"] = (out["dk1_offshore_wind_mw"] + out["dk1_onshore_wind_mw"]).round(2)
    out["dk2_wind_mw"] = (out["dk2_offshore_wind_mw"] + out["dk2_onshore_wind_mw"]).round(2)
    out["dk1_wind_penetration_pct"] = (100.0 * out["dk1_wind_mw"] / out["dk1_load_mw"]).round(2)
    out["dk2_wind_penetration_pct"] = (100.0 * out["dk2_wind_mw"] / out["dk2_load_mw"]).round(2)
    gb_flow_rounded = (-out["gb_dk1_exchange_mwh"]).round(2)
    out["gb_flow_mw"] = np.where(gb_flow_rounded == 0.0, 0.0, gb_flow_rounded)
    out["gb_implied_loss_mw"] = (out["gb_dk1_exchange_mwh"] + out["gb_dk2_exchange_mwh"]).abs().round(2)
    return out


def summarize_full_year(df: pd.DataFrame) -> dict[str, Any]:
    """Compute concise 2025 summary statistics for reports/phase_1.md."""
    return {
        "rows": int(len(df)),
        "null_total": int(df.isna().sum().sum()),
        "dst_flag_counts": {str(k): int(v) for k, v in df["dst_flag"].value_counts().to_dict().items()},
        "da_source_counts": {str(k): int(v) for k, v in df["da_source"].value_counts().to_dict().items()},
        "imbalance_source_counts": {
            str(k): int(v) for k, v in df["imbalance_source"].value_counts().to_dict().items()
        },
        "dk1": {
            "wind_mean_mw": round(float(df["dk1_wind_mw"].mean()), 2),
            "wind_max_mw": round(float(df["dk1_wind_mw"].max()), 2),
            "load_mean_mw": round(float(df["dk1_load_mw"].mean()), 2),
            "load_max_mw": round(float(df["dk1_load_mw"].max()), 2),
            "wind_penetration_mean_pct": round(float(df["dk1_wind_penetration_pct"].mean()), 2),
            "wind_penetration_max_pct": round(float(df["dk1_wind_penetration_pct"].max()), 2),
            "wind_penetration_max_ts": df.loc[df["dk1_wind_penetration_pct"].idxmax(), "timestamp_dk"].strftime(
                "%Y-%m-%d %H:%M"
            ),
            "hours_wind_gt_load": int((df["dk1_wind_mw"] > df["dk1_load_mw"]).sum()),
            "price_da_mean_eur": round(float(df["dk1_price_da_eur_mwh"].mean()), 2),
            "price_da_min_eur": round(float(df["dk1_price_da_eur_mwh"].min()), 2),
            "price_da_max_eur": round(float(df["dk1_price_da_eur_mwh"].max()), 2),
            "neg_da_hours": int((df["dk1_price_da_eur_mwh"] < 0).sum()),
            "imb_mean_eur": round(float(df["dk1_imbalance_eur_mwh"].mean()), 2),
            "imb_min_eur": round(float(df["dk1_imbalance_eur_mwh"].min()), 2),
            "imb_max_eur": round(float(df["dk1_imbalance_eur_mwh"].max()), 2),
            "neg_imb_hours": int((df["dk1_imbalance_eur_mwh"] < 0).sum()),
        },
        "dk2": {
            "wind_mean_mw": round(float(df["dk2_wind_mw"].mean()), 2),
            "wind_max_mw": round(float(df["dk2_wind_mw"].max()), 2),
            "load_mean_mw": round(float(df["dk2_load_mw"].mean()), 2),
            "load_max_mw": round(float(df["dk2_load_mw"].max()), 2),
            "wind_penetration_mean_pct": round(float(df["dk2_wind_penetration_pct"].mean()), 2),
            "wind_penetration_max_pct": round(float(df["dk2_wind_penetration_pct"].max()), 2),
            "wind_penetration_max_ts": df.loc[df["dk2_wind_penetration_pct"].idxmax(), "timestamp_dk"].strftime(
                "%Y-%m-%d %H:%M"
            ),
            "hours_wind_gt_load": int((df["dk2_wind_mw"] > df["dk2_load_mw"]).sum()),
            "price_da_mean_eur": round(float(df["dk2_price_da_eur_mwh"].mean()), 2),
            "price_da_min_eur": round(float(df["dk2_price_da_eur_mwh"].min()), 2),
            "price_da_max_eur": round(float(df["dk2_price_da_eur_mwh"].max()), 2),
            "neg_da_hours": int((df["dk2_price_da_eur_mwh"] < 0).sum()),
            "imb_mean_eur": round(float(df["dk2_imbalance_eur_mwh"].mean()), 2),
            "imb_min_eur": round(float(df["dk2_imbalance_eur_mwh"].min()), 2),
            "imb_max_eur": round(float(df["dk2_imbalance_eur_mwh"].max()), 2),
            "neg_imb_hours": int((df["dk2_imbalance_eur_mwh"] < 0).sum()),
        },
        "any_area_neg_da_hours": int(
            ((df["dk1_price_da_eur_mwh"] < 0) | (df["dk2_price_da_eur_mwh"] < 0)).sum()
        ),
        "any_area_neg_imb_hours": int(
            ((df["dk1_imbalance_eur_mwh"] < 0) | (df["dk2_imbalance_eur_mwh"] < 0)).sum()
        ),
    }


def run_pipeline(
    refresh: bool = False,
    raw_dir: str | Path | None = None,
    processed_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Fetch (1 bulk call/dataset, cached in data/raw/), clean 2025 8,760h panel, and extract 168h Storm Week."""
    cfg = _config.load_config()
    schema = _config.load_eds_schema()
    safe_raw_dir = _config.resolve_within_repo(raw_dir if raw_dir is not None else (_config.REPO_ROOT / "data" / "raw"))
    safe_proc_dir = _config.resolve_within_repo(
        processed_dir if processed_dir is not None else (_config.REPO_ROOT / "data" / "processed")
    )

    area_filter = {"PriceArea": list(PRICE_AREAS)}
    ds_cfg = schema["datasets"]
    dataset_names = {
        "da_pre": str(ds_cfg["day_ahead_pre_cutover"]["name"]),
        "da_post": str(ds_cfg["day_ahead_post_cutover"]["name"]),
        "pcs": str(ds_cfg["production_consumption_great_belt"]["name"]),
        "imb_pre": str(ds_cfg["imbalance_pre_cutover"]["name"]),
        "imb_post": str(ds_cfg["imbalance_post_cutover"]["name"]),
    }

    raw_frames: dict[str, pd.DataFrame] = {}
    with EDSClient(cfg, cache_dir=safe_raw_dir) as client:
        for role, ds_name in dataset_names.items():
            raw_frames[role] = client.fetch_dataset(
                ds_name,
                start=FETCH_START,
                end=FETCH_END,
                filter_dict=area_filter,
                refresh=refresh,
            )
        client_stats = {
            "http_calls": client.http_calls,
            "cache_hits": client.cache_hits,
            "raw_row_counts": {dataset_names[k]: int(len(v)) for k, v in raw_frames.items()},
        }

    spine = build_2025_spine(int(cfg["data"]["year"]))
    da_df, da_meta = stitch_day_ahead_hourly(raw_frames["da_pre"], raw_frames["da_post"], cfg, spine=spine)
    imb_df, imb_meta = stitch_imbalance_hourly(raw_frames["imb_pre"], raw_frames["imb_post"], cfg, spine=spine)
    pcs_df, pcs_meta = clean_production_consumption_hourly(raw_frames["pcs"], schema, spine=spine)

    year_df = da_df.merge(
        imb_df[["timestamp_dk", "dk1_imbalance_eur_mwh", "dk2_imbalance_eur_mwh", "imbalance_source"]],
        on="timestamp_dk",
        how="inner",
    ).merge(pcs_df, on="timestamp_dk", how="inner")

    # Merge dst_flag uniformly across BOTH zones (DK1, DK2) and ALL 3 tables (DA, Imbalance, PCS).
    dst_avg_all = (
        set(da_meta["dst_avg_hours"])
        | set(imb_meta["dst_avg_hours"])
        | set(pcs_meta["dst_avg_hours"])
    )
    missing_all = (
        set(da_meta["missing_interpolated"]["DK1"])
        | set(da_meta["missing_interpolated"]["DK2"])
        | set(imb_meta["missing_interpolated"]["DK1"])
        | set(imb_meta["missing_interpolated"]["DK2"])
        | set(pcs_meta["missing_interpolated_hours"])
    )
    year_df["dst_flag"] = merge_dst_flags(spine, dst_avg_all, missing_all)

    year_df.insert(1, "date", year_df["timestamp_dk"].dt.strftime("%Y-%m-%d"))
    year_df.insert(2, "month", year_df["timestamp_dk"].dt.month.astype(np.int64))
    year_df.insert(3, "day_of_week", year_df["timestamp_dk"].dt.day_name())
    year_df.insert(4, "hour", year_df["timestamp_dk"].dt.hour.astype(np.int64))

    ordered_cols = [
        "timestamp_dk",
        "date",
        "month",
        "day_of_week",
        "hour",
        "dst_flag",
        "da_source",
        "imbalance_source",
        "dk1_price_da_eur_mwh",
        "dk2_price_da_eur_mwh",
        "dk1_imbalance_eur_mwh",
        "dk2_imbalance_eur_mwh",
        "dk1_wind_mw",
        "dk1_offshore_wind_mw",
        "dk1_onshore_wind_mw",
        "dk1_solar_mw",
        "dk1_load_mw",
        "dk1_wind_penetration_pct",
        "dk2_wind_mw",
        "dk2_offshore_wind_mw",
        "dk2_onshore_wind_mw",
        "dk2_solar_mw",
        "dk2_load_mw",
        "dk2_wind_penetration_pct",
        "gb_flow_mw",
        "gb_dk1_exchange_mwh",
        "gb_dk2_exchange_mwh",
        "gb_implied_loss_mw",
    ]
    year_df = _compact_round_panel(year_df[ordered_cols].sort_values("timestamp_dk").reset_index(drop=True))

    if len(year_df) != 8760:
        raise RuntimeError(f"Expected 8,760 hourly rows for 2025, got {len(year_df)}")
    if int(year_df.isna().sum().sum()) != 0:
        raise RuntimeError("Processed 2025 hourly panel contains NaNs")

    pcs_balance_audit = verify_pcs_energy_balance(raw_frames["pcs"])
    if pcs_balance_audit["sign_confirmed"] != "plus_is_import":
        raise RuntimeError(f"Unexpected ProductionConsumptionSettlement sign: {pcs_balance_audit}")

    gb_audit = audit_great_belt(year_df)
    if not gb_audit["bounds_ok"]:
        raise RuntimeError(f"Great Belt flow bounds check failed: {gb_audit}")

    storm_df, storm_meta = select_storm_week(year_df)

    year_path = safe_proc_dir / "dk_year_2025_hourly.parquet"
    storm_path = safe_proc_dir / "dk_storm_week_2025.parquet"
    year_bytes = atomic_write_parquet(year_df, year_path, allowed_dir=safe_proc_dir, compression="zstd")
    storm_bytes = atomic_write_parquet(storm_df, storm_path, allowed_dir=safe_proc_dir, compression="zstd")

    return {
        "client": client_stats,
        "files": {
            "dk_year_2025_hourly.parquet": year_bytes,
            "dk_storm_week_2025.parquet": storm_bytes,
            "total_bytes": year_bytes + storm_bytes,
        },
        "day_ahead_audit": da_meta,
        "imbalance_audit": imb_meta,
        "production_consumption_audit": pcs_meta,
        "pcs_energy_balance_audit": pcs_balance_audit,
        "great_belt_audit": gb_audit,
        "full_year_summary": summarize_full_year(year_df),
        "storm_week": storm_meta,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Ingest and clean 2025 Energinet DK1/DK2 hourly data")
    parser.add_argument("--refresh", action="store_true", help="Force re-fetch ignoring data/raw cache")
    args = parser.parse_args(argv)
    summary = run_pipeline(refresh=args.refresh)
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
