# Phase 4 — Mode B 8-Scenario Results, Mode A HVDC Lab & Formal H1–H4 Verdicts

> **Stylized Benchmark Disclosure:** Stylized Dual-Island AC+HVDC Benchmark (`2 × IEEE 14-Bus` + `600 MW` lossy Great Belt HVDC Link) driven by live 2025 Energinet DK1/DK2 wind, load, Great Belt exchange, and price data (`2025-06-23 00:00` .. `2025-06-29 23:00` DK, `168 h`). All ratios explicitly state their denominator.

## 1. Complete 8-Scenario Mode B Summary (`168 h` Storm Week)

Denominator notes: `Curt (%)` divides by total available wind (`491,182.95 MWh` = `359,835.37 MWh` DK1 + `131,347.58 MWh` DK2); `GB Util (%)` divides mean `|gb_net_flow_mw|` by the **`600.0 MW` nominal commercial capacity** across all scenarios; `BESS EFC` divides total discharge by `300.0 MWh` (`200 + 100 MWh`). Emergency load shedding and Slack balancing reserve (`G_SLACK`) equal **`0.0 MWh`** in all 8 scenarios.

| Scenario | Total Cost (EUR) | Thermal (EUR) | Wear (EUR) | Curt (MWh) | Curt (%) | GB Util (600 MW) | GB Loss (MWh) | BESS Dis (MWh / EFC) | Max AC Line (%) | Max AC Trafo (%) | AC–DC Gap Max (%) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `s1_rigid_hvdc_baseline` | `15,585,864` | `15,585,325` | `0` | `79,584.5` | `16.20%` | `53.47%` | `1,347.4` | `0.0` / `0.00` | `79.11%` | `94.20%` | `33.90%` |
| `s2_dynamic_hvdc_valve` | `13,950,638` | `13,950,296` | `0` | `51,657.2` | `10.52%` | `33.85%` | `853.1` | `0.0` / `0.00` | `80.92%` | `93.84%` | `37.91%` |
| `s3a_dynamic_hvdc_bess_deg20` | `13,813,537` | `13,777,739` | `35,449` | `50,794.3` | `10.34%` | `34.56%` | `870.9` | `1,772.5` / `5.91` | `80.92%` | `93.84%` | `37.91%` |
| `s3b_dynamic_hvdc_bess_deg0` | `13,766,252` | `13,765,901` | `0` | `50,429.0` | `10.27%` | `34.89%` | `879.3` | `3,169.6` / `10.57` | `80.92%` | `93.84%` | `37.91%` |
| `s4_gb300_no_bess` | `14,060,738` | `14,060,471` | `0` | `52,141.8` | `10.62%` | `26.49%` | `667.7` | `0.0` / `0.00` | `80.89%` | `93.84%` | `37.91%` |
| `s4_gb300_bess_deg20` | `13,919,543` | `13,881,766` | `37,505` | `51,185.9` | `10.42%` | `26.95%` | `679.1` | `1,875.3` / `6.25` | `80.89%` | `93.84%` | `37.91%` |
| `s4_gb0_no_bess` | `14,560,990` | `14,560,990` | `0` | `64,272.1` | `13.09%` | `0.00%` | `0.0` | `0.0` / `0.00` | `76.28%` | `92.94%` | `34.15%` |
| `s4_gb0_bess_deg20` | `14,415,368` | `14,372,104` | `43,264` | `63,342.0` | `12.90%` | `0.00%` | `0.0` | `2,163.2` / `7.21` | `76.28%` | `92.94%` | `34.21%` |

*(HVDC wheeling cost `<= 539 EUR` omitted from columns above for readability; exact sum matches HiGHS objective `< 1e-2 EUR` asserted in `tests/test_pipeline_outputs.py` and `<= 1.86e-9 EUR` measured. Strict nesting holds: `S3b <= S3a <= S2 <= S1`, `0 MW >= 300 MW >= 600 MW`, `BESS <= no-BESS`.)*

## 2. Formal H1–H4 Hypothesis Verdicts

| ID | Hypothesis | Verdict | Primary Quantitative Result |
|---|---|---|---|
| **H1** | Dynamic Great Belt HVDC valve cuts storm cost & curtailment | **`PASS`** | **`-10.49%` cost** (`-1,635,226 EUR`) / **`-35.09%` curtailment** (`-27,927.2 MWh`), `S2` vs `S1` |
| **H2** | BESS wear hurdle (`20 EUR/MWh`) separates high-value arbitrage from curtailment | **`PASS`** | **`-44.08%` cycling eliminated** (`1,397.2 MWh`, `8.47 EUR/MWh` gross `< 20`) vs **`77.35 EUR/MWh`** avg net retained |
| **H3** | Non-linear Great Belt contingency cliff & landing BESS buffering | **`PASS`** | **`5.54×` cost / `26.04×` curtailment cliff** (`0` vs `300 MW` loss); **`23.86%` BESS buffering** at `0 MW` |
| **H4** | Dual-Slack AC PF validates convergence while exposing DC-OPF blind spots | **`MIXED`** | **`100.0%` AC convergence** (`2,688/2,688` + `99/99`), **`37.91%` max AC–DC gap**, **`3` Mode A residual overloads** |

### Detailed Evidence & Caveats

- **H1 (`PASS`) — Dynamic Great Belt HVDC Valve (`S2` vs `S1`):**
  - System cost falls `15,585,864 → 13,950,638 EUR` (`-1,635,226 EUR`, **`-10.49%`**); wind curtailment drops `79,584.5 → 51,657.2 MWh` (`-27,927.2 MWh`, **`-35.09%`**); Great Belt throughput drops `53,895.9 → 34,122.1 MWh` (`53.47% → 33.85%` of `600 MW`), flipping from `65 h` east / `103 h` west in `S1` to `83 h` east / `58 h` west / `27 h` idle in `S2` (`8` hours hitting full `600 MW`).
  - **ADR-006 Transit-Corridor Caveat:** Real 2025 `S1` flows reflect DK1 importing from DK2/SE while exporting heavily westward to GB (`Viking Link`), NO, and NL (`COBRAcable`). Because those external interconnectors are excluded from this 2-island benchmark, the apparent `S1 → S2` gap upper-bounds what Great Belt re-optimization alone achieves in real Nordic/Continental market coupling.

- **H2 (`PASS`) — BESS Wear Hurdle (`c_deg = 20` vs `0 EUR/MWh`, `S3a` vs `S3b`):**
  - Adding `20 EUR/MWh` wear cuts BESS discharge from **`3,169.6 MWh` (`10.57 EFC`)** in `S3b` to **`1,772.5 MWh` (`5.91 EFC`)** in `S3a` — eliminating **`1,397.2 MWh` (`-44.08%`)** of cycling!
  - Exact hourly count decomposition: **`16` `wear_eliminated_discharge_hours`** (hours discharging in `S3b` that drop to `0 MW` in `S3a`) and **`6` `curtailment_beats_bess_hours`** (hours where `S3a` curtails more wind than `S3b`).
  - Economic boundary separation: the eliminated `1,397.2 MWh` earned only **`8.47 EUR/MWh` gross** (`< 20 EUR/MWh` wear hurdle), whereas the retained `1,772.5 MWh` in `S3a` deliver **`77.35 EUR/MWh` average net value** (`+137,101 EUR` total system savings vs `S2`).
  - Under the **real unclipped 2025 imbalance-price ledger** (post-dispatch): `S3a` earns **`+152,658 EUR` gross / `+117,209 EUR` net after wear** (charging `860.1 MWh` during negative imbalance hours), vs `S3b` earning only **`+89,449 EUR`** (`1,471.3 MWh` charged during negative imbalance hours) — proving that ignoring wear destroys real merchant revenue as well!

- **H3 (`PASS`) — Non-Linear Great Belt Contingency Cliff (`600 → 300 → 0 MW`):**

  | GB Cap (MW) | BESS (`20 €/MWh`) | Total Cost (EUR) | Δ Cost vs `600` No-BESS | Curt (MWh) | Δ Curt vs `600` No-BESS | BESS Saving (EUR) | Shock Buffered (%) | DK1 Curt (MWh) | DK1 / DK2 Thermal (MWh) |
  |---:|---|---:|---:|---:|---:|---:|---:|---:|---:|
  | `600.0` | Off (`S2`) | `13,950,638` | `0` | `51,657.2` | `0.0` | `137,101` | `0.00%` | `51,588.1` | `152,959.6` / `122,779.7` |
  | `600.0` | On (`S3a`) | `13,813,537` | `-137,101` | `50,794.3` | `-863.0` | `137,101` | `0.00%` | `50,794.3` | `152,891.7` / `122,315.4` |
  | `300.0` | Off | `14,060,738` | **`+110,100`** (`+0.79%`) | `52,141.8` | **`+484.5`** (`+0.94%`) | `141,195` | `128.24%` | `52,072.6` | `149,174.0` / `126,864.5` |
  | `300.0` | On | `13,919,543` | `-31,094` | `51,185.9` | `-471.4` | `141,195` | **`128.24%`** | `51,185.9` | `149,014.3` / `126,410.7` |
  | `0.0` | Off | `14,560,990` | **`+610,352`** (`+4.38%`) | `64,272.1` | **`+12,614.8`** (`+24.42%`) | `145,622` | `23.86%` | `64,202.9` | `157,999.6` / `129,501.5` |
  | `0.0` | On | `14,415,368` | `+464,731` | `63,342.0` | `+11,684.7` | `145,622` | **`23.86%`** | `63,342.0` | `157,350.1` / `129,602.7` |

  - The second `300 MW` loss is dramatically steeper than the first: **`5.54×` in cost** (`+610,352` vs `+110,100 EUR`) and **`26.04×` in curtailment** (`+12,614.8` vs `+484.5 MWh`), all with **`0.0 MWh` load shedding** and **`0.0 MWh` emergency Slack balancing** (note: `dk1_peaking_mwh` / `dk2_peaking_mwh` are `0.0 MWh` because `G_PV0..3` thermal units absorb the full island deficit: `+5,040.0 MWh` in `DK1` during tight hours and `+6,721.8 MWh` in `DK2`!).
  - At `300 MW`, landing BESS (`141,195 EUR` saving) **more than offsets** the `+110,100 EUR` derate (`128.24%` buffered vs `S2` no-BESS). At `0 MW` full split, landing BESS saves **`145,622 EUR` (`23.86%` buffered)**.

- **H4 (`MIXED`) — Dual-Slack AC Physics Audit & Disaggregated Voltage Attribution:**
  - **Convergence:** `2,688 / 2,688` Mode B island-snapshots (**`100.0%`**) and `99 / 99` Mode A sweep cases (**`100.0%`**).
  - **AC vs DC reactive loading divergence:** max AC-minus-DC loading gap reaches **`30.53%`** on lines and **`37.91%`** on transformers (mean absolute gap `4.34%` across all 8 scenarios).
  - **Residual AC overloads `> 100%`:** **`0`** branch-hours in Mode B intact N-0 post-SCLOPF, vs **`3` post-contingency points in Mode A**:
    - `Outage: DK2_L03_1_3` at `-600 MW`: **`102.74%`** (`100.0%` DC)
    - `Outage: DK2_L03_1_3` at `-500 MW`: **`101.98%`** (`100.0%` DC)
    - `Outage: DK1_L03_1_3` at `+300 MW`: **`100.99%`** (`100.0%` DC)
  - **Disaggregated `> 1.05 p.u.` bus-hours across ALL 8 scenarios (`37,632` total bus-hours; `0` undervoltages `< 0.95 p.u.`):**

    | Bus Class | Voltage Level | Bus-Hours `> 1.05 p.u.` | Min–Max `v_mag_pu` | Cause |
    |---|---|---:|---|---|
    | `Slack` (`DK1_b0`, `DK2_b0`) | HV (`135 kV`) | **`2,688`** (`8×2×168`) | `1.060–1.060 p.u.` | Native IEEE-14 `vm_pu = 1.06` setpoint |
    | `PQ` (`DK1_b3/b4`, `DK2_b3/b4`) | HV (`135 kV`) | **`0`** | **`1.002–1.040 p.u.`** | Safely inside `[0.95, 1.05]` — zero HV wind runaway |
    | `PV` (`DK1_b1/b2`, `DK2_b1/b2`) | HV (`135 kV`) | **`0`** | `1.010–1.045 p.u.` | Native IEEE-14 `1.045 / 1.010` setpoints |
    | `PV` (`DK1_b5/b7`, `DK2_b5/b7`) | LV (`0.208 / 12 kV`) | **`5,376`** (`8×4×168`) | `1.070–1.090 p.u.` | Native IEEE-14 `vm_pu = 1.07 / 1.09` setpoints |
    | `PQ` (remaining `7` LV buses/island) | LV (`0.208 / 14 kV`) | **`14,158`** | `1.010–1.078 p.u.` | Pulled upward by adjacent `b5=1.07` & `b7=1.09` PV buses |
    | **Total** | All `28` buses | **`22,222`** | `1.002–1.090 p.u.` | `2,688 + 0 + 0 + 5,376 + 14,158 = 22,222` exact |

  - Verdict is strictly **`MIXED`**: Dual-Slack AC PF is numerically rock-solid, yet relying solely on linear DC OPF misses reactive-power loading gaps up to **`37.91%`** (`30.53%` lines, `37.91%` trafos) and `3` post-contingency residual AC overloads up to `102.74%`.

## 3. Mode A — 99-Point Peak Wind Stress Hour HVDC Valve & Outage Lab

Evaluated at **`hour_idx = 29` — `2025-06-24 05:00` DK** (`DK1`: `3,842.55 MW` wind / `2,251.08 MW` load = `170.70%`, `DA = 4.47`, `imb = -1.95`; `DK2`: `1,165.76 MW` wind / `1,257.39 MW` load = `92.71%`, `DA = 4.14`, `imb = -0.72`; historical Great Belt `-577.50 MW` westward):

- **Coverage:** `Base N-0` (`13` pts), `6` AC N-1 line outages (`78` pts), `Great Belt 50%` (`7` pts), `Great Belt 0%` (`1` pt) = **`99` pts**, **`2,772` node rows**, **`4,059` edge rows**, **`100.0%` AC PF convergence** (`v_mag_pu ∈ [0.998, 1.090]`).
- **Economic optimum across intact & outage cases:** **`+100 MW` (`DK1 → DK2`)** minimizes cost at **`1.00 EUR/h`** (`0.01 EUR/MWh × 100 MW`), because `97.5 MW` delivered displaces DK2's entire `91.63 MW` net thermal need. Pushing westward to `-600 MW` spikes cost to **`5,635.87 EUR/h`** (`Base N-0`, or **`7,140.03 EUR/h`** under `Outage: DK2_L03_1_3`) and pushes curtailment to **`2,176.47 MW`**. Pushing eastward from `+100` to `+600 MW` merely swaps `DK1` curtailment for `DK2` curtailment (total falls `1,497.34 → 1,484.84 MW` solely via `2.5%` HVDC cable losses).
- **LP Basis Degeneracy Disclosure:** Because all wind generators share identical `0.0 EUR/MWh` curtailment cost, HiGHS can pivot curtailment between wind buses (e.g., `Horns Rev` at `b2` vs `West/North Jutland` at `b1`/`b4`) at identical LP objective value. In `Base N-0`, this produces a V-shaped **`dk1_max_ac_loading_pct` dip at `-500 MW` (`60.7% → 38.0% → 64.5%`)** — `1` reversal `> 10 pp` in `Base N-0`, `2` total across all `9` outage cases — transparently flagged in `kpis_summary.json["metadata"]["mode_a_degeneracy_note"]`.

## 4. Three Extreme Storm-Day Snapshots (Page 5 Post-Mortem Cards)

| Rank & Archetype | Date | Key Storm Signals | `S1` → `S2` → `S3a` Cost (EUR) | `S1` → `S2` → `S3a` Curt (MWh) | `S3a` BESS Dis (MWh) |
|---|---|---|---|---|---:|
| **1. Peak Wind & Westward Transit** | `2025-06-24` | DK1 `181.8%` pen, GB `-578` to `-60 MW`, `14 h` neg imb | `624,847 → 489,908 → 469,520` | `20,012 → 15,535 → 15,234` | `276.6` |
| **2. Deepest Negative Imbalance** | `2025-06-29` | Min imb **`-825.85 EUR/MWh`**, `15 h` neg imb, GB `-588..+193 MW` | `523,179 → 119,566 → 119,567` | `22,680 → 14,291 → 13,963` | `0.0` *(charged `325.4 MWh`; `-328.2 MWh` curt vs `S2`)* |
| **3. Peak Eastward GB & Tight Load** | `2025-06-26` | GB peak **`+592 MW`**, `DK1` pen `40.5%`, load `4,976 MW` | `8,151,465 → 8,066,614 → 8,061,556` | `0 → 0 → 0` | `305.0` |

## 5. `data/processed/` Artifact Inventory (Fixed-Point Byte-Exact)

| File | Bytes |
|---|---:|
| `dk_year_2025_hourly.parquet` | `822,242` |
| `ac_physics_audit_168h.parquet` | `101,308` |
| `mode_a_topology_edges.parquet` | `97,032` |
| `hourly_dispatch_168h.parquet` | `90,173` |
| `scenario_summary.parquet` | `53,420` |
| `kpis_summary.json` | `46,036` |
| `dk_storm_week_2025.parquet` | `40,194` |
| `mode_a_topology_nodes.parquet` | `31,592` |
| `mode_a_hvdc_valve_sweep.parquet` | `20,629` |
| `great_belt_contingency.parquet` | `17,938` |
| `ac_bus_voltage_summary.parquet` | `10,751` |
| `hypotheses_verdicts.parquet` | `10,292` |
| **Total (`12` files, hard ceiling `10,485,760` B / `10 MiB`)** | **`1,341,607` B (`1.28 MiB`)** |

## 6. Danish / Nordic TSO Reality Limits

1. **Stylized topology vs Energinet SCADA grid:** `2 × IEEE-14` omits Energinet's real 400/150 kV substations, radial North Sea island grids, cable reactive compensation, OLTC voltage control, and SVC/STATCOM hardware.
2. **Missing external interconnectors (ADR-006):** `Viking Link` (GB), `COBRAcable` (NL), `Skagerrak` (NO), `Konti-Skan` / `Øresund` (SE), and DK1–Germany AC lines are excluded, so `S1` historical flows appear less optimal than in real European market coupling.
3. **Steady-state hourly LP vs EMT/frequency dynamics:** Hourly SCLOPF + AC PF cannot capture millisecond LCC HVDC commutation failures, post-trip inertial/FFR/FCR frequency nadir, or 15-minute intra-hour ramping spikes (`PT15M`).
4. **Perfect foresight & price-taker settlement:** Both 168h BESS dispatch and the unclipped imbalance ledger assume perfect week-ahead foresight and zero price impact; real battery operators face forecast errors and self-cannibalizing imbalance spreads.
