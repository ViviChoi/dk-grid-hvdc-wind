# Phase 1 — 2025 Energinet Ingestion, EUR/DST Cleaning & Extreme 168h Storm Week

- **Source API:** `https://api.energidataservice.dk` (strict HTTPS allowlist, `allow_redirects=False`, ASCII-only `Retry-After <= 360s`, pacing `>= 1.1s`)
- **Fetch window:** `2024-12-31` to `2026-01-02`, filtered server-side to `PriceArea in {"DK1", "DK2"}`, strictly **1 bulk call per dataset** (`limit=0`)
- **Ingestion telemetry:**
  - Cold run: `5` HTTP calls, `0` cache hits, `20.94 s` wall time (cached atomically in gitignored `data/raw/`)
  - Warm re-run: **`0` HTTP calls**, **`5` cache hits**, `0.87 s` wall time
- **Processed outputs (compact `zstd` Parquet, zero NaNs, tz-naive `Europe/Copenhagen`):**
  - `data/processed/dk_year_2025_hourly.parquet`: `8,760` rows × `28` cols, **`822,242` bytes** (`0.78 MiB`, `< 1 MB`)
  - `data/processed/dk_storm_week_2025.parquet`: `168` rows × `31` cols, **`40,194` bytes** (`0.04 MiB`)
  - Combined `data/processed/`: **`862,436` bytes** (`0.82 MiB`, `< 2 MB`)

## 1. Locked Dataset Inventory & Full-Year EUR/DKK Currency Audit

All four price tables passed native EUR verification against ERM II parity (`7.46038 DKK/EUR`, allowed band `[7.2, 7.7]`) with **zero DKK fallback rows** and **zero post-fallback nulls**:

| Role | Dataset | Resolution | Raw Rows (`DK1+DK2`) | `DKK / EUR` (`min / med / max`, `n` with `|EUR| >= 1`) | Mode | DKK Fallback Rows |
|---|---|---|---:|---|---|---:|
| DA Pre-Cutover | `Elspotprices` | `PT1H` | `13,150` | `7.45455 / 7.46130 / 7.46900` (`n=12,584`) | `native_eur` | `0` |
| DA Post-Cutover | `DayAheadPrices` | `PT15M` | `17,864` | `7.46560 / 7.46880 / 7.47180` (`n=17,641`) | `native_eur` | `0` |
| Wind / Solar / Load / Great Belt | `ProductionConsumptionSettlement` | `PT1H` | `17,616` | n/a (physical MWh; `0` raw nulls across all 10 required cols) | physical | n/a |
| Imbalance Pre-Cutover | `RegulatingBalancePowerdata` | `PT1H` | `3,050` | `7.45455 / 7.46000 / 7.46333` (`n=3,022`) | `native_eur` | `0` |
| Imbalance Post-Cutover | `ImbalancePrice` | `PT15M` | `58,270` | `7.45455 / 7.46408 / 7.47368` (`n=56,197`) | `native_eur` | `0` |

## 2. DST Normalization & Cutover Stitching Verification

| Check | Exact Result | Source Breakdown |
|---|---|---|
| Hourly spine | `8,760` contiguous rows (`2025-01-01 00:00` .. `2025-12-31 23:00`, tz-naive DK) | `8,758` `ok`, `1` `dst_interp`, `1` `dst_avg` |
| Spring-forward DST | `2025-03-30 02:00` linearly interpolated across `DK1` and `DK2` | `dst_flag == "dst_interp"` (only missing hour in all 5 tables) |
| Fall-back DST | `2025-10-26 02:00` averaged across both UTC hours (`8` quarters in `DayAheadPrices` & `ImbalancePrice`, `2` rows in `ProductionConsumptionSettlement`) | `dst_flag == "dst_avg"` |
| Day-Ahead cutover | `2025-10-01 00:00` DK: `Elspotprices` (`PT1H`) → `DayAheadPrices` (`PT15M` hourly mean) | `6,552` `Elspotprices` + `2,208` `DayAheadPrices` = `8,760` |
| Imbalance cutover | `2025-03-04 12:00` DK: exact **25%/75%** observation-weighted stitch (`1` `RegulatingBalancePowerdata` + `3` `ImbalancePrice` rows) | `1,500` `RegulatingBalancePowerdata` + `1` `stitched_25_75` + `1` `interpolated` + `7,258` `ImbalancePrice` = `8,760` |

Note: `imbalance_audit.dst_avg_hours` is strictly `["2025-10-26 02:00"]` (the `2025-03-04 12:00` overlap hour is tracked separately in `overlap_details`).

## 3. Full-Year 2025 DK1 / DK2 Wind, Load & Price Summary

| Metric (8,760 hourly rows) | DK1 (Jutland / Funen — Continental Europe) | DK2 (Zealand / Bornholm — Nordic) |
|---|---:|---:|
| Wind output (mean / max, MW) | `1,634.28` / `4,946.22` | `545.06` / `1,566.64` |
| Gross load (mean / max, MW) | `2,904.11` / `4,761.84` | `1,720.61` / `2,564.29` |
| Wind penetration (mean / max, % of load) | `55.80%` / **`181.80%`** (`2025-06-24 04:00`) | `31.77%` / **`115.99%`** (`2025-09-17 04:00`) |
| Hours with `wind > load` (`> 100%`) | **`1,367 h`** (`15.61%` of year) | **`24 h`** (`0.27%` of year) |
| DA price (mean / min / max, EUR/MWh) | `81.10` / **`-38.14`** / `583.40` | `82.49` / **`-25.35`** / `583.40` |
| Negative DA price hours (`< 0`) | **`441 h`** | **`265 h`** (`444 h` in either area) |
| Imbalance price (mean / min / max, EUR/MWh) | `84.66` / **`-825.85`** / `4,827.60` | `82.68` / **`-1,105.37`** / `3,657.36` |
| Negative imbalance hours (`< 0`) | **`1,217 h`** | **`1,760 h`** (`2,239 h` in either area) |

## 4. Great Belt HVDC Physical Sign, Loss & Transit-Corridor Audit

- **Energy balance proof (`ProductionConsumptionSettlement`, `n = 17,616` rows):**
  - Assuming `+ = import` (`gen + exchanges - load`): median absolute residual = **`1.415 MWh`**
  - Assuming `+ = export` (`gen - exchanges - load`): median absolute residual = **`1,369.901 MWh`**
  - Confirmed: **`gb_flow_mw = -DK1.ExchangeGreatBelt_MWh`** (`+ = DK1 → DK2` sending flow).
- **Flow & utilization (`8,760` hours):**
  - Range: **`-588.10 MW` to `+607.90 MW`** (bounds `[-650, +650] MW`: PASS; `10` sending hours slightly exceed `600 MW` up to `607.90 MW` so net receiving end reaches ~`597.1 MW` after losses)
  - Mean signed flow: `+24.07 MW`; mean `|flow|`: **`234.92 MW`** (`39.15%` of `600 MW`); `p95 |flow|`: **`531.81 MW`**
  - Hours with `|flow| >= 450 MW`: **`977 h`** (`4,669 h` `DK1 → DK2`, `3,848 h` `DK2 → DK1`)
- **Cross-area anti-sign & implied loss:**
  - Anti-sign match rate (`|DK1|, |DK2| > 20 MW`, `n = 8,207`): **`100.00%`** (`1.00000`)
  - Physical loss sign (`DK1 + DK2 <= 0` when active `>= 50 MW`): **`100.00%`**
  - Empirical loss %: mean **`1.597%`**, median **`1.473%`**, `p95` **`2.368%`** (validating the model's `efficiency = 0.975` / `2.5%` conservative benchmark)
- **Empirical sign of correlations (see ADR-006):**
  - `corr(gb_flow_mw, DK2_DA - DK1_DA)` = **`+0.2580`** (`+0.3744` when `|spread| > 1 EUR/MWh`): when `DK2_DA > DK1_DA + 10 EUR/MWh` (`n=928`), mean flow is **`+104.43 MW`** (`DK1 → DK2`); when `DK1_DA > DK2_DA + 10 EUR/MWh` (`n=580`), mean flow is **`-295.75 MW`** (`DK2 → DK1`).
  - `corr(gb_flow_mw, dk1_wind_mw - dk1_load_mw)` = **`-0.2884`** (negative, NOT positive!). Inspection of `2025-06-24 00:00..08:00` shows why: during extreme wind storms, DK1 acts as a **westward transit corridor** importing `~500–578 MW` from DK2 (and `~578–717 MW` from SE) while exporting `~1,454 MW` to GB (`Viking Link`), `~953–1,667 MW` to NO, and `~23–703 MW` to NL (`COBRAcable`).

## 5. Automated 168h Extreme Storm Week & Peak Wind Stress Hour

Sliding across all `359` calendar-aligned 7-day (`00:00..23:00`, `168 h`) windows (`14` skipped due to DST transitions, **`345` eligible non-DST windows**), each window was ranked by the min-max normalized multi-factor score:

`score = 0.35 * norm(dk1_surplus_hrs + 0.5 * dk2_surplus_hrs) + 0.25 * norm(0.5 * neg_da_hrs + 0.5 * neg_imb_hrs) + 0.15 * norm(mean(p95 - p05 imbalance)) + 0.25 * norm(0.5 * mean(|gb|)/600 + 0.5 * frac(|gb| >= 450))`

### Top 5 Candidate 168h Windows

| Rank | Dates (`00:00..23:00`) | Score | DK1 `wind>load` (h) | DK1 Peak Pen (%) | Neg DA (h) | Neg Imb (h) | Imb `p95-p05` (€/MWh) | GB Util (%) | GB `>=450 MW` (h) |
|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **1** | **`2025-06-23` .. `2025-06-29`** | **`0.7022`** | **`59`** | **`181.80%`** | **`29`** | **`88`** | **`378.55`** | **`53.47%`** | **`50`** |
| 2 | `2025-06-24` .. `2025-06-30` | `0.6501` | `57` | `181.80%` | `20` | `70` | `404.40` | `51.70%` | `53` |
| 3 | `2025-06-22` .. `2025-06-28` | `0.6469` | `46` | `181.80%` | `32` | `87` | `435.94` | `48.28%` | `40` |
| 4 | `2025-11-27` .. `2025-12-03` | `0.6237` | `95` | `155.04%` | `0` | `35` | `248.99` | `52.93%` | `45` |
| 5 | `2025-11-26` .. `2025-12-02` | `0.6067` | `95` | `155.04%` | `0` | `36` | `229.94` | `51.02%` | `40` |

Why **`2025-06-23` .. `2025-06-29`** wins decisively over the Nov/Dec winter week (`#4`): it combines DK1's **highest wind penetration of all of 2025 (`181.80%`)**, `29` negative DA hours (`0` in Nov/Dec), `88` negative imbalance hours (`-825.85 .. +1,581.19 EUR/MWh`), and bidirectional Great Belt stress (`-587.80 .. +592.20 MW`, mean `|flow| = 320.81 MW`).

- **Selected Storm Week breakdown:**
  - `DK1 DA < 0`: `29 h` (`min -24.01`, `max +247.02 EUR/MWh`); `DK2 DA < 0`: `15 h`
  - `DK1 imbalance < 0`: `74 h` (`-825.85 .. +1,236.67 EUR/MWh`); `DK2 imbalance < 0`: `52 h` (`-783.08 .. +1,581.19 EUR/MWh`)
  - `DK2 peak wind penetration`: **`102.23%`** (`3` hours `> 100%`)
  - `gb_flow_mw`: mean `-113.16 MW`, mean `|flow|` `320.81 MW`, min `-587.80 MW`, max `+592.20 MW`

### Single Peak Wind Stress Hour (`is_peak_stress_hour == True`)

Scored inside the `168 h` window via `0.45 * norm(dk1_wind - dk1_load) + 0.30 * norm(|gb_flow|) + 0.25 * norm(-dk1_DA)`:

- **`hour_idx = 29` — `2025-06-24 05:00` DK** (score **`0.9429`**):
  - `DK1`: wind `3,842.55 MW`, load `2,251.08 MW` (**`170.70%`** penetration), DA `4.47 EUR/MWh`, imbalance `-1.95 EUR/MWh`
  - `DK2`: wind `1,165.76 MW`, load `1,257.39 MW` (`92.71%` penetration), DA `4.14 EUR/MWh`, imbalance `-0.72 EUR/MWh`
  - Great Belt HVDC: **`-577.50 MW`** (`DK2 → DK1`, `96.25%` of `600 MW`)
- Runner-up (`hour_idx = 28`, `2025-06-24 04:00` DK, score `0.9149`): holds the year's single highest DK1 wind penetration (`181.80%`, `4,072.95 MW / 2,240.39 MW`), with `gb_flow_mw = -481.50 MW` and `DK1 DA = 6.69 EUR/MWh`.
