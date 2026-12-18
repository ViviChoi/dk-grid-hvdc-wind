# References

1. **Energinet — Energi Data Service (Open Data REST API)**
   - Portal: https://www.energidataservice.dk/
   - API base URL: `https://api.energidataservice.dk`
   - Verified 2025 datasets for DK1 (Western Denmark, Continental Europe synchronous area) and DK2 (Eastern Denmark, Nordic synchronous area) are locked in `config/eds_schema_verified.yaml` after live `/meta/dataset` inspection and 2-day probe verification (`reports/phase_1_probe.md`).

2. **Great Belt Power Link (Storebælt HVDC Interconnection)**
   - Energinet / ABB (Hitachi Energy) technical overview of the 600 MW, ±400 kV LCC HVDC submarine/underground link connecting Fraugde (DK1, Funen) and Herslev (DK2, Zealand), commissioned in 2010.
   - Standard converter station + cable resistive loss benchmark modeled in this study: `2.5%` one-way loss (`efficiency = 0.975`), giving a symmetric `[-600, +600] MW` controllable transfer corridor represented as paired unidirectional lossy `PyPSA` `Link` elements (`GB_DK1_to_DK2`, `GB_DK2_to_DK1`).

3. **IEEE 14-Bus Test Case (`pandapower.networks.case14()`)**
   - University of Washington Power Systems Test Case Archive: IEEE 14-Bus System (originally representing a portion of the American Electric Power System in the Midwestern US, February 1962).
   - Used via `pandapower.networks.case14()` as the public stylized AC topology template for BOTH cloned asynchronous islands (`DK1_*` and `DK2_*`), preserving per-unit impedances while scaling active/reactive loads, generator ratings, and thermal limits to Danish-scale proportions so the 600 MW Great Belt HVDC represents a realistic ~20–35% of island peak load.

4. **PyPSA — Python for Power System Analysis (v1.2.4)**
   - Brown, T., Hörsch, J., Schlachtberger, D. (2018). *PyPSA: Python for Power System Analysis*, Journal of Open Research Software, 6(1), 4.
   - Documentation: https://docs.pypsa.org/
   - Native capabilities used without reimplementation:
     - `n.determine_network_topology()` for verifying strictly `len(n.sub_networks) == 2` asynchronous AC sub-networks
     - `n.optimize.optimize_security_constrained(branch_outages=..., solver_name="highs")` for N-1 security-constrained linear optimal power flow (SCLOPF) with paired lossy HVDC `Link`s and multi-period `StorageUnit` BESS
     - `n.pf(use_seed=True)` for independent Dual-Slack full AC Newton-Raphson power-flow verification

5. **HiGHS Linear/MIP Optimization Solver (`highspy` v1.16.1)**
   - Huangfu, Q., & Hall, J. A. J. (2018). *Parallelizing the dual revised simplex method*, Mathematical Programming Computation, 10, 119–142.
   - Documentation: https://highs.dev/

6. **European Exchange Rate Mechanism II (ERM II) — DKK/EUR Central Rate**
   - European Central Bank / Danmarks Nationalbank official ERM II central parity: `7.46038 DKK = 1 EUR` (with ±2.25% fluctuation band, effectively maintained near ±0.5% in practice).
   - Used to audit native `EUR` price columns against `DKK` price columns in Energinet Energi Data Service (`DKK / EUR` bounded within `[7.2, 7.7]`).

7. **Pinned Runtime & Web Cockpit Stack**
   - Python `3.11.17` (`requires-python = ">=3.11,<3.12"`).
   - Cloud web runtime (`requirements.txt`, 5 packages): `numpy==2.4.6`, `pandas==2.3.3`, `plotly==7.2.0`, `pyarrow==26.0.1`, `streamlit==1.68.0`.
   - Offline pipeline & verification stack (`requirements-pipeline.txt`, 8 packages): `highspy==1.16.1`, `linopy==0.10.1`, `pandapower==3.5.6`, `pypsa==1.2.4`, `pytest==9.2.0`, `pyyaml==6.0.5`, `requests==2.34.2`, `scipy==1.17.1`.
