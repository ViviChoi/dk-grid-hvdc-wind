# Phase 0 — Environment & PyPSA Dual-Island HVDC + Dual-Slack AC Smoke

## 1. Environment & Dual Dependency Isolation
- Python runtime: CPython `3.11.17` in local `.venv` bootstrapped via `uv`.
- `pyproject.toml`: `build-system` `requires = ["setuptools>=77.0"]`, `requires-python = ">=3.11,<3.12"`, `license = "MIT"`, **`dependencies = []`**.
- `requirements.txt` (strictly 5 exact-pinned web packages verified by `make check-app-env`):
  - `numpy==2.4.6`
  - `pandas==2.3.3`
  - `plotly==7.2.0`
  - `pyarrow==26.0.1`
  - `streamlit==1.68.0`
- `requirements-pipeline.txt` (8 exact-pinned offline grid/solver/test packages, zero overlap with `requirements.txt`):
  - `highspy==1.16.1`, `linopy==0.10.1`, `pandapower==3.5.6`, `pypsa==1.2.4`, `pytest==9.2.0`, `pyyaml==6.0.5`, `requests==2.34.2`, `scipy==1.17.1`

## 2. `pandapower.networks.case14()` → `PyPSA` Mapping & Parity Verification
- Inspecting PyPSA `1.2.4`'s `import_from_pandapower_net()` revealed it is beta, fails with `ValueError: Names for Load must be unique.` on `case14()`, omits shunts and transformer taps, and emits `FutureWarning`s.
- We implemented an explicit table mapper in `src/dk_grid/smoke_check.py` preserving per-unit impedances, line charging susceptance using `case14()`'s native `f_hz = 60.0` (avoiding a `50/60` = `-16.7%` susceptance distortion), transformer tap ratios and magnetizing admittances (`r, x * ratio_to_base` and `g, b / ratio_to_base` matching PyPSA's `s_nom` normalization), and shunt admittances (`g, b = MVAr * scale / vn_kv^2`, yielding Siemens on PyPSA's 1 MVA internal base).
- Scaling law verified: power/thermal limits scale by `scale` (`DK1 = 10×` → `2,590 MW` base peak; `DK2 = 7×` → `1,813 MW` base peak), line `r, x` divide by `scale`, line `b, g` and shunt `b, g` multiply by `scale`, keeping per-unit voltage drops and angles invariant. Slack generators enforce `p_min_pu = 0.0` (matching `case14.ext_grid.min_p_mw` and preventing paid-sink phantom negative cost in LP/MILP).
- Parity at `scale = 1.0` against `pandapower.runpp(case14(), numba=False)`:
  - `f_hz_used = 60.0 Hz`
  - `max_dv_pu = 6.20e-12 p.u.` (`< 1e-6 p.u.` solver-precision threshold)
  - `max_dp_mw = 4.59e-9 MW` (`< 1e-4 MW` solver-precision threshold)
- Note: IEEE 14-bus transformers are lossless (`r = 0`), which triggers an informational `pypsa.consistency` warning during linear load flow; no numerical issues occurred in HiGHS LP or Newton-Raphson AC PF. Synthetic non-zero `pfe_kw` / `i0_percent` transformer parity is verified directly in `tests/test_smoke_env.py`.

## 3. Dual-Island + Paired Lossy HVDC Link + SCLOPF + Dual-Slack AC PF Mechanics
Run command: `.venv/bin/python -m dk_grid.smoke_check --mode pypsa`

| Metric | Verified Value | Gate |
|---|---|---|
| `len(n.sub_networks)` | `2` (`DK1_*`, `DK2_*`) | strictly `2` |
| Cross-island AC lines/transformers | `0` | strictly `0` |
| Slack generators per sub-network | `{"0": 1, "1": 1}` | strictly `1` each |
| Min generator dispatch (`p_min_pu = 0.0`) | `0.0 MW` | `>= -1e-6 MW` |
| HV line outages (`v_nom >= 100 kV`) | `DK1_L02_1_2`, `DK1_L03_1_3`, `DK2_L02_1_2` | HV lines only |
| SCLOPF status (`HiGHS 1.16.1`, 3 outages, 3h) | `("ok", "optimal")`, `75` simplex iters, `0.00s` | `("ok", "optimal")` |
| Objective value | `304,316.10 EUR` | finite optimal |
| `GB_DK1_to_DK2` sending flow `[t0, t1, t2]` | `[600.0, 600.0, 0.0] MW` | `max > 10 MW` |
| `GB_DK2_to_DK1` sending flow `[t0, t1, t2]` | `[0.0, 0.0, 600.0] MW` | `max > 10 MW` |
| Great Belt net flow `[t0, t1, t2]` | `[+600.0, +600.0, -600.0] MW` | in `[-600, +600] MW` |
| Max simultaneous loop flow `min(p_12, p_21)` | `0.0 MW` | `< 1e-4 MW` |
| Max lossy efficiency error `|p_1/p_0 + 0.975|` | `0.0` (both directions) | `< 1e-4` |
| Dual-Slack `n.pf(use_seed=True)` convergence | `1.0` (`6 / 6` island-snapshots) | `100%` |
| AC bus voltage range `v_mag_pu` | `1.01000 – 1.09000 p.u.` | in `[0.85, 1.15]` |
| Slack loss absorption (`DK1_G_SLACK`) | `[33.996, 37.719, 38.284] MW` | finite |
| Slack loss absorption (`DK2_G_SLACK`) | `[27.303, 26.582, 15.641] MW` | finite |

### Exact Dual-Slack AC Workflow (Locked for Tasks 3–4)
1. Call `n.determine_network_topology()` and assert `len(n.sub_networks) == 2` with 1 `Slack` generator per sub-network (`p_min_pu = 0.0`).
2. Solve N-1 SCLOPF via `n.optimize.optimize_security_constrained(branch_outages=..., solver_name="highs", model_kwargs={"include_objective_constant": False})`.
3. Copy optimal active setpoints: `n.generators_t.p_set = n.generators_t.p.copy()` and `n.links_t.p_set = n.links_t.p0.copy()`.
4. Run `n.pf(use_seed=True)`. Each island's `Slack` generator remains free to absorb its own AC resistive losses independently while PV buses hold `v_mag_pu_set`.
