# Denmark Dual-Island AC+HVDC Wind & Great Belt Benchmark

Interactive dual-island AC+HVDC transmission congestion, Great Belt contingency, and BESS wear-hurdle benchmark built on native `PyPSA + HiGHS` N-1 SCLOPF, Dual-Slack AC Newton-Raphson auditing, and real 2025 Energinet `DK1`/`DK2` data — engineered for Nordic/Danish TSO, offshore wind, and energy-advisory workflows (Energinet, Ørsted, Vattenfall, CIP, Ea Energy Analyses, Danske Commodities).

[![Live App: Streamlit Cloud](https://img.shields.io/badge/Live%20App-Streamlit%20Cloud-FF4B4B?logo=streamlit&logoColor=white)](https://dk-grid-hvdc-wind.streamlit.app) `MIT License` · `Python 3.11` · `Zero-Token Energinet API` · `PyPSA 1.2.4 + HiGHS 1.16.1` · [Live 5-Page Streamlit Cockpit](https://dk-grid-hvdc-wind.streamlit.app) · `1.28 MiB Processed Artifacts`

> **Honest Benchmark Disclosure:**
> Stylized Dual-Island AC+HVDC Benchmark (2x IEEE 14-Bus + 600 MW Great Belt Link) Driven by Real 2025 Energinet DK1/DK2 Wind & Imbalance Data

---

## Executive Answer

During 2025's highest-stress non-DST Danish storm week (**`2025-06-23 00:00` to `2025-06-29 23:00` DK**, `168 h`, DK1 wind peaking at **`181.80%`** of native load and imbalance plunging to **`-825.85 EUR/MWh`**), co-optimizing the `600 MW` Great Belt HVDC corridor as a bidirectional dynamic valve cuts total system cost by **`10.49%` (`-1,635,226 EUR`)** and wind curtailment by **`35.09%` (`-27,927.2 MWh`)** versus fixing flows to rigid 2025 historical schedules — with **`0.0 MWh` load shedding** and **`0.0 MWh` emergency Slack reserve** across all 8 modeled scenarios.

- **Key Market & Transit Insight (ADR-006):** Real 2025 historical Great Belt flow (`gb_flow_mw = -DK1.ExchangeGreatBelt_MWh`, `+ = DK1 → DK2`) correlates **positively** with the day-ahead price spread (`corr = +0.2580`, `+0.3744` when `|spread| > 1 EUR/MWh`) yet **negatively** with DK1 wind surplus (`corr = -0.2884` over `8,760` hours). Energy-balance verification (`median |residual| = 1.415 MWh` vs `1,369.901 MWh` if flipped) proves this is real European transit physics: during storm hours like `2025-06-24 05:00`, DK1 pulls power westward from DK2/SE while exporting heavily to GB (`Viking Link`), NO, and NL (`COBRAcable`). Because those external interconnectors lie outside our closed 2-island boundary, the `S1 → S2` gap upper-bounds what Great Belt re-optimization alone achieves in real coupled markets.
- **Commercial Storage Boundary (H2):** Adding a `20 EUR/MWh` wear hurdle to Great Belt landing BESS (`DK1 100 MW / 200 MWh`, `DK2 50 MW / 100 MWh`, `RTE = 0.85`) eliminates **`1,397.2 MWh` (`-44.08%`)** of low-value cycling earning **`8.47 EUR/MWh` gross** (`< 20 EUR/MWh`), while retaining **`1,772.5 MWh` (`5.91 EFC`)** earning **`77.35 EUR/MWh` average net value** (`+137,101 EUR` system savings; **`+152,658 EUR` gross / `+117,209 EUR` net** under real unclipped 2025 imbalance prices).
- **Non-Linear N-1 Contingency Cliff (H3):** Halving Great Belt capacity (`600 → 300 MW`) adds only **`+110,100 EUR` / `+484.5 MWh`**, whereas a full `0 MW` island split jumps **`+610,352 EUR` (`5.54×`) / `+12,614.8 MWh` (`26.04×`)**. Landing BESS buffers **`128.24%`** of the `300 MW` derate and **`23.86%`** of the `0 MW` split (`145,622 EUR` saved).
- **Honest AC Physics Audit (`H4 MIXED`):** Dual-Slack Newton-Raphson `n.pf(use_seed=True)` achieves **`100.0%` convergence** (`2,688 / 2,688` Mode B island-snapshots + `99 / 99` Mode A cases) with **`0`** intact N-0 Mode B overloads and **`0`** HV PQ overvoltages (`1.002–1.040 p.u.`), yet exposes **`37.91%` max branch AC–DC reactive loading gaps** (`30.53%` lines, `37.91%` transformers) and **`3` Mode A post-contingency residual AC overloads** (max **`102.74%`** on `Outage: DK2_L03_1_3` at `-600 MW`).

---

## Featured Interactive Cockpit: Mode A HVDC Valve & Outage Lab

![Interactive Great Belt HVDC Valve and Outage Lab](docs/screenshots/hvdc_valve_lab.png)
*Page 2 (`hvdc_valve_lab.png`, `1440×2112`): Dual-island `DK1 ↔ Storebælt HVDC ↔ DK2` schematic under `Outage: DK2_L03_1_3` at `-600 MW`, surfacing the `102.7%` crimson residual AC overload missed by `100.0%` linear DC-OPF.*

---

## Mode B 8-Scenario Storm-Week Results (`168 h`)

Denominators: `Curt (%)` divides by total available storm-week wind (`491,182.95 MWh` = `359,835.37 MWh` DK1 + `131,347.58 MWh` DK2); `GB Util (%)` divides mean `|gb_net_flow_mw|` by the **`600.0 MW` nominal commercial capacity** across all scenarios; `BESS EFC` divides total discharge by **`300.0 MWh`** (`200 + 100 MWh`). Emergency load shedding and Slack balancing reserve equal **`0.0 MWh`** in all 8 scenarios.

| Scenario | Total Cost (EUR) | Thermal (EUR) | Wear (EUR) | Curt (MWh) | Curt (%) | GB Util (600 MW) | GB Loss (MWh) | BESS Dis (MWh / EFC) | Max AC Line (%) | Max AC Trafo (%) | Max AC–DC Gap (%) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `s1_rigid_hvdc_baseline` | `15,585,864` | `15,585,325` | `0` | `79,584.5` | `16.20%` | `53.47%` | `1,347.4` | `0.0` / `0.00` | `79.11%` | `94.20%` | `33.90%` |
| `s2_dynamic_hvdc_valve` | `13,950,638` | `13,950,296` | `0` | `51,657.2` | `10.52%` | `33.85%` | `853.1` | `0.0` / `0.00` | `80.92%` | `93.84%` | `37.91%` |
| `s3a_dynamic_hvdc_bess_deg20` | `13,813,537` | `13,777,739` | `35,449` | `50,794.3` | `10.34%` | `34.56%` | `870.9` | `1,772.5` / `5.91` | `80.92%` | `93.84%` | `37.91%` |
| `s3b_dynamic_hvdc_bess_deg0` | `13,766,252` | `13,765,901` | `0` | `50,429.0` | `10.27%` | `34.89%` | `879.3` | `3,169.6` / `10.57` | `80.92%` | `93.84%` | `37.91%` |
| `s4_gb300_no_bess` | `14,060,738` | `14,060,471` | `0` | `52,141.8` | `10.62%` | `26.49%` | `667.7` | `0.0` / `0.00` | `80.89%` | `93.84%` | `37.91%` |
| `s4_gb300_bess_deg20` | `13,919,543` | `13,881,766` | `37,505` | `51,185.9` | `10.42%` | `26.95%` | `679.1` | `1,875.3` / `6.25` | `80.89%` | `93.84%` | `37.91%` |
| `s4_gb0_no_bess` | `14,560,990` | `14,560,990` | `0` | `64,272.1` | `13.09%` | `0.00%` | `0.0` | `0.0` / `0.00` | `76.28%` | `92.94%` | `34.15%` |
| `s4_gb0_bess_deg20` | `14,415,368` | `14,372,104` | `43,264` | `63,342.0` | `12.90%` | `0.00%` | `0.0` | `2,163.2` / `7.21` | `76.28%` | `92.94%` | `34.21%` |

*(HVDC wheeling cost `<= 539 EUR` omitted for readability; decomposed hourly sums match HiGHS objectives to `< 2e-9 EUR`. Strict cost nesting holds: `S3b <= S3a <= S2 <= S1`, `0 MW >= 300 MW >= 600 MW`, `BESS <= No BESS`. Full precision lives in [`data/processed/kpis_summary.json`](data/processed/kpis_summary.json).)*

### Great Belt Contingency Matrix (`600 → 300 → 0 MW` × Landing BESS)

| GB Cap (MW) | BESS (`20 EUR/MWh`) | Total Cost (EUR) | Δ Cost vs `600` No-BESS | Curt (MWh) | Δ Curt vs `600` No-BESS | BESS Saving (EUR) | Shock Buffered (%) | DK1 Curt (MWh) | DK1 / DK2 Thermal (MWh) |
|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `600` | Off (`S2`) | `13,950,638` | `0` | `51,657.2` | `0.0` | `137,101` | `0.00%` | `51,588.1` | `152,959.6` / `122,779.7` |
| `600` | On (`S3a`) | `13,813,537` | `-137,101` | `50,794.3` | `-863.0` | `137,101` | `0.00%` | `50,794.3` | `152,891.7` / `122,315.4` |
| `300` | Off | `14,060,738` | `+110,100` | `52,141.8` | `+484.5` | `141,195` | `0.00%` | `52,072.6` | `149,174.0` / `126,864.5` |
| `300` | On | `13,919,543` | `-31,094` | `51,185.9` | `-471.4` | `141,195` | **`128.24%`** | `51,185.9` | `149,014.3` / `126,410.7` |
| `0` | Off | `14,560,990` | `+610,352` | `64,272.1` | `+12,614.8` | `145,622` | `0.00%` | `64,202.9` | `157,999.6` / `129,501.5` |
| `0` | On | `14,415,368` | `+464,731` | `63,342.0` | `+11,684.7` | `145,622` | **`23.86%`** | `63,342.0` | `157,350.1` / `129,602.7` |

*Non-linearity ratios (`600 → 0 MW` vs `600 → 300 MW`, No BESS): **`5.54×` cost** (`+610,352` vs `+110,100 EUR`) and **`26.04×` curtailment** (`+12,614.8` vs `+484.5 MWh`).*

---

## Falsifiable Hypotheses (`H1–H4`) Verdicts

| ID | Hypothesis | Verdict | Primary Quantitative Evidence | Key Caveat |
|---|---|---|---|---|
| **H1** | Dynamic Great Belt HVDC valve cuts storm cost & curtailment | **`PASS`** | **`-10.49%` cost** (`-1,635,226 EUR`) / **`-35.09%` curtailment** (`-27,927.2 MWh`), `S2` vs `S1`; GB util `53.47% → 33.85%` (`600 MW` denom); `0.0 MWh` LS | ADR-006: excludes Viking Link, NO, NL, SE transit flows |
| **H2** | `20 EUR/MWh` BESS wear hurdle separates high-value arbitrage from curtailment | **`PASS`** | **`1,397.2 MWh` eliminated** (`-44.08%`, `16` zeroed discharge hrs, `6` curt-beats-BESS hrs) @ **`8.47 EUR/MWh`** gross vs **`77.35 EUR/MWh`** avg net retained (`+137,101 EUR` LP; `+117,209 EUR` unclipped imb. net) | Non-negative LP merit order; 168h perfect foresight upper bound |
| **H3** | Non-linear Great Belt contingency cliff & landing BESS buffering | **`PASS`** | **`5.54×` cost / `26.04×` curtailment cliff** (`0` vs `300 MW` loss); BESS buffers **`128.24%`** (`300 MW`) and **`23.86%`** (`0 MW`); `0.0 MWh` LS | Steady-state hourly LP omits post-trip inertial/FCR reserves |
| **H4** | Dual-Slack AC PF validates convergence while exposing DC-OPF blind spots | **`MIXED`** | **`100.0%` AC convergence** (`2,688/2,688` + `99/99`); **`0`** Mode B N-0 overloads; **`0`** HV PQ `> 1.05 p.u.` (`1.002–1.040`); **`37.91%` max branch AC–DC gap** (`30.53%` line, `37.91%` trafo); **`3` Mode A residual overloads** (max `102.74%`) | `2,688` HV `> 1.05 p.u.` bus-hrs are IEEE-14 Slack `b0=1.06`; `19,534` LV bus-hrs (`5,376` LV PV + `14,158` adjacent LV PQ) stem from `b5=1.07`/`b7=1.09` PV setpoints |

---

## Remaining 4 Full-Page Cockpit Screenshots

![Executive Dual-Island Cockpit Home](docs/screenshots/home.png)
*Page 1 (`home.png`, `1440×2343`): Executive KPI strip with inverse/normal delta semantics, H1–H4 scorecard, core/ablation cost & island-stacked curtailment comparisons, and full 8-scenario table.*

![168-Hour Storm Week Dispatch and Curtailment](docs/screenshots/storm_week_dispatch.png)
*Page 3 (`storm_week_dispatch.png`, `1440×2649`): Synchronized 168h wind/curtailment, bidirectional Great Belt flow vs `±600 MW` limits, nodal BESS SOC, real 2025 DA/imbalance spikes, and H2 wear-hurdle crossover.*

![Great Belt Contingency Stress and AC Physics Audit](docs/screenshots/contingency_ac_audit.png)
*Page 4 (`contingency_ac_audit.png`, `1440×2680`): `600 → 300 → 0 MW` non-linear contingency cliff, 28-bus Dual-Slack voltage profiles vs `[0.95, 1.05] p.u.`, AC-vs-DC loading gaps, and Mode A residual overload audit.*

![System Operator Notes and Extreme Storm-Day Post-Mortems](docs/screenshots/operator_notes.png)
*Page 5 (`operator_notes.png`, `1440×2395`): Dual-island operating architecture, ADR-006 transit briefing, compute provenance, 3 extreme storm-day post-mortem cards (`06-24`, `06-29`, `06-26`), and engineering limitations.*

---

## Mathematical Formulation

All optimization and power-flow physics execute natively via `PyPSA 1.2.4` + `linopy 0.10.1` + `HiGHS 1.16.1` (zero hand-coded PTDF/LODF matrices). Source anchors are indexed in [`docs/PROJECT_DIGEST.json`](docs/PROJECT_DIGEST.json).

### 1. Dual Asynchronous AC Sub-Networks (`DK1` & `DK2`)

Each island `k` in `{DK1, DK2}` is cloned from `pandapower.networks.case14()` with scaling `alpha_DK1 = 10`, `alpha_DK2 = 7`, native `f_0 = 60.0 Hz` charging susceptance preservation, pi-model transformer tap/magnetizing parity (`max |ΔV| = 6.20e-12 p.u.` at `alpha = 1`), zero cross-island AC branches, and strictly one non-negative Slack generator per sub-network:

```math
|\mathcal{S}_{\mathrm{AC}}| = 2, \quad \mathcal{B}_{\mathrm{DK1}} \cap \mathcal{B}_{\mathrm{DK2}} = \emptyset, \quad p^{\min}_{g_{\mathrm{slack},k}} = 0 \quad \forall k \in \{\mathrm{DK1}, \mathrm{DK2}\}
```

### 2. Paired Unidirectional Lossy Great Belt HVDC Links

A single bidirectional linear `Link` cannot apply symmetric `2.5%` converter/cable loss in both directions. The `600 MW` Great Belt corridor (`DK1_b3` ↔ `DK2_b3`) is therefore modeled exclusively as two complementary unidirectional links (`GB_DK1_to_DK2`, `GB_DK2_to_DK1`) with `eta_GB = 0.975` and wheeling hurdle `eps_w = 0.01 EUR/MWh`:

```math
0 \le f^{12}_t \le C_{\mathrm{GB}}, \qquad 0 \le f^{21}_t \le C_{\mathrm{GB}}, \qquad p_{1,t}^{(\ell)} = -\eta_{\mathrm{GB}}\, f_t^{(\ell)}, \quad \eta_{\mathrm{GB}} = 0.975
```

Because `eta_GB < 1` and `eps_w > 0`, simultaneous counter-flow is strictly suboptimal (`max min(f^{12}_t, f^{21}_t) = 0.0 MW` across all 8 scenarios, efficiency error `<= 1.11e-16`).

### 3. Multi-Period Cyclic `StorageUnit` BESS

Great Belt landing batteries (`DK1_BESS`: `100 MW / 200 MWh`; `DK2_BESS`: `50 MW / 100 MWh`) apply symmetric one-way efficiency `eta_s = sqrt(0.85) = 0.921954`, degradation cost `c_deg` in `{20, 0} EUR/MWh`, and periodic wrap-around over `T = 168 h`:

```math
e_{s,t} = e_{s,t-1} + \eta_s\, p^{\mathrm{ch}}_{s,t} - \frac{p^{\mathrm{dis}}_{s,t}}{\eta_s} \;(t=2,\dots,T), \qquad 0 \le e_{s,t} \le E^{\max}_s, \qquad e_{s,1} = e_{s,T} + \eta_s\, p^{\mathrm{ch}}_{s,1} - \frac{p^{\mathrm{dis}}_{s,1}}{\eta_s}
```

### 4. Native N-1 Security-Constrained LOPF & Non-Negative Merit Order

Across all `168 h`, `n.optimize.optimize_security_constrained(branch_outages=L_N1, solver_name="highs")` enforces base N-0 and Top-6 HV single-line outage (`DK1_L02_1_2`, `DK1_L03_1_3`, `DK1_L05_2_3`, `DK2_L02_1_2`, `DK2_L03_1_3`, `DK2_L05_2_3`) DC thermal limits under strictly non-negative DA/imbalance-anchored costs (`VOLL = 3,000 EUR/MWh`):

```math
\min_{p, f, p^{\mathrm{ch}}, p^{\mathrm{dis}}, e} \sum_{t=1}^{T} \left[ \sum_{g} c_{g,t}\, p_{g,t} + \varepsilon_w \bigl(f^{12}_t + f^{21}_t\bigr) + c_{\mathrm{deg}} \sum_{s} p^{\mathrm{dis}}_{s,t} \right]
```

```math
c^{\mathrm{th}}_{i,t} = \max(\mathrm{DA}_{k,t}, 0) + \Delta_{k,i}, \qquad c^{\mathrm{slack}}_{k,t} = \max\!\bigl(\mathrm{clip}(\mathrm{Imb}_{k,t}, 105, 500),\ \max(\mathrm{DA}_{k,t}, 0) + 35\bigr)
```

where `Delta_DK1 = [2, 10, 18, 26]`, `Delta_DK2 = [4, 12, 20, 28] EUR/MWh`, and wind curtailment carries `c_wind = 0.0 EUR/MWh`. Real unclipped 2025 negative imbalance settlement economics are audited separately post-dispatch:

```math
R^{\mathrm{imb}}_{\mathrm{BESS}} = \sum_{t=1}^{T} \sum_{k \in \{\mathrm{DK1}, \mathrm{DK2}\}} \bigl(p^{\mathrm{dis}}_{k,t} - p^{\mathrm{ch}}_{k,t}\bigr)\,\mathrm{Imb}_{k,t}
```

### 5. Independent Dual-Slack AC Power-Flow Audit

After snapshotting LP generation and linear DC branch flows, active injections are fixed (including PyPSA `1.2.4`'s verified `StorageUnit` injection sign `p_set = p_dispatch - p_store`) and solved with `n.pf(use_seed=True)` so each island's Slack absorbs its own AC resistive losses:

```math
p^{\mathrm{set}}_{s,t} = p^{\mathrm{dis}}_{s,t} - p^{\mathrm{ch}}_{s,t}, \qquad \mathrm{Loading}^{\mathrm{AC}}_{b,t} = \frac{\max\bigl(\sqrt{P_{0,b,t}^2 + Q_{0,b,t}^2},\ \sqrt{P_{1,b,t}^2 + Q_{1,b,t}^2}\bigr)}{S^{\mathrm{nom}}_b} \times 100\%
```

---

## Honest Commercial & Grid-Physics Limitations

1. **Stylized `2 × IEEE 14-Bus` vs Real Energinet Grid:** Each island scales `case14()` (`10×` / `7×`) preserving native `60.0 Hz` per-unit impedances and IEEE-14 generator voltage setpoints (`1.06 / 1.07 / 1.09 p.u.`). Energinet's real `400/150/132 kV` SCADA grid, radial North Sea energy islands, subsea cable charging compensation, OLTC taps, and SVC/STATCOM hardware are not represented.
2. **Closed 2-Island Boundary (ADR-006):** External interconnectors — `Viking Link` (GB), `Skagerrak` (NO), `COBRAcable` (NL), `Konti-Skan` / `Øresund` (SE), and DK1–Germany AC lines — are omitted, explaining the empirical negative wind-surplus correlation (`corr = -0.2884`) and inflating the apparent `S1 → S2` gap relative to coupled European markets.
3. **Steady-State Hourly SCLOPF + AC PF vs Fast Dynamics:** Hourly dispatch omits millisecond LCC HVDC commutation failures, post-trip EMT/inertia/FFR/FCR frequency containment nadir, and `PT15M` intra-hour ramping volatility.
4. **Price-Taker Settlement, Foresight & LP Basis Degeneracy:** Revenue estimates assume pre-tax, pre-tariff, pre-BRP-fee price-taker settlement with `c_deg = 20 EUR/MWh` wear hurdle and perfect 168h foresight (upper-bounding realized merchant profit). In Mode A, uniform `0.0 EUR/MWh` wind curtailment cost allows alternative optimal HiGHS LP bases to swap curtailment between wind buses at identical cost, causing 1 V-shaped AC loading dip `> 10 pp` in `Base N-0` (`-500 MW`: `60.7% → 38.0% → 64.5%`; `2` across all 9 outage cases).

---

## Quickstart & Reproduction (5 Commands, Zero API Token Required)

Reproduces the full test suite, precomputed `data/processed/` pipeline (`71.5 s` warm, `0` HTTP calls), and local 5-page Streamlit cockpit without any Energinet token:

```bash
make install          # Install 5 web + 8 offline pipeline pkgs into .venv via uv
make smoke            # Verify 2-island PyPSA + paired lossy HVDC + Dual-Slack AC PF
make test             # Run full pytest suite (68 tests, 0 warnings)
make all              # Re-run Mode B (8x168h) + Mode A (99 pts) -> data/processed/
make app              # Launch 5-page Streamlit cockpit locally (http://localhost:8501)
```

To verify strict 5-package cloud-runtime isolation (`requirements.txt` contains zero `pypsa`/`pandapower`/`highspy`), run `make check-app-env`. To force a fresh live 2025 Energinet API rebuild (cached in gitignored `data/raw/`), run `.venv/bin/python -m dk_grid.pipeline --rebuild-data`.

---

## Repository Tree

```text
06_DK_grid_hvdc_wind/
├── app/                                      # Strict 5-pkg Streamlit cockpit (no pypsa/highspy)
│   ├── Home.py                               # Page 1: Executive Cockpit & H1–H4 Scorecard
│   ├── utils.py                              # Shared cache, Okabe-Ito theme, XSS guards, tables
│   └── pages/
│       ├── 1_Great_Belt_HVDC_Valve_Lab.py    # Page 2: Mode A HVDC Valve & N-1 Outage Lab
│       ├── 2_Storm_Week_Dispatch_and_Curtailment.py  # Page 3: Mode B 168h Dispatch & H2 Wear
│       ├── 3_Contingency_Stress_and_AC_Audit.py      # Page 4: H3 Cliff & H4 Dual-Slack AC Audit
│       └── 4_System_Operator_Notes.py        # Page 5: Architecture, ADR-006 & 3 Storm Days
├── config/eds_schema_verified.yaml           # Locked 2025 Energinet API tables & cutovers
├── config.yaml                               # Single source of truth for physics & solver params
├── data/processed/                           # 11 zstd Parquets + kpis_summary.json (12 files, 1.28 MiB)
├── docs/
│   ├── DEVIATIONS.md                         # ADR-001 through ADR-007 & API deviations
│   ├── PROJECT_DIGEST.json                   # Machine-readable KPIs, anchors & checksums (v1.0.0)
│   ├── REFERENCES.md                         # Energinet, IEEE-14, PyPSA, HiGHS & ERM II refs
│   └── screenshots/                          # 5 crisp full-page 1440px PNG captures
├── reports/phase_{0,1,1_probe,2,3,4,5,6}.md  # Phase-by-phase verified engineering audit logs
├── src/dk_grid/
│   ├── config.py                             # Safe repo-root YAML & path containment helpers
│   ├── smoke_check.py                        # PyPSA Dual-Island & live EDS probe smoke tests
│   ├── pipeline.py                           # Reproducible Mode B + Mode A + H1–H4 CLI
│   ├── data/{eds_client,cleaning}.py         # Hardened EDS client, EUR/DST/cutover cleaning
│   ├── network/build_dk_dual_island.py       # Single-source pandapower->PyPSA dual-island builder
│   └── optimization/dispatch.py              # Native N-1 SCLOPF, Mode A lab & AC PF audit
├── tests/                                    # 68 unit, physics, security, AST & AppTest checks
├── .streamlit/config.toml                    # Nordic TSO light theme & headless config
├── Makefile                                  # install, smoke, probe, test, all, app, check-app-env
├── pyproject.toml                            # dependencies = [], Python 3.11, -W error warnings
├── requirements.txt                          # Strictly 5 pinned cloud web packages
├── requirements-pipeline.txt                 # 8 pinned offline grid/solver/test packages
└── LICENSE                                   # MIT License
```

---

## Documentation, References & License

- Architecture Decision Records & Deviations: [`docs/DEVIATIONS.md`](docs/DEVIATIONS.md) (`ADR-001`–`ADR-007`)
- Machine-Readable Digest & Verified Code Anchors: [`docs/PROJECT_DIGEST.json`](docs/PROJECT_DIGEST.json)
- Official Data, Model & Solver References: [`docs/REFERENCES.md`](docs/REFERENCES.md)
- Phase Engineering Reports: [`phase_0.md`](reports/phase_0.md) · [`phase_1_probe.md`](reports/phase_1_probe.md) · [`phase_1.md`](reports/phase_1.md) · [`phase_2.md`](reports/phase_2.md) · [`phase_3.md`](reports/phase_3.md) · [`phase_4.md`](reports/phase_4.md) · [`phase_5.md`](reports/phase_5.md) · [`phase_6.md`](reports/phase_6.md)
- **Authors:** [Jiawen (@JW2000Cc)](https://github.com/JW2000Cc) & [ViviChoi (@ViviChoi)](https://github.com/ViviChoi)
- **Live Interactive Cockpit:** [https://dk-grid-hvdc-wind.streamlit.app](https://dk-grid-hvdc-wind.streamlit.app)
- **Companion Denmark Market Project (Track 1):** [dk-bess-ancillary](https://github.com/ViviChoi/dk-bess-ancillary) ([Live App](https://dk-bess-ancillary.streamlit.app)) — Denmark BESS Multi-Market Revenue Stacking (DK1 vs. DK2)
- **License:** [MIT License](LICENSE) — Copyright (c) 2026 Jiawen and ViviChoi.

> *Data: Energinet Energi Data Service (DK1 & DK2). Engine: PyPSA (Dual-Island SCLOPF & AC PF) & HiGHS. MIT License*
