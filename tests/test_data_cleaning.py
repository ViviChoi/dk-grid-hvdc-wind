"""TDD tests for Task 2: hardened EDSClient, EUR/DST/cutover cleaning, Great Belt audit & storm week."""

from __future__ import annotations

import copy
import json
import math
from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np
import pandas as pd
import pytest

from dk_grid import config as config_mod
from dk_grid.config import REPO_ROOT, load_config
from dk_grid.data.cleaning import (
    _reindex_and_interpolate_area,
    audit_and_select_eur,
    audit_great_belt,
    merge_dst_flags,
    select_storm_week,
    stitch_day_ahead_hourly,
    stitch_imbalance_hourly,
    verify_pcs_energy_balance,
)
from dk_grid.data.eds_client import (
    MAX_RETRY_AFTER_SECONDS,
    EDSClient,
    parse_retry_after,
    validate_dataset_name,
    validate_eds_base_url,
)


def _mock_resp(
    status_code: int = 200,
    json_payload: object | None = None,
    headers: dict[str, str] | None = None,
) -> MagicMock:
    resp = MagicMock()
    resp.status_code = status_code
    resp.headers = headers or {}
    resp.json.return_value = json_payload
    if status_code >= 400 and status_code not in (429, 503):
        resp.raise_for_status.side_effect = RuntimeError(f"HTTP {status_code}")
    else:
        resp.raise_for_status.return_value = None
    return resp


def _setup_tmp_repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Redirect config.REPO_ROOT to tmp_path so tests stay strictly isolated."""
    raw_dir = tmp_path / "data" / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(config_mod, "REPO_ROOT", tmp_path)
    return raw_dir


# ---------------------------------------------------------------------------
# 1. EDSClient security, Retry-After, pagination & atomic cache tests
# ---------------------------------------------------------------------------


def test_eds_client_security_url_host_name_and_redirect_rejection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base_cfg = load_config()
    raw_dir = _setup_tmp_repo(tmp_path, monkeypatch)

    # HTTP, wrong host, subdomain spoof rejected
    for bad_url in [
        "http://api.energidataservice.dk",
        "https://evil.example.com",
        "https://api.energidataservice.dk.evil.com",
        "https://api.energidataservice.dk:8443",
    ]:
        with pytest.raises(ValueError):
            validate_eds_base_url(bad_url)
        bad_cfg = copy.deepcopy(base_cfg)
        bad_cfg["eds"]["base_url"] = bad_url
        with pytest.raises(ValueError):
            EDSClient(bad_cfg, cache_dir=raw_dir)

    # Expanding allowed_hosts fails closed
    bad_hosts_cfg = copy.deepcopy(base_cfg)
    bad_hosts_cfg["eds"]["allowed_hosts"] = ["api.energidataservice.dk", "evil.example.com"]
    with pytest.raises(ValueError):
        EDSClient(bad_hosts_cfg, cache_dir=raw_dir)

    # Invalid dataset names rejected (path traversal, slash, newline)
    for bad_name in ["../../escape", "foo/bar", "Elspotprices\n", "", "a?b=1"]:
        with pytest.raises(ValueError):
            validate_dataset_name(bad_name)

    client = EDSClient(base_cfg, cache_dir=raw_dir)
    for bad_name in ["../../escape", "foo/bar", "Elspotprices\n"]:
        with pytest.raises(ValueError):
            client.fetch_dataset(bad_name, "2025-01-01", "2025-01-02")

    # 302 redirect refused loudly without following
    with patch.object(
        client.session,
        "get",
        return_value=_mock_resp(302, headers={"Location": "https://evil.example.com/pwn"}),
    ) as mock_get:
        with pytest.raises(RuntimeError, match="Redirect HTTP 302"):
            client.fetch_dataset("Elspotprices", "2025-01-01", "2025-01-02", use_cache=False)
    assert mock_get.call_args.kwargs["allow_redirects"] is False


def test_eds_client_retry_after_huge_and_non_ascii_fail_fast(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = load_config()
    raw_dir = _setup_tmp_repo(tmp_path, monkeypatch)
    client = EDSClient(cfg, cache_dir=raw_dir)

    # Direct parser checks
    with pytest.raises(RuntimeError):
        parse_retry_after("99999999")
    with pytest.raises(ValueError):
        parse_retry_after("²")

    # Huge Retry-After fails fast with NO sleep
    with (
        patch.object(
            client.session,
            "get",
            return_value=_mock_resp(429, headers={"Retry-After": "99999999"}),
        ),
        patch("dk_grid.data.eds_client.time.sleep") as mock_sleep,
    ):
        with pytest.raises(RuntimeError, match=str(MAX_RETRY_AFTER_SECONDS)):
            client.fetch_dataset("Elspotprices", "2025-01-01", "2025-01-02", use_cache=False)
    mock_sleep.assert_not_called()

    # Non-ASCII superscript "²" fails loudly with NO sleep
    client._last_request_ts = 0.0
    with (
        patch.object(
            client.session,
            "get",
            return_value=_mock_resp(429, headers={"Retry-After": "²"}),
        ),
        patch("dk_grid.data.eds_client.time.sleep") as mock_sleep,
    ):
        with pytest.raises(ValueError, match="Non-ASCII"):
            client.fetch_dataset("Elspotprices", "2025-01-01", "2025-01-02", use_cache=False)
    mock_sleep.assert_not_called()


def test_eds_client_timeout_retries_and_cache_containment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = load_config()
    raw_dir = _setup_tmp_repo(tmp_path, monkeypatch)

    # Invalid cache_dir escaping REPO_ROOT rejected
    with pytest.raises(ValueError):
        EDSClient(cfg, cache_dir=tmp_path.parent / "outside_cache")

    # Negative/zero timeouts and negative max_retries rejected
    bad_timeout = copy.deepcopy(cfg)
    bad_timeout["eds"]["timeout_read_seconds"] = 0
    with pytest.raises(ValueError):
        EDSClient(bad_timeout, cache_dir=raw_dir)
    with pytest.raises(ValueError):
        EDSClient(cfg, cache_dir=raw_dir, max_retries=-1)

    client = EDSClient(cfg, cache_dir=raw_dir)
    # Symlink cache target rejected
    outside_pq = tmp_path.parent / "secret.parquet"
    outside_pq.write_text("x", encoding="utf-8")
    link_path = raw_dir / "Elspotprices_2025-01-01_2025-01-02.parquet"
    link_path.symlink_to(outside_pq)
    try:
        with pytest.raises(ValueError):
            client.fetch_dataset("Elspotprices", "2025-01-01", "2025-01-02")
    finally:
        link_path.unlink(missing_ok=True)
        outside_pq.unlink(missing_ok=True)


def test_eds_client_atomic_cache_hit_and_filter_hash_isolation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = load_config()
    raw_dir = _setup_tmp_repo(tmp_path, monkeypatch)
    client = EDSClient(cfg, cache_dir=raw_dir)

    dk1_payload = {
        "total": 1,
        "records": [{"HourUTC": "2025-01-01T00:00:00", "PriceArea": "DK1", "SpotPriceEUR": 50.0}],
    }
    dk2_payload = {
        "total": 1,
        "records": [{"HourUTC": "2025-01-01T00:00:00", "PriceArea": "DK2", "SpotPriceEUR": 60.0}],
    }

    with patch.object(client.session, "get", return_value=_mock_resp(200, json_payload=dk1_payload)) as mock_get:
        df1 = client.fetch_dataset(
            "Elspotprices", "2025-01-01", "2025-01-02", filter_dict={"PriceArea": ["DK1"]}
        )
    assert mock_get.call_count == 1
    assert mock_get.call_args.kwargs["timeout"] == (10.0, 60.0)
    assert mock_get.call_args.kwargs["params"]["limit"] == 0
    assert json.loads(mock_get.call_args.kwargs["params"]["filter"]) == {"PriceArea": ["DK1"]}
    assert client.http_calls == 1
    assert client.cache_hits == 0
    assert len(df1) == 1

    # Warm re-run with same filter -> 0 HTTP calls, 1 cache hit
    warm_client = EDSClient(cfg, cache_dir=raw_dir)
    with patch.object(warm_client.session, "get") as mock_get_warm:
        df1_cached = warm_client.fetch_dataset(
            "Elspotprices", "2025-01-01", "2025-01-02", filter_dict={"PriceArea": ["DK1"]}
        )
    mock_get_warm.assert_not_called()
    assert warm_client.http_calls == 0
    assert warm_client.cache_hits == 1
    assert df1_cached["PriceArea"].tolist() == ["DK1"]

    # Different filter -> separate cache file (filter hash isolation)
    with patch.object(warm_client.session, "get", return_value=_mock_resp(200, json_payload=dk2_payload)) as mock_get2:
        df2 = warm_client.fetch_dataset(
            "Elspotprices", "2025-01-01", "2025-01-02", filter_dict={"PriceArea": ["DK2"]}
        )
    assert mock_get2.call_count == 1
    assert df2["PriceArea"].tolist() == ["DK2"]
    assert len(list(raw_dir.glob("Elspotprices_2025-01-01_2025-01-02_*.parquet"))) == 2
    assert list(raw_dir.glob("*.tmp")) == []

    # Different columns subset -> distinct cache files (never collide with columns=None or each other)
    p_none = warm_client._cache_path("Elspotprices", "2025-01-01", "2025-01-02", filter_dict={"PriceArea": ["DK1"]})
    p_cols_a = warm_client._cache_path(
        "Elspotprices", "2025-01-01", "2025-01-02",
        filter_dict={"PriceArea": ["DK1"]}, columns=["HourUTC", "PriceArea"],
    )
    p_cols_a_reordered = warm_client._cache_path(
        "Elspotprices", "2025-01-01", "2025-01-02",
        filter_dict={"PriceArea": ["DK1"]}, columns=["PriceArea", "HourUTC"],
    )
    p_cols_b = warm_client._cache_path(
        "Elspotprices", "2025-01-01", "2025-01-02",
        filter_dict={"PriceArea": ["DK1"]}, columns=["HourUTC", "PriceArea", "SpotPriceEUR"],
    )
    assert p_none != p_cols_a
    assert p_cols_a == p_cols_a_reordered
    assert p_cols_a != p_cols_b
    with pytest.raises(ValueError):
        warm_client._cache_path(
            "Elspotprices", "2025-01-01", "2025-01-02", filter_dict={"bad": float("nan")}
        )

    # Atomic write cleans up temporary file on failure
    fail_target = raw_dir / "FailDataset_2025-01-01_2025-01-02.parquet"
    with patch.object(pd.DataFrame, "to_parquet", side_effect=OSError("disk full")):
        with pytest.raises(OSError, match="disk full"):
            warm_client._atomic_write_parquet(df1, fail_target)
    assert not fail_target.exists()
    assert list(raw_dir.glob("*.tmp")) == []


def test_eds_client_retry_429_then_200(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = load_config()
    raw_dir = _setup_tmp_repo(tmp_path, monkeypatch)
    client = EDSClient(cfg, cache_dir=raw_dir)
    sleeps: list[float] = []
    ok_payload = {
        "total": 1,
        "records": [{"HourUTC": "2025-01-01T00:00:00", "PriceArea": "DK1", "SpotPriceEUR": 42.0}],
    }
    with (
        patch.object(
            client.session,
            "get",
            side_effect=[
                _mock_resp(429, headers={"Retry-After": "4"}),
                _mock_resp(200, json_payload=ok_payload),
            ],
        ) as mock_get,
        patch("dk_grid.data.eds_client.time.sleep", side_effect=sleeps.append),
    ):
        df = client.fetch_dataset("Elspotprices", "2025-01-01", "2025-01-02", use_cache=False)
    assert mock_get.call_count == 2
    assert client.http_calls == 2
    assert 4 in sleeps
    assert df["SpotPriceEUR"].tolist() == [42.0]


def test_eds_client_pagination_dedup_and_bounds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = load_config()
    raw_dir = _setup_tmp_repo(tmp_path, monkeypatch)

    # Exceeding MAX_RECORDS fails loudly
    capped_client = EDSClient(cfg, cache_dir=raw_dir, max_records=2, max_pages=5)
    too_many = {"total": 3, "records": [{"HourUTC": "2025-01-01T00:00:00", "PriceArea": "DK1"}]}
    with patch.object(capped_client.session, "get", return_value=_mock_resp(200, json_payload=too_many)):
        with pytest.raises(RuntimeError, match="MAX_RECORDS"):
            capped_client.fetch_dataset("Elspotprices", "2025-01-01", "2025-01-02", use_cache=False)

    # Exceeding MAX_PAGES fails loudly
    paged_client = EDSClient(cfg, cache_dir=raw_dir, max_records=100, max_pages=2)
    p1 = {"total": 3, "records": [{"HourUTC": "2025-01-01T00:00:00", "PriceArea": "DK1"}]}
    p2 = {"total": 3, "records": [{"HourUTC": "2025-01-01T01:00:00", "PriceArea": "DK1"}]}
    with patch.object(
        paged_client.session,
        "get",
        side_effect=[_mock_resp(200, json_payload=p1), _mock_resp(200, json_payload=p2)],
    ):
        with pytest.raises(RuntimeError, match="MAX_PAGES"):
            paged_client.fetch_dataset("Elspotprices", "2025-01-01", "2025-01-02", use_cache=False)

    # Clean pagination deduplicates (keep="last") and sorts by (HourUTC, PriceArea)
    ok_client = EDSClient(cfg, cache_dir=raw_dir, max_records=100, max_pages=5)
    ok_p1 = {
        "total": 3,
        "records": [
            {"HourUTC": "2025-01-01T01:00:00", "PriceArea": "DK1", "v": 2},
            {"HourUTC": "2025-01-01T00:00:00", "PriceArea": "DK1", "v": 1},
        ],
    }
    ok_p2 = {"total": 3, "records": [{"HourUTC": "2025-01-01T00:00:00", "PriceArea": "DK1", "v": 99}]}
    with patch.object(
        ok_client.session,
        "get",
        side_effect=[_mock_resp(200, json_payload=ok_p1), _mock_resp(200, json_payload=ok_p2)],
    ):
        df = ok_client.fetch_dataset("Elspotprices", "2025-01-01", "2025-01-02", use_cache=False)
    assert df["HourUTC"].tolist() == ["2025-01-01T00:00:00", "2025-01-01T01:00:00"]
    assert df["v"].tolist() == [99, 2]


# ---------------------------------------------------------------------------
# 2. EUR audit, DKK fallback & DKK-as-EUR rejection tests
# ---------------------------------------------------------------------------


def test_currency_audit_native_eur_fallback_and_dkk_confusion() -> None:
    cfg = load_config()
    erm_ii = 7.46038

    df_ok = pd.DataFrame(
        {
            "SpotPriceEUR": [50.0, 100.0, -20.0],
            "SpotPriceDKK": [50.0 * 7.460, 100.0 * 7.461, -20.0 * 7.459],
        }
    )
    eur_s, audit = audit_and_select_eur(df_ok, "SpotPriceEUR", "SpotPriceDKK", "Elspotprices", cfg)
    assert audit["ok"] is True
    assert audit["mode"] == "native_eur"
    assert audit["dkk_fallback_rows"] == 0
    assert np.allclose(eur_s.to_numpy(), [50.0, 100.0, -20.0])

    # DKK-only / missing EUR falls back via ERM II 7.46038
    df_fb = pd.DataFrame(
        {
            "SpotPriceEUR": [50.0, np.nan],
            "SpotPriceDKK": [50.0 * erm_ii, 100.0 * erm_ii],
        }
    )
    eur_fb, audit_fb = audit_and_select_eur(df_fb, "SpotPriceEUR", "SpotPriceDKK", "Elspotprices", cfg)
    assert audit_fb["dkk_fallback_rows"] == 1
    assert np.allclose(eur_fb.to_numpy(), [50.0, 100.0])

    # DKK mistakenly stored in EUR column -> ratio ~1.0 outside [7.2, 7.7] -> rejected
    df_bad = pd.DataFrame({"SpotPriceEUR": [373.0, 746.0], "SpotPriceDKK": [373.0, 746.0]})
    with pytest.raises(ValueError, match="DKK/EUR"):
        audit_and_select_eur(df_bad, "SpotPriceEUR", "SpotPriceDKK", "Elspotprices", cfg)


# ---------------------------------------------------------------------------
# 3. DST spring-forward/fall-back & cutover stitching tests
# ---------------------------------------------------------------------------


def test_day_ahead_dst_and_oct1_cutover_stitching() -> None:
    cfg = load_config()
    # Full synthetic 2025 hourly UTC spine for Elspotprices (2024-12-31 23:00Z = 2025-01-01 00:00 DK .. 2025-09-30 21:00Z = 23:00 DK)
    pre_utc = pd.date_range("2024-12-31 23:00", "2025-09-30 21:00", freq="h", tz="UTC")
    # Post-cutover 15-min UTC spine (from 2025-09-30 22:00Z = 2025-10-01 00:00 DK through end of year)
    post_utc = pd.date_range("2025-09-30 22:00", "2025-12-31 22:45", freq="15min", tz="UTC")

    pre_rows = []
    for ts in pre_utc:
        val = 10.0 if ts == pd.Timestamp("2025-03-30 00:00", tz="UTC") else (
            30.0 if ts == pd.Timestamp("2025-03-30 01:00", tz="UTC") else 40.0
        )
        for area in ("DK1", "DK2"):
            pre_rows.append(
                {
                    "HourUTC": ts.strftime("%Y-%m-%dT%H:%M:%S"),
                    "PriceArea": area,
                    "SpotPriceEUR": val if area == "DK1" else val + 5.0,
                    "SpotPriceDKK": (val if area == "DK1" else val + 5.0) * 7.46038,
                }
            )
    post_rows = []
    for ts in post_utc:
        # Fall-back 2025-10-26 02:00 DK occurs twice: 00:00Z (val 100) and 01:00Z (val 200) -> avg 150!
        if pd.Timestamp("2025-10-26 00:00", tz="UTC") <= ts < pd.Timestamp("2025-10-26 01:00", tz="UTC"):
            val = 100.0
        elif pd.Timestamp("2025-10-26 01:00", tz="UTC") <= ts < pd.Timestamp("2025-10-26 02:00", tz="UTC"):
            val = 200.0
        elif pd.Timestamp("2025-09-30 22:00", tz="UTC") <= ts < pd.Timestamp("2025-09-30 23:00", tz="UTC"):
            # First post-cutover hour: 2025-10-01 00:00 DK -> mean(10, 20, 30, 40) = 25
            val = float(10 * (ts.minute // 15 + 1))
        else:
            val = 60.0
        for area in ("DK1", "DK2"):
            post_rows.append(
                {
                    "TimeUTC": ts.strftime("%Y-%m-%dT%H:%M:%S"),
                    "PriceArea": area,
                    "DayAheadPriceEUR": val if area == "DK1" else val + 2.0,
                    "DayAheadPriceDKK": (val if area == "DK1" else val + 2.0) * 7.46038,
                }
            )

    out, meta = stitch_day_ahead_hourly(pd.DataFrame(pre_rows), pd.DataFrame(post_rows), cfg)
    assert len(out) == 8760
    assert out["dk1_price_da_eur_mwh"].isna().sum() == 0
    assert out["dk2_price_da_eur_mwh"].isna().sum() == 0

    by_ts = out.set_index("timestamp_dk")
    # Spring-forward 2025-03-30 02:00 interpolated midway between 10 and 30 = 20
    assert by_ts.loc[pd.Timestamp("2025-03-30 02:00"), "dk1_price_da_eur_mwh"] == pytest.approx(20.0)
    assert by_ts.loc[pd.Timestamp("2025-03-30 02:00"), "dst_flag"] == "dst_interp"
    # Cutover 2025-10-01 00:00 stitched from 15-min mean = 25.0
    assert by_ts.loc[pd.Timestamp("2025-10-01 00:00"), "dk1_price_da_eur_mwh"] == pytest.approx(25.0)
    assert by_ts.loc[pd.Timestamp("2025-10-01 00:00"), "da_source"] == "DayAheadPrices"
    assert by_ts.loc[pd.Timestamp("2025-09-30 23:00"), "da_source"] == "Elspotprices"
    # Fall-back 2025-10-26 02:00 averaged across 8 quarters -> (4*100 + 4*200)/8 = 150.0
    assert by_ts.loc[pd.Timestamp("2025-10-26 02:00"), "dk1_price_da_eur_mwh"] == pytest.approx(150.0)
    assert by_ts.loc[pd.Timestamp("2025-10-26 02:00"), "dst_flag"] == "dst_avg"
    assert meta["cutover_dst_avg_quarters"] == 8


def test_imbalance_march4_25_75_weighted_stitching() -> None:
    cfg = load_config()
    # 2025-03-04 12:00 DK (CET = UTC+1) == 2025-03-04 11:00 UTC.
    pre_rows = []
    for ts in pd.date_range("2025-03-04 10:00", "2025-03-04 11:00", freq="h", tz="UTC"):
        for area in ("DK1", "DK2"):
            val = 100.0 if ts == pd.Timestamp("2025-03-04 11:00", tz="UTC") else 50.0
            pre_rows.append(
                {
                    "HourUTC": ts.strftime("%Y-%m-%dT%H:%M:%S"),
                    "PriceArea": area,
                    "ImbalancePriceEUR": val,
                    "ImbalancePriceDKK": val * 7.46038,
                }
            )
    # New design starts 2025-03-04 12:15 DK == 2025-03-04 11:15 UTC (3 quarters in 12:00 DK hour: 20, 40, 60 -> mean 40)
    post_rows = []
    post_times = [
        ("2025-03-04 11:15", 20.0),
        ("2025-03-04 11:30", 40.0),
        ("2025-03-04 11:45", 60.0),
        ("2025-03-04 12:00", 80.0),
        ("2025-03-04 12:15", 80.0),
        ("2025-03-04 12:30", 80.0),
        ("2025-03-04 12:45", 80.0),
    ]
    for ts_str, val in post_times:
        for area in ("DK1", "DK2"):
            post_rows.append(
                {
                    "TimeUTC": ts_str.replace(" ", "T") + ":00",
                    "PriceArea": area,
                    "ImbalancePriceEUR": val,
                    "ImbalancePriceDKK": val * 7.46038,
                }
            )
    spine = pd.date_range("2025-03-04 11:00", "2025-03-04 13:00", freq="h")
    out, meta = stitch_imbalance_hourly(pd.DataFrame(pre_rows), pd.DataFrame(post_rows), cfg, spine=spine)
    by_ts = out.set_index("timestamp_dk")
    # 25% of 100.0 + 75% of mean(20, 40, 60) = 25.0 + 30.0 = 55.0
    assert by_ts.loc[pd.Timestamp("2025-03-04 12:00"), "dk1_imbalance_eur_mwh"] == pytest.approx(55.0)
    assert by_ts.loc[pd.Timestamp("2025-03-04 12:00"), "imbalance_source"] == "stitched_25_75"
    assert by_ts.loc[pd.Timestamp("2025-03-04 11:00"), "imbalance_source"] == "RegulatingBalancePowerdata"
    assert by_ts.loc[pd.Timestamp("2025-03-04 13:00"), "imbalance_source"] == "ImbalancePrice"
    assert meta["overlap_hours"] == 1
    # Imbalance cutover overlap must not be mislabeled as a DST avg hour
    assert meta["dst_avg_hours"] == []


def test_reindex_gap_guard_and_unified_dst_flags() -> None:
    spine = pd.date_range("2025-03-30 00:00", periods=8, freq="h")
    # 3-hour contiguous interior gap exceeds default max_gap_hours=2 -> ValueError
    s_big_gap = pd.Series([10.0, 20.0, 30.0, 40.0, 50.0], index=[spine[0], spine[1], spine[5], spine[6], spine[7]])
    with pytest.raises(ValueError, match="max_interp_gap_hours=2"):
        _reindex_and_interpolate_area(s_big_gap, spine, "test_big_gap")

    # Leading/trailing boundary NaN rejected (no silent bfill/ffill)
    s_lead = pd.Series([10.0, 20.0], index=[spine[1], spine[2]])
    with pytest.raises(ValueError, match="Boundary NaN"):
        _reindex_and_interpolate_area(s_lead, spine[:3], "test_lead")
    s_trail = pd.Series([10.0, 20.0], index=[spine[0], spine[1]])
    with pytest.raises(ValueError, match="Boundary NaN"):
        _reindex_and_interpolate_area(s_trail, spine[:3], "test_trail")

    # 1-hour interior gap interpolates cleanly
    s_ok = pd.Series([10.0, 30.0], index=[spine[1], spine[3]])
    vals, missing = _reindex_and_interpolate_area(s_ok, spine[1:4], "test_ok")
    assert vals.tolist() == [10.0, 20.0, 30.0]
    assert missing == [spine[2]]

    # Unified flag merges across tables/zones with priority dst_avg > dst_interp > gap_interp > ok
    flags = merge_dst_flags(
        spine,
        dst_avg_hours={"2025-03-30 05:00"},
        missing_hours_all={"2025-03-30 02:00", "2025-03-30 04:00", "2025-03-30 05:00"},
    )
    assert flags.tolist() == ["ok", "ok", "dst_interp", "ok", "gap_interp", "dst_avg", "ok", "ok"]


def test_verify_pcs_energy_balance_confirms_plus_is_import() -> None:
    raw = pd.DataFrame(
        {
            "PriceArea": ["DK1", "DK2"],
            "OffshoreWindGe100MW_MWh": [1500.0, 500.0],
            "GrossConsumptionMWh": [1200.0, 800.0],
            "ExchangeGreatBelt_MWh": [-300.0, 295.0],
            "ExchangeGE_MWh": [0.0, 5.0],
        }
    )
    res = verify_pcs_energy_balance(raw)
    assert res["sign_confirmed"] == "plus_is_import"
    assert res["median_abs_resid_if_plus_import_mwh"] == pytest.approx(0.0)
    assert res["median_abs_resid_if_plus_export_mwh"] == pytest.approx(600.0)


# ---------------------------------------------------------------------------
# 4. Great Belt sign, bounds, loss & wind-surplus correlation audit tests
# ---------------------------------------------------------------------------


def test_audit_great_belt_sign_bounds_loss_and_correlation() -> None:
    n = 48
    surplus = np.linspace(-600.0, 1200.0, n)
    flow_mw = np.clip(0.45 * surplus, -550.0, 580.0)
    # Physical sign: + = import into PriceArea, so DK1 exports (-flow) when flow>=0 and DK2 exports (flow<0) otherwise
    dk1_ex = np.where(flow_mw >= 0, -flow_mw, -flow_mw * 0.98)
    dk2_ex = np.where(flow_mw >= 0, flow_mw * 0.98, flow_mw)
    df = pd.DataFrame(
        {
            "dk1_wind_mw": 2000.0 + surplus,
            "dk1_load_mw": 2000.0,
            "gb_dk1_exchange_mwh": dk1_ex,
            "gb_dk2_exchange_mwh": dk2_ex,
            "gb_flow_mw": -dk1_ex,
            "gb_implied_loss_mw": np.abs(dk1_ex + dk2_ex),
        }
    )
    res = audit_great_belt(df)
    assert res["bounds_ok"] is True
    assert res["anti_sign_match_rate"] == pytest.approx(1.0)
    assert res["corr_with_dk1_wind_surplus"] > 0.9
    assert res["mean_loss_pct"] == pytest.approx(2.0, abs=0.05)

    # Symmetric sending-end >600 MW check also counts DK2 -> DK1 sending >600 MW
    df_rev = pd.DataFrame(
        {
            "dk1_wind_mw": [1000.0, 1000.0],
            "dk1_load_mw": [2000.0, 2000.0],
            "gb_dk1_exchange_mwh": [595.0, -605.0],
            "gb_dk2_exchange_mwh": [-605.0, 595.0],
            "gb_flow_mw": [-595.0, 605.0],
            "gb_implied_loss_mw": [10.0, 10.0],
        }
    )
    assert audit_great_belt(df_rev)["gb_hours_gt_600mw_sending"] == 2


# ---------------------------------------------------------------------------
# 5. Storm-week selector unit invariant test
# ---------------------------------------------------------------------------


def test_select_storm_week_168h_contiguous_and_single_peak() -> None:
    spine = pd.date_range("2025-01-01 00:00", periods=24 * 20, freq="h")
    n = len(spine)
    wind_dk1 = np.full(n, 800.0)
    load_dk1 = np.full(n, 2000.0)
    da_dk1 = np.full(n, 60.0)
    imb_dk1 = np.full(n, 60.0)
    gb_flow = np.full(n, 100.0)
    # Inject an unmistakable storm week on days 10..16 (hours 240..407)
    wind_dk1[240:408] = 3200.0
    wind_dk1[300] = 4200.0
    da_dk1[240:408] = -15.0
    da_dk1[300] = -45.0
    imb_dk1[240:408] = np.where(np.arange(168) % 2 == 0, -90.0, 220.0)
    gb_flow[240:408] = 560.0
    gb_flow[300] = 595.0

    df = pd.DataFrame(
        {
            "timestamp_dk": spine,
            "dst_flag": "ok",
            "dk1_wind_mw": wind_dk1,
            "dk1_load_mw": load_dk1,
            "dk1_wind_penetration_pct": 100.0 * wind_dk1 / load_dk1,
            "dk2_wind_mw": 500.0,
            "dk2_load_mw": 1500.0,
            "dk2_wind_penetration_pct": 100.0 * 500.0 / 1500.0,
            "dk1_price_da_eur_mwh": da_dk1,
            "dk2_price_da_eur_mwh": da_dk1 + 5.0,
            "dk1_imbalance_eur_mwh": imb_dk1,
            "dk2_imbalance_eur_mwh": imb_dk1 + 5.0,
            "gb_flow_mw": gb_flow,
        }
    )
    storm_df, meta = select_storm_week(df)
    assert len(storm_df) == 168
    assert storm_df["hour_idx"].tolist() == list(range(168))
    assert int(storm_df["is_peak_stress_hour"].sum()) == 1
    assert storm_df.iloc[0]["timestamp_dk"] == pd.Timestamp("2025-01-11 00:00")
    peak_row = storm_df.loc[storm_df["is_peak_stress_hour"]].iloc[0]
    assert peak_row["timestamp_dk"] == spine[300]
    assert meta["dk1_max_wind_penetration_pct"] > 100.0


# ---------------------------------------------------------------------------
# 6. Persisted 2025 output invariants (checked against real repo artifacts)
# ---------------------------------------------------------------------------


def test_persisted_2025_parquets_invariants() -> None:
    year_path = REPO_ROOT / "data" / "processed" / "dk_year_2025_hourly.parquet"
    storm_path = REPO_ROOT / "data" / "processed" / "dk_storm_week_2025.parquet"
    assert year_path.exists(), f"Missing {year_path.name}; run python -m dk_grid.data.cleaning"
    assert storm_path.exists(), f"Missing {storm_path.name}; run python -m dk_grid.data.cleaning"

    total_bytes = year_path.stat().st_size + storm_path.stat().st_size
    assert year_path.stat().st_size < 1_000_000, f"Yearly parquet too large: {year_path.stat().st_size}"
    assert total_bytes < 2_000_000, f"Processed parquets exceed 2 MB: {total_bytes}"

    yr = pd.read_parquet(year_path)
    expected_spine = pd.date_range("2025-01-01 00:00", "2025-12-31 23:00", freq="h")
    assert len(yr) == 8760
    assert yr.isna().sum().sum() == 0
    assert yr["timestamp_dk"].dt.tz is None
    assert yr["timestamp_dk"].equals(pd.Series(expected_spine, name="timestamp_dk"))

    required_cols = {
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
    }
    assert required_cols <= set(yr.columns)

    # DST flags verified
    assert int((yr["dst_flag"] == "dst_interp").sum()) == 1
    assert int((yr["dst_flag"] == "dst_avg").sum()) == 1
    assert yr.loc[yr["timestamp_dk"] == pd.Timestamp("2025-03-30 02:00"), "dst_flag"].iloc[0] == "dst_interp"
    assert yr.loc[yr["timestamp_dk"] == pd.Timestamp("2025-10-26 02:00"), "dst_flag"].iloc[0] == "dst_avg"

    # Great Belt sign, physical bounds, loss sign & price-spread direction invariants.
    # Note: empirical 2025 corr(gb_flow_mw, dk1_wind_surplus) is -0.2884 because DK1 acts
    # as a continental transit corridor (exporting to GB/NO/NL) during high-wind hours;
    # sign convention is proven by PCS energy balance (1.415 vs 1369.9 MWh), 100% loss sign,
    # and positive DA price-spread correlation (corr > 0.2).
    gb_audit = audit_great_belt(yr)
    assert gb_audit["bounds_ok"] is True
    assert gb_audit["anti_sign_match_rate"] >= 0.99
    assert gb_audit["pct_active_loss_physical_sign"] >= 99.0
    assert gb_audit["corr_with_price_spread_dk2_minus_dk1"] > 0.2
    assert gb_audit["mean_gb_flow_dk2_pricier_10eur"] > 0.0
    assert gb_audit["mean_gb_flow_dk1_pricier_10eur"] < 0.0
    assert math.isfinite(gb_audit["corr_with_dk1_wind_surplus"])

    # Cutover & additive component consistency
    assert int((yr["imbalance_source"] == "stitched_25_75").sum()) == 1
    assert int((yr["da_source"] == "Elspotprices").sum()) == 6552
    assert int((yr["da_source"] == "DayAheadPrices").sum()) == 2208
    assert np.allclose(yr["dk1_wind_mw"], yr["dk1_offshore_wind_mw"] + yr["dk1_onshore_wind_mw"], atol=1e-6)
    assert np.allclose(yr["gb_flow_mw"], -yr["gb_dk1_exchange_mwh"], atol=1e-6)
    # Ensure no negative-zero artifacts (-0.0) remain in gb_flow_mw
    assert not bool(np.any(np.signbit(yr["gb_flow_mw"].to_numpy(dtype=float)) & (yr["gb_flow_mw"].to_numpy(dtype=float) == 0.0)))

    # Storm week 168h invariants
    sw = pd.read_parquet(storm_path)
    assert len(sw) == 168
    assert sw.isna().sum().sum() == 0
    assert sw["hour_idx"].tolist() == list(range(168))
    assert int(sw["timestamp_dk"].iloc[0].hour) == 0
    assert int(sw["timestamp_dk"].iloc[-1].hour) == 23
    diffs = sw["timestamp_dk"].diff().dropna()
    assert (diffs == pd.Timedelta(hours=1)).all()
    assert int(sw["is_peak_stress_hour"].sum()) == 1
    assert float(sw["dk1_wind_penetration_pct"].max()) > 100.0
    assert int(((sw["dk1_price_da_eur_mwh"] < 0) | (sw["dk2_price_da_eur_mwh"] < 0)).sum()) > 0
    assert int(((sw["dk1_imbalance_eur_mwh"] < 0) | (sw["dk2_imbalance_eur_mwh"] < 0)).sum()) > 0
    assert float(sw["gb_flow_mw"].abs().mean()) > 100.0
