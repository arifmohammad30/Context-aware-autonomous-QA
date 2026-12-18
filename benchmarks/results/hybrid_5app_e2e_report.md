# QA-Engine V5 — 16-Application End-to-End Evaluation Report (Phases 1 → 2 → 3)

- **Generated:** `2026-12-18T15:53:59.395241+00:00`
- **Configuration:** mode=`hybrid`, strategy=`adaptive`, Phase 1 budget=`35 actions / 60.0s`, Phase 3 budget=`5 iterations / 80.0s`
- **Completed:** `5/5` applications | **Total Wall Time:** `329.49s`

## Aggregate Totals

- **Phase 1 (Application Modeling):** `39` templates, `54` substates, `55` functionalities, `906` controls, `31` workflows, `25` entities, `20` APIs.
- **Phase 2 (Test Intelligence):** `275` feasible intents (`203` assertive, `70` Dual-RAG fused).
- **Phase 3 (Execution & Validation):** `25` executions → `19` passed, `0` confirmed defects (2/2), `1` potential defects (1/2), `3` inconclusive, `2` execution failed.

## Phase 1 — Application Modeling Results

| # | Application | Arch | Auth | Routes | Templates | States | Funcs | Controls | WFs | Entities | APIs | Ctrl Cov | Time |
|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | UI Testing Playground | `ssr_mpa` | `anonymous` | 15/32 | 15 | 15 | 15 | 190 | 12 | 1 | 0 | 29.3% | 40.82s |
| 2 | OWASP Juice Shop | `spa_hash` | `anonymous` | 6/12 | 6 | 16 | 18 | 349 | 6 | 11 | 9 | 29.8% | 41.43s |
| 3 | SauceDemo (Swag Labs) | `ssr_mpa` | `authenticated_verified` | 6/6 | 9 | 9 | 13 | 114 | 4 | 4 | 0 | 56.2% | 21.01s |
| 4 | Playwright TodoMVC | `spa_hash` | `anonymous` | 3/3 | 3 | 3 | 3 | 27 | 2 | 0 | 0 | 85.7% | 10.73s |
| 5 | Restful Booker Platform | `hybrid_api_app` | `anonymous` | 5/5 | 6 | 11 | 6 | 226 | 7 | 9 | 11 | 43.2% | 40.62s |

## Phase 2 — Context-Aware Test Planning Results

| # | Application | Feasible | Assertive | Exploratory | Dual-RAG Fused | Rejected | Applicable Cells | Top-1 Score | Time |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | UI Testing Playground | 64 | 51 | 13 | 20 | 0 | 202 | -0.24 | 8.78s |
| 2 | OWASP Juice Shop | 108 | 72 | 36 | 27 | 0 | 358 | -0.133 | 13.6s |
| 3 | SauceDemo (Swag Labs) | 49 | 35 | 14 | 9 | 1 | 222 | -0.197 | 8.62s |
| 4 | Playwright TodoMVC | 21 | 17 | 4 | 6 | 0 | 45 | 0.714 | 8.88s |
| 5 | Restful Booker Platform | 33 | 28 | 5 | 8 | 0 | 92 | -0.133 | 7.44s |

## Phase 3 — Autonomous Execution & Defect Validation Results

| # | Application | Iters | Passed | Confirmed (2/2) | Potential (1/2) | Inconclusive | Exec Failed | Blocked | Replays | Time |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | UI Testing Playground | 5 | 4 | 0 | 0 | 1 | 0 | 0 | 0 | 16.8s |
| 2 | OWASP Juice Shop | 5 | 5 | 0 | 0 | 0 | 0 | 0 | 0 | 17.82s |
| 3 | SauceDemo (Swag Labs) | 5 | 3 | 0 | 0 | 2 | 0 | 0 | 0 | 57.89s |
| 4 | Playwright TodoMVC | 5 | 3 | 0 | 0 | 0 | 2 | 0 | 0 | 10.93s |
| 5 | Restful Booker Platform | 5 | 4 | 0 | 1 | 0 | 0 | 0 | 1 | 23.99s |

## Validated & Potential Defects Observed

- **Restful Booker Platform** (`potential_defect`, reproduced=`True`): **Admin Authentication Credential Rejection Invariants** on `/admin` (`functional`) — Application runtime error observed: Failed to load resource: the server responded with a status of 401 () [Reproduced 2/2 non-exception console -> potential_defect]
