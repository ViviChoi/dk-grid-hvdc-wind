# Phase 3 — Native `PyPSA + HiGHS` N-1 SCLOPF Engine & Dual-Slack AC Audit

## 1. Optimization Formulation (Zero Hand-Written PTDF/LODF)

All dispatch scenarios run natively via `PyPSA 1.2.4` + `linopy 0.10.1` + `HiGHS 1.16.1` (`dual simplex`, `include_objective_constant = False`):

- **Decision variables (168 h coupled LP):**
  - Generator active dispatch $p_{g,t} \ge 0$ (`wind`, `thermal`, `balancing`, `load_shedding`)
  - Paired unidirectional lossy HVDC Link sending flows $f^{12}_t, f^{21}_t \in [0, C_{\text{GB}}]$ (`GB_DK1_to_DK2`, `GB_DK2_to_DK1`)
  - Optional nodal BESS (`DK1_BESS`, `DK2_BESS`): store $p^{\text{ch}}_{s,t}$, dispatch $p^{\text{dis}}_{s,t}$, and cyclic state of charge $e_{s,t}$ with $\eta_{\text{ch}} = \eta_{\text{dis}} = \sqrt{0.85} = 0.921954$ and `cyclic_state_of_charge = True`
- **Objective (strictly non-negative costs, EUR):**
  - Wind curtailment marginal cost: `0.0 EUR/MWh`
  - Great Belt wheeling epsilon: `0.01 EUR/MWh` (plus `2.5%` physical cable loss $\eta = 0.975$ on both unidirectional links)
  - BESS degradation wear cost: $c_{\text{deg}} \in \{20.0, 0.0\}$ EUR/MWh on $p^{\text{dis}}_{s,t}$
  - Thermal PV merit order (`G_PV0..3`): $\max(\text{DA}_t, 0) + \Delta_i$ where $\Delta^{\text{DK1}} = [2, 10, 18, 26]$, $\Delta^{\text{DK2}} = [4, 12, 20, 28]$ EUR/MWh
  - Slack balancing reserve (`G_SLACK`): $\max(\text{clip}(\text{Imb}_t, 105, 500), \max(\text{DA}_t, 0) + 35)$ EUR/MWh
  - Emergency load shedding: `VOLL = 3,000 EUR/MWh`
- **Constraints:**
  - Nodal power balance per bus & hour with exact receiving-end link efficiency (`p1 = -0.975 * p0`)
  - Native linear DC KVL and thermal flow bounds on all `30` lines and `10` transformers in base N-0
  - Native `n.optimize.optimize_security_constrained(branch_outages=outage_lines, solver_name="highs")` adding exact N-1 security constraints for the Top-6 critical HV lines (`DK1_L02_1_2`, `DK1_L03_1_3`, `DK1_L05_2_3`, `DK2_L02_1_2`, `DK2_L03_1_3`, `DK2_L05_2_3`)
  - Strictly non-negative cost table guarantees zero simultaneous HVDC loop flow, zero simultaneous BESS store/dispatch, zero paid-sink Slack distortion, and nested-set cost monotonicity across `S3b <= S3a <= S2 <= S1` and `0 MW >= 300 MW >= 600 MW`.

Note: IEEE-14 transformers are lossless (`r = 0`), causing PyPSA's informational `pypsa.consistency` warning on linear load flow; no numerical conditioning or primal-dual gap issues occurred (`P-D objective error ≈ 0`).

## 2. Dual-Slack AC Power-Flow Audit Protocol

`run_dual_slack_ac_audit()` in `src/dk_grid/optimization/dispatch.py` executes the locked 4-step handoff (guarded against unoptimized networks and accidental double invocation via `_dk_ac_audit_applied`):

1. Snapshot LP dispatch `lp_gen_p`, DC line flows `dc_line_p0`, and DC transformer flows `dc_trafo_p0` **before** `n.pf()` overwrites them in place.
2. Pin optimal active injections (`generators_t.p_set = lp_gen_p`, `links_t.p_set = links_t.p0`, and `storage_units_t.p_set = p_dispatch - p_store`, verified directly against an equivalent `Load` element in `tests/test_dk_grid.py` to `< 1e-9 p.u.`).
3. Run native Dual-Slack Newton-Raphson AC power flow `n.pf(use_seed=True)` across both islands simultaneously (`DK1_G_SLACK` and `DK2_G_SLACK` independently absorb AC resistive losses while PV buses hold `v_mag_pu_set`).
4. Compute apparent power loading $\max(|S_0|, |S_1|) / S_{\text{nom}} \times 100\%$ for **both** lines and transformers, disaggregated AC-minus-DC loading gaps, residual AC overloads `> 100%`, and voltage excursions (`< 0.95` or `> 1.05 p.u.`) split by `Slack` / `PV` / `PQ` and `HV (135 kV)` / `LV (0.208 & 12–14 kV)`.

## 3. Scenario Matrix & Verification Gates (`8` Mode B + `99` Mode A)

| Scenario | Great Belt Mode / Cap | BESS (`100/200 + 50/100`) | Status | `opt_solve_time_s` | `pf_solve_time_s` | AC Conv (`336` island-snaps) |
|---|---|---|---:|---:|---:|---:|
| `s1_rigid_hvdc_baseline` | Rigid 2025 actual (`600 MW`) | No | `ok / optimal` | `0.7948 s` | `1.9621 s` | `100.0%` |
| `s2_dynamic_hvdc_valve` | Dynamic (`600 MW`) | No | `ok / optimal` | `0.6831 s` | `1.9499 s` | `100.0%` |
| `s3a_dynamic_hvdc_bess_deg20` | Dynamic (`600 MW`) | Yes (`c_deg = 20`) | `ok / optimal` | `0.8305 s` | `2.0636 s` | `100.0%` |
| `s3b_dynamic_hvdc_bess_deg0` | Dynamic (`600 MW`) | Yes (`c_deg = 0`) | `ok / optimal` | `0.8416 s` | `1.9921 s` | `100.0%` |
| `s4_gb300_no_bess` | Dynamic (`300 MW`) | No | `ok / optimal` | `0.6932 s` | `2.0030 s` | `100.0%` |
| `s4_gb300_bess_deg20` | Dynamic (`300 MW`) | Yes (`c_deg = 20`) | `ok / optimal` | `0.8332 s` | `2.0038 s` | `100.0%` |
| `s4_gb0_no_bess` | Dynamic (`0 MW` split) | No | `ok / optimal` | `0.6953 s` | `1.9595 s` | `100.0%` |
| `s4_gb0_bess_deg20` | Dynamic (`0 MW` split) | Yes (`c_deg = 20`) | `ok / optimal` | `0.8438 s` | `2.0138 s` | `100.0%` |

*(Per-scenario timing values above are rounded to 4 decimals directly from `data/processed/kpis_summary.json`; exact sums match `mode_b_total_opt_time_s` and `mode_b_total_pf_time_s` below.)*

- **End-to-end runtime (`python -m dk_grid.pipeline`, warm zero-HTTP reuse):**
  - Mode B (`8` × `168 h` N-1 SCLOPF + Dual-Slack AC PF): **`25.2391 s` wall** (`mode_b_total_opt_time_s = 6.2154 s`, `mode_b_total_pf_time_s = 15.9478 s`)
  - Mode A (`99` single-hour Peak Stress Hour HVDC sweeps + AC PF via template `.copy()`): **`45.6088 s` wall**
  - Full pipeline total (incl. Parquet/JSON serialization & fixed-point sizing): **`71.4978 s`**
- **Runtime physical assertions (enforced in `dispatch.py` & `tests/test_pipeline_outputs.py`):**
  - Simultaneous HVDC loop flow `max(min(p_12, p_21))`: **`0.0 MW`** (`< 1e-4 MW`)
  - HVDC efficiency error `|p_1/p_0 + 0.975|`: **`<= 1.11e-16`** (`< 1e-4`)
  - Simultaneous BESS store/dispatch: **`0.0 MW`** (`< 1e-4 MW`)
  - BESS cyclic SOC wrap error: **`<= 1.42e-14 MWh`** (`< 1e-4 MWh`)
  - Cost decomposition vs HiGHS objective: exact match (`< 1e-2 EUR` asserted in `tests/test_pipeline_outputs.py`; measured hourly-sum parity residual `<= 1.86e-9 EUR` across all `8` scenarios)
  - Software stack: `PyPSA 1.2.4`, `HiGHS 1.16.1`, `pandas 2.3.3`

## 4. H2 Post-Dispatch Unclipped Imbalance Ledger

Because the LP embeds non-negative DA-anchored merit order to preserve convexity and avoid paid-sink distortion, real unclipped 2025 negative imbalance prices (`-825.85 .. +1,581.19 EUR/MWh` inside the storm week) are evaluated separately post-dispatch:

`bess_unclipped_imb_revenue_eur = sum((p_dis_dk1 - p_ch_dk1) * imb_dk1 + (p_dis_dk2 - p_ch_dk2) * imb_dk2)`

This cleanly separates physical system redispatch savings (LP objective) from price-taker merchant arbitrage under extreme negative imbalance settlement.
