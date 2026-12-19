# Phase 2 — Dual-Island `2 × IEEE-14` Network Assembly & S1 Rigid HVDC Baseline

> **Stylized Benchmark Disclosure:** This network uses two cloned `pandapower.networks.case14()` AC templates (`DK1` Continental Europe & `DK2` Nordic) scaled to Danish MW proportions and bridged solely by a `600 MW` lossy Great Belt HVDC `Link` pair. It is NOT Energinet's real 400/150 kV SCADA grid.

## 1. Network Topology & Element Inventory

Built via the single-source-of-truth mapper in `src/dk_grid/network/build_dk_dual_island.py` (ADR-001, ADR-002, ADR-007) driven by `config.yaml`:

| Component | Total (`DK1 + DK2`) | DK1 (`10×` scale) | DK2 (`7×` scale) | Notes |
|---|---:|---:|---:|---|
| AC Buses (`Bus`) | `28` | `14` (`DK1_b0..b13`) | `14` (`DK2_b0..b13`) | Planar mirrored schematic (`DK1_b3` at `4.5,1.8` ↔ `DK2_b3` at `6.5,1.8`) |
| AC Lines (`Line`) | `30` | `15` (`7` HV 135 kV, `8` LV 0.208 kV) | `15` (`7` HV 135 kV, `8` LV 0.208 kV) | Zero cross-island AC branches |
| Transformers (`Transformer`) | `10` | `5` (`700 MVA` each) | `5` (`490 MVA` each) | Pi-model preserving IEEE-14 taps (`0.978`, `0.969`, `0.932`, `1.0`) & iron/mag losses |
| Shunts (`ShuntImpedance`) | `2` | `1` (`DK1_SH0`) | `1` (`DK2_SH0`) | Scaled `g, b = MVAr * scale / vn_kv^2` |
| Loads (`Load`) | `22` | `11` (`1,768.6–3,762.5 MW` storm sum) | `11` (`1,085.1–1,966.5 MW` storm sum) | Energinet hourly total split by IEEE-14 bus shares |
| Wind Generators (`wind`) | `7` | `4` (`4,471.78 MW` sum of 168h peaks) | `3` (`1,512.40 MW` sum of 168h peaks) | `marginal_cost = 0.0 EUR/MWh` |
| PV Thermal Units (`thermal`) | `8` | `4` (`1,400 + 3×1,000 = 4,400 MW`) | `4` (`980 + 3×700 = 3,080 MW`) | `max(DA, 0) + [2,10,18,26]` / `[4,12,20,28] EUR/MWh` |
| Slack Balancing (`balancing`) | `2` | `1` (`DK1_G_SLACK`, `4,500 MW`) | `1` (`DK2_G_SLACK`, `3,150 MW`) | `p_min_pu = 0.0`, `control = "Slack"` (1 per sub-network) |
| Load Shedding (`load_shedding`) | `22` | `11` (`VOLL = 3,000 EUR/MWh`) | `11` (`VOLL = 3,000 EUR/MWh`) | Emergency infeasibility slack (`0.0 MWh` used in all runs) |
| HVDC Links (`HVDC`) | `2` | `GB_DK1_to_DK2` (`DK1_b3 → DK2_b3`) | `GB_DK2_to_DK1` (`DK2_b3 → DK1_b3`) | `p_nom = 600 MW`, `efficiency = 0.975`, wheeling `0.01 EUR/MWh` |
| Nodal BESS (`BESS`, S3/S4) | `2` | `DK1_BESS` (`100 MW / 200 MWh` at `DK1_b3`) | `DK2_BESS` (`50 MW / 100 MWh` at `DK2_b3`) | `RTE = 0.85` (`η = 0.921954` each way), cyclic SOC |

Topology gate (`assert_dual_island_topology`): strictly `len(n.sub_networks) == 2`, `slack_counts = {"0": 1, "1": 1}`, `cross_island_ac_branches == 0`.

## 2. Scaling Law & Nodal Wind Placement

- **Base power & impedance scaling:** `DK1` scales `case14()` by `10×` (`2,590 MW` base peak, matching DK1's ~`2.7–2.9 GW` typical demand) and `DK2` by `7×` (`1,813 MW` base peak, matching DK2's ~`1.55–1.72 GW` demand). Line `r, x` divide by `scale`, line `b, g` and shunt `b, g` multiply by `scale`, preserving IEEE-14 per-unit voltage drops and angles identically. Line charging susceptance `b` uses `case14()`'s native `f_hz = 60.0 Hz` (ADR-001).
- **2025 Storm-Week Wind Nodal Allocation (`2025-06-23`..`2025-06-29`, `168 h`):**
  - `DK1` (`359,835.4 MWh` available vs `453,632.1 MWh` load; peak `4,411.26 MW`, peak penetration `181.80%`):
    - `DK1_WIND_OFFSHORE_HORNS` (`DK1_b2`): `60%` of offshore (`969.59 MW` 168h peak)
    - `DK1_WIND_OFFSHORE_NORTH` (`DK1_b1`): `40%` of offshore (`646.40 MW`)
    - `DK1_WIND_ONSHORE_WEST` (`DK1_b1`): `55%` of onshore (`1,570.68 MW`)
    - `DK1_WIND_ONSHORE_NORTH` (`DK1_b4`): `45%` of onshore (`1,285.11 MW`)
  - `DK2` (`131,347.6 MWh` available vs `260,780.0 MWh` load; peak `1,500.57 MW`, peak penetration `102.23%`):
    - `DK2_WIND_OFFSHORE_BALTIC` (`DK2_b2`): `65%` of offshore (`628.84 MW`)
    - `DK2_WIND_OFFSHORE_KATTEGAT` (`DK2_b4`): `35%` of offshore (`338.60 MW`)
    - `DK2_WIND_ONSHORE_ZEALAND` (`DK2_b1`): `100%` of onshore (`544.96 MW`)

## 3. ADR-007 Thermal Rating Calibration & Top-6 N-1 Outages

Initial placeholder ratings (`hv = 220 MVA` base → `2,200 MVA` in `DK1`) kept N-0 loading below `52.3%` in `S1` and `55.4%` in `S2` with zero congestion-driven curtailment (ADR-007). Recalibrating thermal limits in `config.yaml` created authentic, non-vacuous N-1 thermal stress:

| Branch Class | Base MVA (`config.yaml`) | DK1 (`10×`) | DK2 (`7×`) |
|---|---:|---:|---:|
| HV 135 kV lines (`L00–L06`) | `95.0 MVA` | `950.0 MVA` | `665.0 MVA` |
| LV 0.208 kV lines (`L07–L14`) | `42.0 MVA` | `420.0 MVA` | `294.0 MVA` |
| Transformers (`T00–T04`) | `70.0 MVA` | `700.0 MVA` | `490.0 MVA` |

Locked Top-6 critical HV N-1 line outages (`outage_hv_line_indices = [2, 3, 5]`):
`DK1_L02_1_2`, `DK1_L03_1_3`, `DK1_L05_2_3`, `DK2_L02_1_2`, `DK2_L03_1_3`, `DK2_L05_2_3`. Every single-line outage keeps both islands connected (`len(n.sub_networks) == 2`).

## 4. `S1` Rigid Historical HVDC Baseline Profile (`168 h`)

Fixing `GB_DK1_to_DK2` / `GB_DK2_to_DK1` strictly to Energinet's realized 2025 `gb_flow_mw` (clamped to `[-600, +600] MW`) yields the following storm-week baseline congestion profile:

| Metric (`s1_rigid_hvdc_baseline`) | Exact Value | Notes |
|---|---:|---|
| Total system cost | **`15,585,863.55 EUR`** | `15,585,324.59 EUR` thermal + `538.96 EUR` wheeling + `0.00 EUR` balancing/LS |
| Wind curtailment | **`79,584.49 MWh`** (`16.20%`) | `DK1`: `79,485.70 MWh` (`22.09%`); `DK2`: `98.79 MWh` (`0.08%`) |
| Historical Great Belt flow range | `-587.80` to `+592.20 MW` | Mean `-113.16 MW` (westward bias); mean `|flow|` `320.81 MW` |
| Directional split (`168 h`) | `65 h` east / `103 h` west | `50 h` with `|flow| >= 450 MW`, `17 h` with `|flow| >= 550 MW` |
| Great Belt throughput / utilization | `53,895.90 MWh` / **`53.47%`** | Utilization uses **`600.0 MW`** nominal capacity denominator |
| Great Belt HVDC losses (`η = 0.975`) | **`1,347.40 MWh`** | `17,442.40 MWh` `DK1→DK2` + `36,453.50 MWh` `DK2→DK1` |
| Peak N-0 DC / AC line loading | `76.69%` / **`79.11%`** | Worst AC line: `DK1_L03_1_3` (`DK2` max: `77.67%`) |
| Peak N-0 DC / AC transformer loading | `86.88%` / **`94.20%`** | Residual AC overloads `> 100%`: **`0`** |
| AC resistive losses (Slack absorption) | `DK1`: `7,882.44 MWh`, `DK2`: `4,892.14 MWh` | Independently absorbed by `DK1_G_SLACK` and `DK2_G_SLACK` |

Why `S1` curtails heavily: per ADR-006, during high-wind storm hours (e.g., `2025-06-24 05:00`, `gb_flow_mw = -577.5 MW`), real DK1 acted as a westward transit corridor importing from DK2/SE and exporting heavily to GB (`Viking Link`), NO, and NL (`COBRAcable`). With those external corridors absent in an isolated 2-island benchmark, forced `DK2 → DK1` inflows exacerbate `DK1` wind curtailment and force replacement thermal generation in `DK2` (`148,978.3 MWh` vs `122,779.7 MWh` in `S2`).
