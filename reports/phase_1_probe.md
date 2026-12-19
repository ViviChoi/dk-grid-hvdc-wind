# Phase 1 Probe — Live Energinet Energi Data Service Verification

- **Probed at (UTC):** `2026-12-18T18:31:14Z` (plus Great Belt sign-convention follow-up completing `18:36:10Z`)
- **Base URL:** `https://api.energidataservice.dk` (enforced HTTPS allowlist, `allow_redirects=False`, ASCII-only `Retry-After <= 360s`, pacing `>= 1.1s`)
- **Total datasets discovered in `/meta/dataset`:** `100` (`51` matched exchange/flow/balance/price keywords)
- **Locked machine-readable schema:** `config/eds_schema_verified.yaml`

## 1. Active 2025 Dataset Discovery & Currency Audit (vs ERM II `7.46038 DKK/EUR`)

| Role | Dataset | Status / Cutover | Resolution | Probe Window | Records | `DKK / EUR` (min / med / max) | Audit |
|---|---|---|---|---|---:|---|---|
| DA Pre-Cutover | `Elspotprices` | Discontinued after `2025-09-30` | `PT1H` | `2025-06-01..06-03` | 200 | `7.4588 / 7.4606 / 7.4606` (n=198) | PASS |
| DA Post-Cutover | `DayAheadPrices` | Active from `2025-10-01` | `PT15M` | `2025-10-05..10-07` | 200 | `7.4667 / 7.4667 / 7.4667` (n=200) | PASS |
| Wind / Load / Great Belt | `ProductionConsumptionSettlement` | Active full 2025 | `PT1H` | `2025-06-01..06-03` | 96 | n/a (physical MWh) | PASS |
| Imbalance Pre-Cutover | `RegulatingBalancePowerdata` | Discontinued after `2025-03-04` | `PT1H` | `2025-02-01..02-03` | 96 | `7.46174 / 7.4618 / 7.46184` (n=96) | PASS |
| Imbalance Post-Cutover | `ImbalancePrice` | Active from `2025-03-04 12:15` | `PT15M` | `2025-06-01..06-03` | 200 | `7.45729 / 7.46059 / 7.46429` (n=185) | PASS |
| Great Belt Cross-Check | `GenerationProdTypeExchange` | Active full 2025 | `PT1H` | `2025-06-01..06-03` | 96 | n/a (physical MW/MWh) | PASS |
| Deprecated Check | `Transmissionlines` | Discontinued | n/a | `2025-06-01..06-03` | **0** | n/a | RETIRED |

## 2. Verified Great Belt DK1↔DK2 Exchange Dataset & Sign Convention
- **Primary dataset:** `ProductionConsumptionSettlement` → column **`ExchangeGreatBelt_MWh`** (eliminates the need for a separate discontinued `Transmissionlines` feed; co-located with onshore/offshore wind, solar, and `GrossConsumptionMWh`).
- **Secondary cross-check:** `GenerationProdTypeExchange` → column `ExchangeGreatBelt`.
- **Sign convention check** (`2025-01-10..2025-01-12`, `48` paired DK1/DK2 hours):
  - `DK1 ExchangeGreatBelt_MWh` range: `[-514.9, +588.1] MWh`
  - `DK2 ExchangeGreatBelt_MWh` range: `[-598.1, +506.7] MWh`
  - **`+` means IMPORT into the row's `PriceArea`; `-` means EXPORT out of the row's `PriceArea`.**
  - Model convention lock: `gb_flow_mw = -DK1.ExchangeGreatBelt_MWh`, where `+ = DK1 → DK2` sending flow.
  - Sample physical loss pairs (confirming `efficiency = 0.975` / `2.5%` loss benchmark is realistic):
    - `2025-01-09T23:00Z`: DK1 `-208.1` MWh, DK2 `+204.6` MWh (`1.68%` loss, `DK1 → DK2`)
    - `2025-01-10T00:00Z`: DK1 `+344.8` MWh, DK2 `-349.0` MWh (`1.20%` loss, `DK2 → DK1`)
    - `2025-01-10T01:00Z`: DK1 `+349.5` MWh, DK2 `-354.4` MWh (`1.38%` loss, `DK2 → DK1`)
    - `2025-01-10T02:00Z`: DK1 `+359.2` MWh, DK2 `-364.4` MWh (`1.43%` loss, `DK2 → DK1`)
    - `2025-01-10T03:00Z`: DK1 `+79.6` MWh, DK2 `-81.4` MWh (`2.21%` loss, `DK2 → DK1`)
    - `2025-01-10T04:00Z`: DK1 `+48.5` MWh, DK2 `-50.3` MWh (`3.58%` loss, `DK2 → DK1`)
- Note: On `2025-06-02T21:00Z`, `ExchangeGreatBelt_MWh` was `0.0` (zero flow hour), demonstrating why probing a windy winter window was essential to verify sign convention and loss ratios.

## 3. Rate-Limit Observation for Task 2
- Issuing a second request to `ProductionConsumptionSettlement` shortly after the initial probe triggered Energinet's ~4-minute rolling per-dataset cooldown (HTTP 429). `PoliteEdsSession` parsed `Retry-After` safely (`<= 360s`), waited, retried once, and completed cleanly (`4m31s` wall time).
- **Task 2 mandate:** Execute strictly **1 bulk fetch per unique dataset** (`Elspotprices`, `DayAheadPrices`, `ProductionConsumptionSettlement`, `RegulatingBalancePowerdata`, `ImbalancePrice`), cache atomically in gitignored `data/raw/`, and ensure warm re-runs make `0` HTTP calls.
