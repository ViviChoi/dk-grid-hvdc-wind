# Implementation Plan — `06_DK_grid_hvdc_wind`

> Pure Denmark Track 2 (Grid-Heavy ~70% + Market-Light ~30%): Stylized Dual-Island AC+HVDC Benchmark (`2 × IEEE 14-Bus` asynchronous grids `DK1` Continental + `DK2` Nordic bridged exclusively by a `600 MW` lossy Great Belt HVDC `PyPSA Link` pair) driven by live 2025 Energinet `Energi Data Service` wind, load, Great Belt exchange & imbalance data, with `PyPSA + HiGHS` N-1 `optimize_security_constrained()`, Dual-Slack `n.pf()` AC physics audit, and a 5-page English interactive Streamlit + Plotly cockpit.

## Global Constraints
- **Zero Wheel-Reinvention**: 100% native `PyPSA` + `HiGHS` (`highspy`) + `pandapower.networks.case14()`. Never hand-write PTDF/LODF matrices or custom dual-island power-flow solvers.
- **Strict Dual Asynchronous Islands**: `len(n.sub_networks) == 2` (`DK1` & `DK2`), 1 independent Slack generator per island, ZERO AC tie-lines between islands, bridged strictly by paired unidirectional lossy `PyPSA Link`s (`GB_DK1_to_DK2`, `GB_DK2_to_DK1`, `p_nom = 600 MW`, `efficiency = 0.975`, small wheeling cost preventing simultaneous loop flow).
- **Zero-Token Live Open Data + EUR Currency Audit**: Energinet `Energi Data Service` (`https://api.energidataservice.dk` ONLY; HTTPS + host allowlist + `allow_redirects=False` + ASCII-only bounded `Retry-After <= 360s` + strict `[A-Za-z0-9_-]+` dataset validation + atomic `NamedTemporaryFile` cache writes + `REPO_ROOT` path containment). Native EUR columns verified against ERM II `7.46038 DKK/EUR` parity.
- **Dual Dependency Isolation**: `pyproject.toml` `dependencies = []`; root `requirements.txt` contains strictly 5 exact-pinned web packages (`numpy`, `pandas==2.3.3`, `plotly`, `pyarrow`, `streamlit`) verified by `make check-app-env`; `app/` imports ONLY stdlib + those 5 packages (ZERO `pypsa`, `pandapower`, `highspy`, `linopy`, `requests`, `yaml`, `scipy`, `dk_grid`).
- **Honesty Banner & Local-Only Boundary**: Prominent stylized-benchmark disclosure on Home & README; `data/processed/` strictly `< 10 MB` with zero NaNs, `float64` filter keys, and fixed-point byte-exact `kpis_summary.json`; zero `<local-user-home>/...` paths in any tracked file; **NEVER run `gh repo create` or `git push`**.

---

### Task 1: Environment, Hardened EDS Probe & PyPSA Dual-Island HVDC + Dual-Slack AC Smoke

**Files to create:**
- `LICENSE` (MIT, Copyright 2026 Jiawen)
- `pyproject.toml` (`dependencies = []`, `requires-python = ">=3.11,<3.12"`, `setuptools>=77.0`, package `dk_grid` under `src/`)
- `requirements.txt` (strictly 5 exact-pinned web packages compatible with PyPSA 1.2.4: `numpy==2.4.6`, `pandas==2.3.3`, `plotly==7.2.0`, `pyarrow==26.0.1`, `streamlit==1.68.0`)
- `requirements-pipeline.txt` (exact-pinned offline grid/solver/test deps: `pypsa==1.2.4`, `pandapower==3.5.6`, `linopy==0.10.1`, `highspy==1.16.1`, `requests`, `scipy==1.17.1`, `pytest`, `pyyaml`)
- `Makefile` (`install`, `smoke`, `probe`, `test`, `all`, `app`, hardened `check-app-env` with strict PEP-440 version regex & `with open`)
- `config.yaml` (single source of truth: 2025 date range, ERM II `7.46038`, EDS HTTPS bounds, dual-island scaling/capacity, Great Belt `600 MW` / `efficiency=0.975` / wheeling epsilon, BESS `DK1 100MW/200MWh` + `DK2 50MW/100MWh`, `RTE=0.85`, `c_deg=[20.0, 0.0]`, contingency levels `[600, 300, 0] MW`, Mode A sweep `[-600..+600 step 100]`, solver `highs`)
- `src/dk_grid/__init__.py`, `src/dk_grid/config.py`, `src/dk_grid/smoke_check.py`
- `config/eds_schema_verified.yaml` (written by live `/meta/dataset` probe locking exact 2025 tables for DA, wind/load, imbalance, AND Great Belt DK1↔DK2 exchange!)
- `docs/REFERENCES.md`, `docs/DEVIATIONS.md`
- `reports/phase_0.md`, `reports/phase_1_probe.md`
- `tests/test_smoke_env.py`

**Requirements:**
1. Bootstrap `.venv` (`uv venv --python /opt/homebrew/bin/python3.11`) and install `requirements.txt` + `requirements-pipeline.txt` + editable `--no-deps -e .`.
2. Run core anti-pitfall PyPSA smoke (`src/dk_grid/smoke_check.py`):
   - Assemble 2 cloned `pandapower.networks.case14()` AC islands (`DK1_*`, `DK2_*`) into one `pypsa.Network`, bridged ONLY by paired unidirectional lossy Links (`GB_DK1_to_DK2`, `GB_DK2_to_DK1`, `p_nom=600 MW`, `efficiency=0.975`, `marginal_cost=0.01`).
   - Verify `n.determine_network_topology()` reports strictly **`len(n.sub_networks) == 2`** with 1 independent Slack generator per island.
   - Verify `n.optimize.optimize_security_constrained(branch_outages=..., solver_name="highs")` returns `ok` / `optimal`, AND after fixing optimal active dispatch (`p_set`), `n.pf(use_seed=True)` converges 100% cleanly on BOTH asynchronous islands (`converged == True`, finite `v_mag_pu` in `[0.85, 1.15]`)!
3. Run live `/meta/dataset` probe + 2-day live fetch (`2025-06-01..2025-06-03`) against `https://api.energidataservice.dk` discovering and locking 2025 active tables (including the exact live Great Belt DK1↔DK2 exchange dataset, DA cutover `Elspotprices`+`DayAheadPrices`, Imbalance cutover `RegulatingBalancePowerdata`+`ImbalancePrice`, `ProductionConsumptionSettlement`) with EUR currency cross-check!
4. Run `make check-app-env` and `.venv/bin/pytest -v tests/test_smoke_env.py` (0 warnings) and commit cleanly on `feat/dk-grid-hvdc-wind`.

---

### Task 2: Hardened 2025 Energinet Ingestion, EUR/DST Cleaning & Extreme 168h Storm Week Extraction

**Files to create:**
- `src/dk_grid/data/__init__.py`
- `src/dk_grid/data/eds_client.py` (1 bulk call per dataset, HTTPS + `api.energidataservice.dk` allowlist, `allow_redirects=False`, shared ASCII-only bounded `parse_retry_after` capped at `360s`, strict `validate_dataset_name`, `is_relative_to(cache_dir)`, atomic `NamedTemporaryFile` + `os.replace`, `MAX_RECORDS`/`MAX_PAGES` pagination bounds, tuple timeout)
- `src/dk_grid/data/cleaning.py` (2025 full-year 8,760h clean hourly panel for `DK1` & `DK2`: native EUR audit vs `7.46038`, `2025-10-01` 15-min DA stitching, `2025-03-04 12:00` 25%/75% Imbalance stitching, DST 23h/25h normalization, verified Great Belt DK1↔DK2 actual/scheduled exchange `gb_flow_mw` with clear sign convention `+ = DK1 -> DK2`, `REPO_ROOT` path containment)
- `data/processed/dk_year_2025_hourly.parquet` (`8,760` rows, compact `< 1 MB`, zero NaNs)
- `data/processed/dk_storm_week_2025.parquet` (automatically selected **168 contiguous hours** of 2025 with extreme wind penetration `> 100%` native load + negative DA / volatile imbalance + active Great Belt stress, flagging the exact **Peak Wind Stress Hour**!)
- `tests/test_data_cleaning.py` (TDD: EUR parity, DST 23h/25h, cutover stitching, Great Belt sign & bounds audit, security tests for huge/non-ASCII `Retry-After`, path-traversal `dataset_name`, HTTP/host/redirect rejection, `REPO_ROOT` containment, storm-week 168h invariants)
- `reports/phase_1.md` (locked dataset inventory, EUR audit, 2025 DK1/DK2 wind penetration peaks, negative-price hours, Great Belt utilization summary, selected 168h Storm Week & Peak Stress Hour justification)

**Requirements:**
1. Follow strict TDD (write `tests/test_data_cleaning.py` RED → implement to GREEN).
2. Run live 2025 bulk ingestion into gitignored `data/raw/` (verify warm re-run = `0` HTTP calls) and build zero-NaN processed Parquets (`< 2 MB`).
3. Verify `.venv/bin/pytest -v` passes with `0` warnings and commit cleanly.

---

### Task 3: Dual-Island AC+HVDC Network Builder, PyPSA SCLOPF 4-Scenario Engine & Dual-Slack AC Physics Audit

**Files to create:**
- `src/dk_grid/network/__init__.py`
- `src/dk_grid/network/build_dk_dual_island.py` (assembles stylized `DK1` Continental + `DK2` Nordic dual-island `pypsa.Network` from 2 cloned `pandapower.networks.case14()` topologies: `DK1` high wind/export generator weights + thermal/CHP peaking units; `DK2` higher load center + offshore wind + peaking units; paired lossy `GB_DK1_to_DK2` & `GB_DK2_to_DK1` `600 MW` Links with `efficiency=0.975` and `0.01 EUR/MWh` wheeling cost; optional nodal `StorageUnit` BESS at Great Belt landing buses `DK1 100 MW/200 MWh` + `DK2 50 MW/100 MWh` with `RTE=0.85` & `cyclic_state_of_charge=True`; maps 168h real 2025 Energinet wind `p_max_pu`, load profiles, Great Belt historical flow, and EUR imbalance/curtailment prices cleanly; exposes deterministic `x, y` bus coordinates for Mode A dual-island map visualization!)
- `src/dk_grid/optimization/__init__.py`
- `src/dk_grid/optimization/dispatch.py` (native `PyPSA + HiGHS` engine running:
  - **S1 (`rigid_hvdc_baseline`)**: Great Belt flow fixed to historical 2025 Energinet schedule (`p_min_pu = p_max_pu`), no BESS, N-1 SCLOPF + Dual-Slack AC `n.pf(use_seed=True)`
  - **S2 (`dynamic_hvdc_valve`)**: Co-optimized bidirectional Great Belt (`[-600, +600] MW`), no BESS, N-1 SCLOPF + AC PF (validates **H1**)
  - **S3 (`dynamic_hvdc_bess`)**: Co-optimized HVDC + nodal BESS at BOTH **`c_deg = 20 EUR/MWh`** (primary commercial) AND **`c_deg = 0 EUR/MWh`** (zero-wear ablation validating **H2** BESS vs active curtailment boundary!)
  - **S4 (`great_belt_contingency`)**: Great Belt derated to **`300 MW` (50%)** and **`0 MW` (0%, complete dual-island split)**, EACH evaluated **without BESS vs with nodal BESS** (validates **H3**)
  - **Dual-Slack AC Physics Audit**: feeds optimal generator/wind/HVDC/BESS active injections into `n.pf(use_seed=True)` across all 168 hours, tracking convergence rate (`100%`), bus voltage `v_mag_pu` (`> 1.05 p.u.` overvoltage & `< 0.95 p.u.` undervoltage counts), AC vs DC line loadings, and residual AC overloads `> 100%` (validates **H4**!)
  - **Mode A Single-Hour HVDC Valve & Outage Solver**: solves Peak Wind Stress Hour across `hvdc_setpoint_mw ∈ [-600..+600 step 100]` (`float64`) × `gb_capacity_pct ∈ {100, 50, 0}` + Top-6 AC line N-1 outages on DK1 & DK2, returning exact bus voltages, line loadings, curtailment, and system cost!)
- `tests/test_dk_grid.py` (TDD: `len(n.sub_networks) == 2`, zero hidden AC ties, zero simultaneous HVDC loop flow `< 1e-4 MW`, net HVDC strictly in `[-600, +600] MW`, lossy efficiency `0.975` check, strict cost monotonicity `S3(c_deg=0) <= S3(c_deg=20) <= S2 <= S1` and `Cost(0 MW) >= Cost(300 MW) >= Cost(600 MW)`, BESS emergency value `Cost(outage, BESS) <= Cost(outage, no BESS)`, cyclic SOC conservation, and `100%` Dual-Slack AC `n.pf()` convergence!)

**Requirements:**
1. Follow strict TDD (`tests/test_dk_grid.py` RED → implement to GREEN).
2. Ensure the stylized network has genuine, non-vacuous N-1 thermal stress and wind curtailment under S1 so H1–H4 are authentically tested (document exact scaling calibration & line ratings transparently in `docs/DEVIATIONS.md`, never fabricating outcomes!).
3. Verify `.venv/bin/pytest -v` passes with `0` warnings and commit cleanly.

---

### Task 4: Reproducible Pipeline, Mode A & Mode B Parquets, H1–H4 Verdicts & Phase 2–4 Reports

**Files to create:**
- `src/dk_grid/pipeline.py` (single CLI `python -m dk_grid.pipeline` / `make all`)
- `data/processed/` lightweight Parquets & JSON (`< 10 MB` total including Task 2 files, zero NaNs, `float64` filter keys, fixed-point byte-exact `kpis_summary.json`):
  - `scenario_summary.parquet` (S1, S2, S3 `c_deg=20`, S3 `c_deg=0`, S4 `300 MW` no-BESS/BESS, S4 `0 MW` no-BESS/BESS: total cost EUR, curtailment MWh & %, imbalance/peaking cost EUR, HVDC throughput/utilization %, BESS EFC/revenue/wear, N-1 & AC max loading %, AC overvoltage bus-hours `> 1.05 p.u.`)
  - `hourly_dispatch_168h.parquet` (`168h × core scenarios`: DK1/DK2 wind available/dispatched/curtailed MW, load MW, DA & imbalance EUR/MWh, Great Belt net flow MW & losses MW, DK1/DK2 BESS charge/discharge/SOC, hourly system cost, max DC/AC line loading %)
  - `great_belt_contingency.parquet` (`600 / 300 / 0 MW` × `no_bess / with_bess`: curtailment jump MWh, cost jump EUR, BESS shock-buffering %, DK1 curtailment vs DK2 peaking split)
  - `ac_physics_audit_168h.parquet` (per-hour & per-bus/line summary of Dual-Slack `n.pf()` convergence, bus voltage `v_mag_pu` min/max/`>1.05`/`<0.95`, DC vs AC loading gap, residual AC overloads)
  - `mode_a_hvdc_valve_sweep.parquet` (`hvdc_setpoint_mw` as `float64`, `gb_capacity_pct`, `outage_case` [`Base N-0` + Top-6 AC line outages + `Great Belt 50%` + `Great Belt 0%`]: DK1/DK2 max AC loading %, max/min bus voltage `p.u.`, curtailment MW, system cost EUR/h)
  - `mode_a_topology_nodes.parquet` & `mode_a_topology_edges.parquet` (bus coordinates, island, voltages, branch ratings & loadings per Mode A preset so Page 2 renders an interactive Plotly DK1 ↔ Great Belt ↔ DK2 dual-island grid map!)
  - `hypotheses_verdicts.parquet` & `kpis_summary.json` (H1–H4 formal verdicts `PASS / FAIL / MIXED`, fixed-point exact `artifact_sizes_bytes`, extreme days metadata)
- `tests/test_pipeline_outputs.py` (zero NaNs, `< 10 MB`, fixed-point exact `st_size`, `float64` keys, strict scenario cost monotonicity, `100%` AC convergence, H1–H4 schema, zero `/Users/` path leaks across repo!)
- `reports/phase_2.md`, `reports/phase_3.md`, `reports/phase_4.md`

**Requirements:**
1. Run `.venv/bin/python -m dk_grid.pipeline` cleanly end-to-end and verify all invariants.
2. Write honest, detailed `reports/phase_2.md`, `reports/phase_3.md`, `reports/phase_4.md` with exact verified numbers and H1–H4 verdicts.
3. Run full `.venv/bin/pytest -v` (`0` warnings) and commit cleanly.

---

### Task 5: 5-Page English Interactive Streamlit + Plotly Dual-Island Cockpit & Real Browser QA

**Files to create:**
- `.streamlit/config.toml` (`#0F4C81`, `#FFFFFF`, `#F6F8FA`, `#1F2937`, `sans serif`, `headless = true`, `gatherUsageStats = false`)
- `app/utils.py` (strictly stdlib + `{streamlit, pandas, pyarrow, plotly, numpy}`; `@st.cache_data`; Okabe-Ito palette; `plotly_white`; `html.escape(..., quote=True)` `safe_text()`; prominent stylized-benchmark honesty banner; verbatim footer `"Data: Energinet Energi Data Service (DK1 & DK2). Engine: PyPSA (Dual-Island SCLOPF & AC PF) & HiGHS. MIT License"`)
- `app/Home.py` — Page 1: *Denmark Dual-Island HVDC & Wind Cockpit* (KPI cards with proper `delta_color="inverse"` where lower=better, H1–H4 scorecard with `html.escape`, 4-scenario cost & curtailment comparison)
- `app/pages/1_Great_Belt_HVDC_Valve_Lab.py` — Page 2: *Interactive Great Belt HVDC Valve & Outage Lab (Mode A)* (left/right DK1 ↔ Great Belt ↔ DK2 interactive Plotly schematic, `hvdc_setpoint_mw` slider `-600..+600 MW`, one-click `Great Belt 50% Derate` / `100% Trip` & Top-6 AC N-1 outage selector, live line loading / bus voltage / curtailment response!)
- `app/pages/2_Storm_Week_Dispatch_and_Curtailment.py` — Page 3: *168-Hour Storm Week Dispatch & Curtailment Economics (Mode B)* (real 2025 wind + negative imbalance price timeline, Great Belt bidirectional flow, BESS SOC, `c_deg = 0 vs 20 EUR/MWh` BESS vs active curtailment crossover!)
- `app/pages/3_Contingency_Stress_and_AC_Audit.py` — Page 4: *Great Belt Contingency Stress (H3) & Dual-Island AC Physics Audit (H4)* (`600 → 300 → 0 MW` stress waterfall with/without BESS + Dual-Slack AC bus voltage distribution highlighting `> 1.05 p.u.` buses + DC vs AC loading audit!)
- `app/pages/4_System_Operator_Notes.py` — Page 5: *System Operator's Notes* (DK1/DK2 + Great Belt operational architecture, 3 extreme storm-day post-mortem cards with full `safe_text` escaping, realistic limitations)
- `tests/test_app_imports.py` (AST strict 5-package allowlist + zero relative/dynamic imports, zero hardcoded run numerals or `/Users/` paths, `AppTest` on all 5 pages + interactive slider/outage/regime controls + `MetricColor` checks)
- `docs/screenshots/{home,hvdc_valve_lab,storm_week_dispatch,contingency_ac_audit,operator_notes}.png` (5 crisp full-opacity real-Chrome screenshots visually verified via `read_file`, zero `CONNECTING`, zero truncation!)
- `reports/phase_5.md` (relative `../docs/screenshots/*.png` links)

**Requirements:**
1. Follow every visual, XSS escaping, WCAG contrast, session-state sanitization, and dynamic-label standard.
2. Live Streamlit boot `< 5s`, HTTP 200, capture & inspect ALL 5 PNGs via `read_file`, shut down Streamlit cleanly (`0` stray processes).
3. Run full `.venv/bin/pytest -v` (`0` warnings) and commit cleanly.

---

### Task 6: Recruiter-Grade English README, Project Digest & Clean 5-Package Deployment Check

**Files to create / update:**
- `README.md` (recruiter-grade English report for Energinet / Ørsted / Vattenfall / CIP / Ea Energy Analyses / Danske Commodities: 1-sentence positioning, 5 embedded screenshots, 4-scenario & Great Belt contingency summary tables, H1–H4 verdicts, exact GitHub-compatible LaTeX equations for Dual-Island AC + Paired Lossy HVDC Link + SCLOPF + Dual-Slack AC PF, honest limitations [stylized 2×IEEE-14 vs Energinet real SCADA grid, steady-state AC PF vs millisecond HVDC EMT/frequency dynamics, price-taker imbalance settlement], `<= 5` commands reproduction, repo tree, MIT license & references; NO fabricated remote URL)
- `docs/DEVIATIONS.md`, `docs/REFERENCES.md` (finalized & consistent)
- `docs/PROJECT_DIGEST.json` (`schema_version: "1.0.0"`, exact KPIs, H1–H4 verdicts, verified `src/dk_grid/...:start-end` `equation_anchors`, contingency table, ADRs, known limits, exact file/screenshot byte sizes)
- `reports/phase_6.md`

**Requirements:**
1. Verify clean deployment readiness in `/tmp/venv_dk_grid_app_check` with ONLY root `requirements.txt` (5 packages, zero `pypsa`/`pandapower`/`highspy`), confirm `< 5s` boot, HTTP 200, and all 5 pages zero exceptions, then shut down server and delete `/tmp/venv_dk_grid_app_check`.
2. Verify `git ls-files` forbidden paths == `0`, `git remote -v` empty, `data/processed/` `< 10 MB`, `make check-app-env` passes, `git grep -n "/Users/"` == `0` across deliverables/docs/code, and full `.venv/bin/pytest -v` passes with `0` warnings.
3. **DO NOT run `gh repo create` or `git push`** — keep 100% local on `feat/dk-grid-hvdc-wind`. Commit cleanly.
