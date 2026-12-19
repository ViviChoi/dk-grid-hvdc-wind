"""Task 1 environment, security guard, mocked HTTP, config, transformer parity, and dual-island smoke tests."""

from __future__ import annotations

import copy
import math
import re
import tomllib
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from pathlib import Path
from unittest.mock import MagicMock, patch

import pandapower as pp
import pypsa
import pytest

from dk_grid.config import REPO_ROOT, load_config, load_eds_schema, resolve_within_repo
from dk_grid.smoke_check import (
    MAX_RETRY_AFTER_SECONDS,
    PoliteEdsSession,
    _add_pp_trafo_to_pypsa,
    parse_retry_after,
    run_pypsa_dual_island_smoke,
    validate_dataset_name,
    validate_eds_base_url,
)

EXPECTED_WEB_PACKAGES = {"numpy", "pandas", "plotly", "pyarrow", "streamlit"}
PEP440_EXACT_RE = re.compile(r"([A-Za-z0-9_.-]+)==([0-9]+(?:\.[0-9]+)*)")


def _make_mock_response(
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


def test_requirements_txt_strict_five_package_allowlist() -> None:
    req_path = REPO_ROOT / "requirements.txt"
    with req_path.open("r", encoding="utf-8") as fh:
        lines = [ln.strip() for ln in fh if ln.strip() and not ln.strip().startswith("#")]
    assert len(lines) == 5, f"Expected 5 lines in requirements.txt, got {lines}"
    seen: dict[str, str] = {}
    for ln in lines:
        assert not ln.startswith("-"), f"Directive disallowed in requirements.txt: {ln}"
        match = PEP440_EXACT_RE.fullmatch(ln)
        assert match is not None, f"Line is not exact PEP-440 pin: {ln}"
        pkg = match.group(1).lower()
        assert pkg not in seen, f"Duplicate package in requirements.txt: {pkg}"
        seen[pkg] = match.group(2)
    assert set(seen.keys()) == EXPECTED_WEB_PACKAGES


def test_requirements_pipeline_txt_exact_pins_no_web_duplicates() -> None:
    req_path = REPO_ROOT / "requirements-pipeline.txt"
    with req_path.open("r", encoding="utf-8") as fh:
        lines = [ln.strip() for ln in fh if ln.strip() and not ln.strip().startswith("#")]
    pkgs: set[str] = set()
    for ln in lines:
        match = PEP440_EXACT_RE.fullmatch(ln)
        assert match is not None, f"Pipeline requirement not exact-pinned: {ln}"
        pkg = match.group(1).lower()
        assert pkg not in pkgs, f"Duplicate pipeline package: {pkg}"
        pkgs.add(pkg)
    assert pkgs.isdisjoint(EXPECTED_WEB_PACKAGES)
    assert {"pypsa", "pandapower", "linopy", "highspy", "scipy", "requests", "pytest", "pyyaml"} <= pkgs


def test_pyproject_toml_zero_runtime_dependencies() -> None:
    pyproject_path = REPO_ROOT / "pyproject.toml"
    with pyproject_path.open("rb") as fh:
        data = tomllib.load(fh)
    assert data["project"]["dependencies"] == []
    assert data["project"]["license"] == "MIT"
    assert data["project"]["requires-python"] == ">=3.11,<3.12"
    assert any("setuptools>=77.0" in req for req in data["build-system"]["requires"])


def test_config_and_verified_eds_schema_structure() -> None:
    cfg = load_config()
    assert cfg["currency"]["erm_ii_dkk_per_eur"] == pytest.approx(7.46038)
    lo = float(cfg["currency"]["dkk_eur_min"])
    hi = float(cfg["currency"]["dkk_eur_max"])
    assert lo == pytest.approx(7.2)
    assert hi == pytest.approx(7.7)
    assert cfg["great_belt_hvdc"]["p_nom_mw"] == pytest.approx(600.0)
    assert cfg["great_belt_hvdc"]["efficiency"] == pytest.approx(0.975)
    assert cfg["great_belt_hvdc"]["contingency_levels_mw"] == [600.0, 300.0, 0.0]
    assert cfg["bess"]["degradation_costs_eur_per_mwh"] == [20.0, 0.0]
    assert cfg["optimization"]["solver"] == "highs"

    schema = load_eds_schema()
    assert schema["base_url"] == "https://api.energidataservice.dk"
    ds = schema["datasets"]
    assert ds["day_ahead_pre_cutover"]["name"] == "Elspotprices"
    assert ds["day_ahead_post_cutover"]["name"] == "DayAheadPrices"
    assert ds["production_consumption_great_belt"]["name"] == "ProductionConsumptionSettlement"
    assert ds["production_consumption_great_belt"]["great_belt_col"] == "ExchangeGreatBelt_MWh"
    assert ds["imbalance_pre_cutover"]["name"] == "RegulatingBalancePowerdata"
    assert ds["imbalance_post_cutover"]["name"] == "ImbalancePrice"
    for key in [
        "day_ahead_pre_cutover",
        "day_ahead_post_cutover",
        "imbalance_pre_cutover",
        "imbalance_post_cutover",
    ]:
        audit = ds[key]["currency_audit"]
        assert audit["ok"] is True
        assert lo <= float(audit["min"]) <= float(audit["median"]) <= float(audit["max"]) <= hi
        assert float(audit["erm_ii_ref"]) == pytest.approx(7.46038)

    sign = schema["great_belt_sign_convention"]
    assert sign["primary_dataset"] == "ProductionConsumptionSettlement"
    assert sign["source_column"] == "ExchangeGreatBelt_MWh"
    assert "-DK1.ExchangeGreatBelt_MWh" in sign["model_flow_definition"]
    assert -600.0 <= float(sign["verified_dk1_min_mwh"]) <= float(sign["verified_dk1_max_mwh"]) <= 600.0
    assert -600.0 <= float(sign["verified_dk2_min_mwh"]) <= float(sign["verified_dk2_max_mwh"]) <= 600.0


def test_resolve_within_repo_blocks_traversal_and_symlink(tmp_path: Path) -> None:
    assert resolve_within_repo("config.yaml") == (REPO_ROOT / "config.yaml").resolve()
    with pytest.raises(ValueError):
        resolve_within_repo("../outside.txt")
    with pytest.raises(ValueError):
        resolve_within_repo(f"../{REPO_ROOT.name}_x/evil.txt")
    with pytest.raises(ValueError):
        resolve_within_repo("/etc/passwd")

    root = tmp_path / "repo"
    outside = tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    secret = outside / "secret.txt"
    secret.write_text("nope", encoding="utf-8")
    link = root / "escape_link"
    link.symlink_to(secret)
    with pytest.raises(ValueError):
        resolve_within_repo(link, base_dir=root)


@pytest.mark.parametrize(
    "bad_url",
    [
        "",
        "http://api.energidataservice.dk",
        "https://evil.example.com",
        "https://api.energidataservice.dk.evil.com",
        "https://api.energidataservice.dk:8443",
        "https://user:pass@api.energidataservice.dk",
        "https://@api.energidataservice.dk",
        "https://api.energidataservice.dk?x=1",
        "https://api.energidataservice.dk#frag",
        "https://api.energidataservice.dk/dataset/Foo",
        "https://api.energidataservice.dk\n",
    ],
)
def test_validate_eds_base_url_rejects_unsafe(bad_url: str) -> None:
    with pytest.raises(ValueError):
        validate_eds_base_url(bad_url)


def test_validate_eds_base_url_accepts_canonical() -> None:
    assert validate_eds_base_url("https://api.energidataservice.dk") == "https://api.energidataservice.dk"
    assert validate_eds_base_url("https://api.energidataservice.dk/") == "https://api.energidataservice.dk"


def test_polite_eds_session_fails_closed_on_allowed_hosts() -> None:
    base_cfg = load_config()
    for bad_hosts in [["api.energidataservice.dk", "evil.example.com"], [], ["evil.example.com"]]:
        cfg = copy.deepcopy(base_cfg)
        cfg["eds"]["allowed_hosts"] = bad_hosts
        with pytest.raises(ValueError):
            PoliteEdsSession(cfg)
    with pytest.raises(ValueError):
        validate_eds_base_url(
            "https://evil.example.com",
            allowed_hosts=frozenset({"evil.example.com"}),
        )


@pytest.mark.parametrize(
    "bad_name",
    ["", "../x", "Foo/Bar", "Foo?limit=1", "Foo#a", "Foo Bar", "ÆØÅ", "Elspotprices\n"],
)
def test_validate_dataset_name_rejects_unsafe(bad_name: str) -> None:
    with pytest.raises(ValueError):
        validate_dataset_name(bad_name)


def test_validate_dataset_name_accepts_valid() -> None:
    assert validate_dataset_name("ProductionConsumptionSettlement") == "ProductionConsumptionSettlement"
    assert validate_dataset_name("CountertradeIntraday_v2") == "CountertradeIntraday_v2"


def test_parse_retry_after_bounds_ascii_and_http_date() -> None:
    assert parse_retry_after(None) == 0
    assert parse_retry_after("") == 0
    assert parse_retry_after("15") == 15
    assert parse_retry_after(str(MAX_RETRY_AFTER_SECONDS)) == MAX_RETRY_AFTER_SECONDS
    with pytest.raises(RuntimeError):
        parse_retry_after(str(MAX_RETRY_AFTER_SECONDS + 1))
    with pytest.raises(RuntimeError):
        parse_retry_after("9999999")
    for bad in ["١٢٣", "²", "-5", "abc", "12.5", "9" * 11, "Not, a valid HTTP date"]:
        with pytest.raises(ValueError):
            parse_retry_after(bad)

    # Valid HTTP-date <= cap
    soon = format_datetime(datetime.now(timezone.utc) + timedelta(seconds=30), usegmt=True)
    wait_soon = parse_retry_after(soon)
    assert 1 <= wait_soon <= 40

    # Over-cap HTTP-date > 360s
    far = format_datetime(datetime.now(timezone.utc) + timedelta(seconds=MAX_RETRY_AFTER_SECONDS + 60), usegmt=True)
    with pytest.raises(RuntimeError):
        parse_retry_after(far)


def test_polite_eds_session_mocked_http_guards() -> None:
    cfg = load_config()
    client = PoliteEdsSession(cfg)

    # Unsafe paths rejected before any HTTP call.
    for bad_path in ["//evil.com/x", "/dataset\\Foo", "/dataset/../meta", "meta/dataset", "/meta\n"]:
        with pytest.raises(ValueError):
            client.get_json(bad_path)

    # 302 redirect refused loudly.
    with patch.object(client.session, "get", return_value=_make_mock_response(302, headers={"Location": "https://evil.example.com"})):
        with pytest.raises(RuntimeError, match="Redirect HTTP 302"):
            client.get_json("/meta/dataset")

    # 429 then 200 retries cleanly with bounded wait (mocked sleep).
    sleeps: list[float] = []
    client._last_request_ts = 0.0
    with (
        patch.object(
            client.session,
            "get",
            side_effect=[
                _make_mock_response(429, headers={"Retry-After": "5"}),
                _make_mock_response(200, json_payload={"records": []}),
            ],
        ) as mock_get,
        patch("dk_grid.smoke_check.time.sleep", side_effect=sleeps.append),
    ):
        payload = client.get_json("/dataset/Elspotprices")
    assert payload == {"records": []}
    assert mock_get.call_count == 2
    assert mock_get.call_args.kwargs["allow_redirects"] is False
    assert 5 in sleeps

    # 503 then 200 retries cleanly too.
    client._last_request_ts = 0.0
    with (
        patch.object(
            client.session,
            "get",
            side_effect=[
                _make_mock_response(503, headers={"Retry-After": "3"}),
                _make_mock_response(200, json_payload=[{"ok": True}]),
            ],
        ),
        patch("dk_grid.smoke_check.time.sleep"),
    ):
        assert client.get_json("/meta/dataset") == [{"ok": True}]

    # Non-dict/list JSON root rejected loudly.
    for scalar in ["hello", 123, True, None]:
        client._last_request_ts = 0.0
        with patch.object(client.session, "get", return_value=_make_mock_response(200, json_payload=scalar)):
            with pytest.raises(RuntimeError, match="Unexpected JSON root type"):
                client.get_json("/meta/dataset")


def test_transformer_iron_and_magnetizing_losses_parity() -> None:
    """Verify _add_pp_trafo_to_pypsa matches pandapower.runpp for non-zero pfe_kw and i0_percent."""
    net_pp = pp.create_empty_network(f_hz=50.0, sn_mva=100.0)
    b0 = pp.create_bus(net_pp, vn_kv=110.0)
    b1 = pp.create_bus(net_pp, vn_kv=20.0)
    pp.create_ext_grid(net_pp, b0, vm_pu=1.02)
    pp.create_load(net_pp, b1, p_mw=30.0, q_mvar=10.0)
    pp.create_transformer_from_parameters(
        net_pp,
        hv_bus=b0,
        lv_bus=b1,
        sn_mva=40.0,
        vn_hv_kv=110.0,
        vn_lv_kv=20.0,
        vkr_percent=0.5,
        vk_percent=10.0,
        pfe_kw=80.0,
        i0_percent=0.6,
        shift_degree=0.0,
    )
    pp.runpp(net_pp, numba=False, trafo_model="pi")

    scale = 2.0
    nt = pypsa.Network()
    nt.set_snapshots(["t0"])
    nt.add("Bus", "T_b0", v_nom=110.0, carrier="AC", v_mag_pu_set=1.02)
    nt.add("Bus", "T_b1", v_nom=20.0, carrier="AC")
    nt.add("Generator", "T_G0", bus="T_b0", control="Slack", p_nom=1000.0, p_min_pu=0.0)
    nt.add("Load", "T_L1", bus="T_b1", p_set=30.0 * scale, q_set=10.0 * scale)
    _add_pp_trafo_to_pypsa(
        nt,
        tname="T_TR0",
        row=net_pp.trafo.iloc[0],
        bus_names={0: "T_b0", 1: "T_b1"},
        base_mva=float(net_pp.sn_mva),
        scale=scale,
        trafo_s_nom_base=80.0,
    )
    res = nt.pf()
    assert bool(res["converged"].to_numpy().all())

    dv = abs(float(nt.buses_t.v_mag_pu.loc["t0", "T_b1"]) - float(net_pp.res_bus.loc[1, "vm_pu"]))
    dp = abs(float(nt.transformers_t.p0.loc["t0", "T_TR0"]) / scale - float(net_pp.res_trafo.loc[0, "p_hv_mw"]))
    dq = abs(float(nt.transformers_t.q0.loc["t0", "T_TR0"]) / scale - float(net_pp.res_trafo.loc[0, "q_hv_mvar"]))
    assert math.isfinite(dv) and dv < 1e-6
    assert math.isfinite(dp) and dp < 1e-4
    assert math.isfinite(dq) and dq < 1e-4


def test_pypsa_dual_island_hvdc_sclopf_and_dual_slack_ac_pf() -> None:
    res = run_pypsa_dual_island_smoke()
    assert res["case14_parity"]["f_hz_used"] == pytest.approx(60.0)
    assert res["case14_parity"]["max_dv_pu"] < 1e-6
    assert res["case14_parity"]["max_dp_mw"] < 1e-4
    assert res["num_sub_networks"] == 2
    assert list(res["slack_counts"].values()) == [1, 1]
    assert res["sclopf_status"] == ["ok", "optimal"]
    assert res["min_gen_p_mw"] >= -1e-6
    # Both Great Belt HVDC directions actively exercised with zero loop flow and exact 0.975 lossy ratio.
    assert max(res["gb_p12_mw"]) > 10.0
    assert max(res["gb_p21_mw"]) > 10.0
    assert min(res["gb_net_mw"]) < -10.0
    assert max(res["gb_net_mw"]) > 10.0
    assert res["gb_max_simultaneous_mw"] < 1e-4
    assert res["gb_max_eff_ratio_err"] < 1e-4
    assert max(abs(x) for x in res["gb_net_mw"]) <= 600.0 + 1e-4
    assert res["ac_pf_converged_rate"] == pytest.approx(1.0)
    assert 0.85 <= res["ac_pf_v_min_pu"] <= res["ac_pf_v_max_pu"] <= 1.15


def test_no_local_user_home_paths_in_tracked_deliverables() -> None:
    # Match actual user-home paths (e.g. /<home-root>/<username>/...) without false-positiving
    # on policy prose mentioning the root prefix alone in docs/PLAN.md.
    user_path_re = re.compile(r"/" + r"Users" + r"/[A-Za-z0-9._-]+")
    targets: list[Path] = [
        REPO_ROOT / "LICENSE",
        REPO_ROOT / "Makefile",
        REPO_ROOT / "pyproject.toml",
        REPO_ROOT / "requirements.txt",
        REPO_ROOT / "requirements-pipeline.txt",
        REPO_ROOT / "config.yaml",
    ]
    for folder in ["config", "src", "docs", "reports", "tests"]:
        base = REPO_ROOT / folder
        if base.exists():
            targets.extend(p for p in base.rglob("*") if p.is_file() and "__pycache__" not in p.parts)
    leaks = [
        str(p.relative_to(REPO_ROOT))
        for p in targets
        if user_path_re.search(p.read_text(encoding="utf-8", errors="ignore"))
    ]
    assert leaks == [], f"Forbidden local absolute user path found in: {leaks}"
