# Architecture Decision Records & Deviations

> Tracks deliberate engineering decisions, modeling approximations, and empirical API findings.

## ADR-001: Stylized `2 × IEEE 14-Bus` Scaling & Explicit `pandapower` → `PyPSA` Mapping
- **Context:** Energinet does not publish full nodal 400/150 kV SCADA grid topology or impedances. Additionally, `pypsa.Network.import_from_pandapower_net()` (PyPSA 1.2.4) is marked beta, raises `ValueError: Names for Load must be unique.` on `pandapower.networks.case14()`, omits shunt impedances and transformer tap positions, and emits pandas `FutureWarning`s.
- **Decision:** Build each asynchronous AC island (`DK1_*`, `DK2_*`) via an explicit, unit-verified mapper from `pandapower.networks.case14()` tables (`bus`, `line`, `trafo`, `shunt`, `load`, `gen`, `ext_grid`), scaling power/thermal ratings by `10×` (`DK1`, `2,590 MW` base peak) and `7×` (`DK2`, `1,813 MW` base peak) while scaling line impedances `r, x` by `1/scale`, charging susceptance `b` using `case14()`'s native `f_hz = 60.0` (preserving IEEE-14's exact p.u. `b_pu` instead of shrinking by `50/60`), transformer `r, x` by `* ratio_to_base` and magnetizing `g, b` by `/ ratio_to_base` (matching PyPSA's `s_nom` normalization), and shunt admittances `g, b = MVAr * scale / vn_kv^2` (yielding Siemens on PyPSA's 1 MVA internal base). Slack generators enforce `p_min_pu = 0.0` (matching `case14.ext_grid.min_p_mw` and preventing paid-sink phantom profits in LP/MILP). Replace MATPOWER's `9,900 MVA` placeholder thermal ratings with finite Danish-scale line/transformer limits.
- **Verification:** At `scale = 1.0`, PyPSA `n.pf()` matches `pandapower.runpp(case14(), numba=False)` to solver precision (`max_dv_pu = 6.20e-12 p.u.`, `max_dp_mw = 4.59e-9 MW`; documented in `reports/phase_0.md`). Synthetic non-zero `pfe_kw`/`i0_percent` transformer parity is unit-tested in `tests/test_smoke_env.py`.
- **Consequence:** Zero hand-coded PTDF/LODF matrices; full shunt + transformer tap/magnetizing fidelity; clean zero-warning compatibility under pytest `-W error::FutureWarning`. All UI/README views disclose that this is a stylized benchmark, not Energinet's real SCADA grid.

## ADR-002: Paired Unidirectional Lossy `PyPSA Link`s for Great Belt HVDC
- **Context:** A single bidirectional `Link` with `p_min_pu = -1` cannot apply a symmetric `2.5%` converter/cable loss (`efficiency = 0.975`) in both flow directions within linear SCLOPF (`PyPSA` applies `efficiency` only from `bus0` to `bus1`).
- **Decision:** Represent the `600 MW` Great Belt HVDC corridor exclusively via two complementary unidirectional `PyPSA` `Link` elements:
  - `GB_DK1_to_DK2`: `bus0 = DK1_b3`, `bus1 = DK2_b3`, `p_nom = 600 MW`, `p_min_pu = 0`, `p_max_pu = 1`, `efficiency = 0.975`, `marginal_cost = 0.01 EUR/MWh`
  - `GB_DK2_to_DK1`: `bus0 = DK2_b3`, `bus1 = DK1_b3`, `p_nom = 600 MW`, `p_min_pu = 0`, `p_max_pu = 1`, `efficiency = 0.975`, `marginal_cost = 0.01 EUR/MWh`
- **Verification:** Both the `0.01 EUR/MWh` wheeling cost and the `2.5%` loss make simultaneous counter-flow strictly suboptimal; smoke tests assert `max(min(p_12, p_21)) < 1e-4 MW` and `|p_1 / p_0 + 0.975| < 1e-4`.

## ADR-003: Dual-Island Topology & Dual-Slack AC Power-Flow Audit
- **Context:** `DK1` (Continental Europe synchronous area) and `DK2` (Nordic synchronous area) share zero AC tie-lines. A single system Slack generator causes a singular Jacobian in AC power flow.
- **Decision:** Confirm strictly `len(n.sub_networks) == 2` via `n.determine_network_topology()`, assign exactly 1 `Slack` generator per sub-network (`DK1_G_SLACK`, `DK2_G_SLACK`), solve N-1 SCLOPF via native `n.optimize.optimize_security_constrained(branch_outages=..., solver_name="highs")`, fix optimal `generators_t.p_set` and `links_t.p_set`, and run native `n.pf(use_seed=True)` so each island's Slack independently absorbs its own AC resistive losses.

## ADR-004: Energinet EDS 2025 Dataset Cutovers & Great Belt Exchange Source Lock
- **Context:** Live `/meta/dataset` probing on 2026-12-18 revealed `Transmissionlines` is discontinued (`total=0` for `2025-06-01..2025-06-03`), Day-Ahead switches from `Elspotprices` to `DayAheadPrices` (`PT15M`) after `2025-09-30`, and Imbalance switches from `RegulatingBalancePowerdata` to `ImbalancePrice` (`PT15M`) on `2025-03-04`.
- **Decision:** Lock active sources in `config/eds_schema_verified.yaml`:
  - Great Belt historical exchange: `ProductionConsumptionSettlement.ExchangeGreatBelt_MWh` (`+ = import into PriceArea`, so model flow `gb_flow_mw = -DK1.ExchangeGreatBelt_MWh` for `+ = DK1 → DK2`). Measured loss ratio on 2025-01-10 sample: `1.20%–3.58%` (aligning well with `efficiency = 0.975`).
  - Secondary cross-check table: `GenerationProdTypeExchange.ExchangeGreatBelt`.
  - All 4 price tables passed native `DKK / EUR` audit against ERM II `7.46038` (`7.45729` to `7.4667`).
  - Respect Energinet's observed ~4-minute per-dataset cooldown by performing 1 bulk fetch per dataset cached locally in `data/raw/`.

## ADR-005: Dual Dependency Isolation (`requirements.txt` vs `requirements-pipeline.txt`)
- **Context:** Cloud Streamlit deployment must stay lightweight and avoid heavy solver/C++ wheels (`pypsa`, `pandapower`, `highspy`, `scipy`).
- **Decision:** Keep `pyproject.toml` `dependencies = []`, root `requirements.txt` restricted strictly to 5 exact-pinned web packages (`numpy==2.4.6`, `pandas==2.3.3`, `plotly==7.2.0`, `pyarrow==26.0.1`, `streamlit==1.68.0`) enforced by `make check-app-env`, and pin the 8 offline grid/solver/test packages separately in `requirements-pipeline.txt`.

## ADR-006: Empirical Great Belt Transit Correlation, Sending-End >600 MW Metering & Storm-Week Scoring
- **Context:** Full-year 2025 ingestion (`8,760` hours, `0` NaNs) produced three notable empirical observations:
  1. `corr(gb_flow_mw, dk1_wind_mw - dk1_load_mw) = -0.2884` (negative despite the brief expecting positive correlation with DK1 wind surplus).
  2. `10` hourly records exceed `600 MW` on the sending side (peak `+607.90 MW` sending from DK1, `+597.10 MW` received in DK2, `10.80 MW` / `1.78%` loss).
  3. The `2025-03-04 12:00` imbalance cutover overlaps `1` `RegulatingBalancePowerdata` row (`PT1H`) and `3` `ImbalancePrice` rows (`PT15M`).
- **Verification & Decision:**
  - **Do NOT flip `gb_flow_mw`.** First-principles energy balance across `ProductionConsumptionSettlement` (`n = 17,616` rows) proves `+ = import` (`median |gen + ex - load| = 1.415 MWh` vs `1,369.901 MWh` if flipped). Anti-sign match is `100.00%` (`n = 8,207`), physical loss sign (`DK1 + DK2 <= 0`) is `100.00%` (`mean 1.597%`, `p95 2.368%`), and DA price-spread correlation is **positive** (`+0.2580` overall, `+0.3744` when `|DK2_DA - DK1_DA| > 1 EUR/MWh`; mean `+104.43 MW` when DK2 pricier by `>10 EUR/MWh`, `-295.75 MW` when DK1 pricier by `>10 EUR/MWh`). The negative wind-surplus correlation reflects genuine Continental/UK/Nordic transit physics: during high-wind hours like `2025-06-24 05:00`, DK1 imports from DK2/SE and exports heavily to GB (`Viking Link`, `~1,454 MW`), NO, and NL.
  - Keep Great Belt bounds validation at `[-650, +650] MW` to accommodate real sending-end loss headroom above the `600 MW` nominal commercial rating; our PyPSA Link stays rated at `p_nom = 600 MW` (`efficiency = 0.975`) per benchmark spec.
  - Retain observation-weighted `25% / 75%` stitching (`stitched_25_75`) at `2025-03-04 12:00` and document the non-DST 168h Storm-Week formula (`0.35` wind surplus, `0.25` negative price hours, `0.15` imbalance `p95-p05` spread, `0.25` Great Belt utilization/high-flow fraction), which deterministically selects `2025-06-23 .. 2025-06-29` (`score = 0.7022`, peak hour `2025-06-24 05:00`).
  - Store processed Parquets using `zstd` compression with `0.01 MW/%` and `0.0001 EUR/MWh` rounding (additive sums recomputed post-rounding) so `dk_year_2025_hourly.parquet` is `822,242` bytes (`< 1 MB`) and total `data/processed/` is `862,436` bytes (`< 2 MB`).
