# Phase 5 — Interactive 5-Page Streamlit + Plotly Dual-Island Cockpit & Browser QA

> **Stylized Benchmark Disclosure:** Stylized Dual-Island AC+HVDC Benchmark (`2 × IEEE 14-Bus` + `600 MW` Great Belt HVDC Link) Driven by Real 2025 Energinet DK1/DK2 Wind & Imbalance Data (`2025-06-23 00:00` to `2025-06-29 23:00 DK`, `168 h`).

## 1. Delivered Application Architecture

- **Theme & Server Config:** [`.streamlit/config.toml`](../.streamlit/config.toml) (`primaryColor = "#0F4C81"`, light neutral surfaces `#FFFFFF` / `#F6F8FA`, `#1F2937` text, `sans serif`, `headless = true`, `gatherUsageStats = false`).
- **Strict 5-Package Cloud Isolation:** Every module under `app/` imports only Python stdlib + `{numpy, pandas, plotly, pyarrow, streamlit}` (plus sibling `utils`). Zero imports of `pypsa`, `pandapower`, `linopy`, `highspy`, `scipy`, `requests`, `yaml`, or `dk_grid`, and zero relative or dynamic imports (`importlib`, `__import__`, `exec`, `eval`). All views read precomputed artifacts strictly from `data/processed/` via `@st.cache_data`.
- **Shared Chrome, Palette & XSS Safety:** [`app/utils.py`](../app/utils.py) implements the Okabe-Ito colorblind-safe palette, `plotly_white` defaults, `safe_text()` (`html.escape(..., quote=True)`), `_ALLOWED_CARD_COLORS` allowlist, `render_html_table()` (zero-clipping responsive tables with full escaping), float-tolerance filtering (`filter_float_eq`), the dynamic benchmark disclosure banner, and the verbatim footer:
  > `Data: Energinet Energi Data Service (DK1 & DK2). Engine: PyPSA (Dual-Island SCLOPF & AC PF) & HiGHS. MIT License`

## 2. Five Interactive Pages & Real-Chrome Visual QA (Full-Page Captures)

All 5 pages were booted cold on localhost (`127.0.0.1:8515`, headless) and inspected in real Chrome via in-app sidebar navigation after full settle (`statusPresent = false`, `hdrText = "Deploy"`, `headerConnecting = false`, `disabledWrap = 0`, `exceptions = 0`, `skeletons = 0`, `opacity = "1"`, `footerOk = true`). Each screenshot in `docs/screenshots/` is a complete full-page PNG from `y = 0` (title + disclosure banner) down through the verbatim footer:

| Screenshot | Dimensions | Size |
|---|---:|---:|
| `home.png` | `1440 × 2455` | `600K` |
| `hvdc_valve_lab.png` | `1440 × 2112` | `427K` |
| `storm_week_dispatch.png` | `1440 × 2649` | `524K` |
| `contingency_ac_audit.png` | `1440 × 2680` | `489K` |
| `operator_notes.png` | `1440 × 2395` | `605K` |

1. **Page 1 — `app/Home.py` (*Denmark Dual-Island HVDC & Wind Cockpit*):**
   - Executive KPI strip with verified `delta_color` semantics (`inverse` on curtailment & cost reductions, `normal` on BESS buffering & AC convergence, `off` on `600 MW`-denominator GB utilization), equal-height H1–H4 falsifiable hypotheses scorecard, multi-scenario cost & island-stacked curtailment comparison charts (with core/ablation toggle), ADR-006 transit-corridor note, and full 11-column zero-clipping 8-scenario summary table.
   - ![Home Cockpit](../docs/screenshots/home.png)

2. **Page 2 — `app/pages/1_Great_Belt_HVDC_Valve_Lab.py` (*Mode A HVDC Valve & Outage Lab*):**
   - Five concise one-click presets (`Optimal (+100 MW)`, `Hist. (-600 MW)`, `GB 50% Derate`, `GB 100% Trip`, `Worst AC (DK2_L03)`), strict `st.session_state["mode_a_setpoint"]` sanitization before slider instantiation, graceful single-point info pill at `Great Belt 0%` (no 1-element `select_slider` crash), dual-island interactive Plotly schematic (`DK1 · Continental Europe` ↔ `Storebælt Strait` ↔ `DK2 · Nordic Synchronous Area`) highlighting live directional HVDC flow, out-of-service branches (`OUT`), bus voltages, and crimson `> 100%` AC overloads (`102.7%` shown below under `Outage: DK2_L03_1_3` at `-600 MW`), synchronized sweep curves, and Mode A LP basis degeneracy disclosure.
   - ![Great Belt HVDC Valve Lab](../docs/screenshots/hvdc_valve_lab.png)

3. **Page 3 — `app/pages/2_Storm_Week_Dispatch_and_Curtailment.py` (*Mode B 168h Dispatch & H2 Economics*):**
   - Synchronized 3-panel 168h timeline (DK1+DK2 wind available vs dispatched & curtailment with negative imbalance shading, bidirectional Great Belt flow vs `±600 MW` limits & optional S1 overlay, nodal BESS SOC & net power), real 2025 DA & imbalance price volatility chart annotating the deepest negative imbalance spike, and dedicated H2 wear-hurdle (`20 vs 0 EUR/MWh`) crossover & unclipped 2025 imbalance merchant ledger.
   - ![Storm Week Dispatch and Curtailment](../docs/screenshots/storm_week_dispatch.png)

4. **Page 4 — `app/pages/3_Contingency_Stress_and_AC_Audit.py` (*H3 Contingency Cliff & H4 AC Audit*):**
   - Non-linear `600 → 300 → 0 MW` cost/curtailment jump charts (`No BESS` vs `+BESS 20 €/MWh`), `0 MW` island shift breakdown, expandable 6-row contingency matrix, Dual-Slack 28-bus voltage range chart (`ac_bus_voltage_summary` keyed by `scenario`) with `[0.95, 1.05] p.u.` bounds, 168h AC vs DC peak loading time-series & scatter, `> 1.05 p.u.` bus-hour attribution bar chart, and zero-clipping Mode A residual AC overload table.
   - ![Contingency Stress and AC Audit](../docs/screenshots/contingency_ac_audit.png)

5. **Page 5 — `app/pages/4_System_Operator_Notes.py` (*System Operator's Notes & Extreme Storm-Day Post-Mortems*):**
   - Dual-island operating architecture & ADR-006 external corridor briefing, compute & artifact provenance card, three equal-height extreme storm-day post-mortem cards hydrated strictly via `safe_text()` from `kpis_summary.json["extreme_days"]`, 7-day daily curtailment & cost comparison charts (explicit category ticks `06-23` through `06-29*`), and full-wrap engineering limitations table.
   - ![System Operator Notes](../docs/screenshots/operator_notes.png)

## 3. Issues Caught & Fixed During Real-Chrome QA

1. **Metric label/delta ellipsis:** Shortened KPI labels & deltas across Pages 1–4 and tuned metric font sizing so zero `...` truncation appears at `1440px`.
2. **Plotly title–legend overlap (Page 4):** Raised top margin (`t = 84`) and anchored chart titles at `y = 0.96`, eliminating collision between titles and horizontal top legends.
3. **Horizontal clipping in `st.dataframe` tables:** Replaced wide summary/overload/limitations data tables (`Home`, `Contingency/AC`, `Operator Notes`) with `utils.render_html_table()` (`safe_text`-escaped, tabular numerals, natural text wrap).
4. **Dropped final daily tick (`06-29*` on Page 5):** Forced `type="category"`, explicit `tickmode="array"`, `tickvals`, and concise `MM-DD*` labels so all 7 storm days render cleanly.
5. **Annotation polish (Pages 2 & 4) + single-line schematic legend:** Moved `100% Thermal Limit` to `top right` (clear of `-600 MW` `102.7%` marker), moved `1.05 p.u. Upper Limit` to `bottom left` (clear of `DK1_b0` / `DK2_b0`), and tightened `.dk-legend-strip` spacing to sit on one line.

## 4. Runtime, Testing & Hygiene Verification

- **Cold boot to HTTP 200 (fresh process on isolated port `8516`):** `health_200_ms = 248.2 ms`, `root_200_ms = 249.4 ms` (`< 5,000 ms` target).
- **App environment audit (`make check-app-env`):** `OK: numpy==2.4.6, pandas==2.3.3, plotly==7.2.0, pyarrow==26.0.1, streamlit==1.68.0`.
- **Automated suite (`tests/test_app_imports.py` + Tasks 1–4 tests):** Full `.venv/bin/pytest -v` passes with `0` warnings (`DeprecationWarning` & `FutureWarning` promoted to errors in `pyproject.toml`), validating AST import isolation, zero hardcoded KPIs/dates or local home paths, `.streamlit/config.toml`, `AppTest` navigation & outage-transition sanitization on all 5 pages, and `Metric_pb2.Metric.MetricColor` semantics.
- **Process cleanup:** Chrome QA tab closed, Streamlit server stopped cleanly (`0` stray processes, ports `8515` & `8516` free), `/tmp/dk_grid_shots` removed.

## 5. Known Limits

- App serves precomputed 2025 artifacts (`1.28 MiB` total under `data/processed/`) and does not invoke `PyPSA`/`HiGHS` live at request time.
- Full-page captures temporarily expanded the Chrome viewport height during QA to bypass Streamlit's internal `.stMain` scroll container, producing complete single-PNG views from title through footer without modifying app layout CSS.
