"""Task 1 environment, security guard, config, and PyPSA dual-island smoke tests."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

import pytest

from dk_grid.config import REPO_ROOT, load_config, load_eds_schema, resolve_within_repo
from dk_grid.smoke_check import (
    MAX_RETRY_AFTER_SECONDS,
    parse_retry_after,
    run_pypsa_dual_island_smoke,
    validate_dataset_name,
    validate_eds_base_url,
)

EXPECTED_WEB_PACKAGES = {"numpy", "pandas", "plotly", "pyarrow", "streamlit"}
PEP440_EXACT_RE = re.compile(r"([A-Za-z0-9_.-]+)==([0-9]+(?:\.[0-9]+)*)")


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
        assert ds[key]["currency_audit"]["ok"] is True


def test_resolve_within_repo_blocks_traversal() -> None:
    assert resolve_within_repo("config.yaml") == (REPO_ROOT / "config.yaml").resolve()
    with pytest.raises(ValueError):
        resolve_within_repo("../outside.txt")
    with pytest.raises(ValueError):
        resolve_within_repo("/etc/passwd")


@pytest.mark.parametrize(
    "bad_url",
    [
        "",
        "http://api.energidataservice.dk",
        "https://evil.example.com",
        "https://api.energidataservice.dk:8443",
        "https://user:pass@api.energidataservice.dk",
        "https://api.energidataservice.dk?x=1",
        "https://api.energidataservice.dk#frag",
        "https://api.energidataservice.dk/dataset/Foo",
    ],
)
def test_validate_eds_base_url_rejects_unsafe(bad_url: str) -> None:
    with pytest.raises(ValueError):
        validate_eds_base_url(bad_url)


def test_validate_eds_base_url_accepts_canonical() -> None:
    assert validate_eds_base_url("https://api.energidataservice.dk") == "https://api.energidataservice.dk"
    assert validate_eds_base_url("https://api.energidataservice.dk/") == "https://api.energidataservice.dk"


@pytest.mark.parametrize("bad_name", ["", "../x", "Foo/Bar", "Foo?limit=1", "Foo#a", "Foo Bar", "ÆØÅ"])
def test_validate_dataset_name_rejects_unsafe(bad_name: str) -> None:
    with pytest.raises(ValueError):
        validate_dataset_name(bad_name)


def test_validate_dataset_name_accepts_valid() -> None:
    assert validate_dataset_name("ProductionConsumptionSettlement") == "ProductionConsumptionSettlement"
    assert validate_dataset_name("CountertradeIntraday_v2") == "CountertradeIntraday_v2"


def test_parse_retry_after_bounds_and_ascii_only() -> None:
    assert parse_retry_after(None) == 0
    assert parse_retry_after("") == 0
    assert parse_retry_after("15") == 15
    assert parse_retry_after(str(MAX_RETRY_AFTER_SECONDS)) == MAX_RETRY_AFTER_SECONDS
    with pytest.raises(RuntimeError):
        parse_retry_after(str(MAX_RETRY_AFTER_SECONDS + 1))
    with pytest.raises(RuntimeError):
        parse_retry_after("9999999")
    for bad in ["١٢٣", "²", "-5", "abc", "12.5"]:
        with pytest.raises(ValueError):
            parse_retry_after(bad)


def test_pypsa_dual_island_hvdc_sclopf_and_dual_slack_ac_pf() -> None:
    res = run_pypsa_dual_island_smoke()
    assert res["num_sub_networks"] == 2
    assert list(res["slack_counts"].values()) == [1, 1]
    assert res["sclopf_status"] == ["ok", "optimal"]
    assert res["gb_max_simultaneous_mw"] < 1e-4
    assert res["gb_max_eff_ratio_err"] < 1e-4
    assert max(abs(x) for x in res["gb_net_mw"]) > 10.0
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
