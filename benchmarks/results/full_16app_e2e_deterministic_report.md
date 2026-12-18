# QA-Engine V5 — 16-Application End-to-End Evaluation Report (Phases 1 → 2 → 3)

- **Generated:** `2026-12-18T15:46:56.184894+00:00`
- **Configuration:** mode=`deterministic`, strategy=`adaptive`, Phase 1 budget=`40 actions / 65.0s`, Phase 3 budget=`5 iterations / 80.0s`
- **Completed:** `16/16` applications | **Total Wall Time:** `1134.31s`

## Aggregate Totals

- **Phase 1 (Application Modeling):** `129` templates, `171` substates, `176` functionalities, `4344` controls, `89` workflows, `60` entities, `20` APIs.
- **Phase 2 (Test Intelligence):** `866` feasible intents (`628` assertive, `254` Dual-RAG fused).
- **Phase 3 (Execution & Validation):** `80` executions → `46` passed, `4` confirmed defects (2/2), `15` potential defects (1/2), `7` inconclusive, `8` execution failed.

## Phase 1 — Application Modeling Results

| # | Application | Arch | Auth | Routes | Templates | States | Funcs | Controls | WFs | Entities | APIs | Ctrl Cov | Time |
|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | UI Testing Playground | `ssr_mpa` | `anonymous` | 17/32 | 17 | 17 | 17 | 216 | 14 | 2 | 0 | 29.3% | 26.59s |
| 2 | OWASP Juice Shop | `spa_hash` | `anonymous` | 9/13 | 9 | 21 | 26 | 548 | 9 | 13 | 10 | 24.2% | 54.86s |
| 3 | SauceDemo (Swag Labs) | `ssr_mpa` | `authenticated_verified` | 6/6 | 9 | 9 | 13 | 114 | 4 | 4 | 0 | 56.2% | 13.98s |
| 4 | Cypress Real World App | `ssr_mpa` | `authenticated_attempted` | 2/2 | 3 | 4 | 3 | 21 | 2 | 1 | 0 | 90.9% | 7.57s |
| 5 | AutomationExercise | `ssr_mpa` | `authenticated_verified` | 10/20 | 11 | 13 | 17 | 512 | 3 | 4 | 0 | 15.6% | 33.14s |
| 6 | The Internet (Herokuapp) | `ssr_mpa` | `anonymous` | 9/78 | 9 | 9 | 12 | 138 | 8 | 3 | 0 | 16.7% | 67.12s |
| 7 | Playwright TodoMVC | `spa_hash` | `anonymous` | 3/3 | 3 | 3 | 3 | 27 | 2 | 0 | 0 | 85.7% | 6.5s |
| 8 | Practice Test Automation | `ssr_mpa` | `authenticated_attempted` | 9/43 | 10 | 14 | 13 | 299 | 6 | 4 | 0 | 23.9% | 30.95s |
| 9 | Books to Scrape | `ssr_mpa` | `anonymous` | 5/6 | 6 | 6 | 11 | 311 | 3 | 1 | 0 | 11.9% | 65.47s |
| 10 | ParaBank | `ssr_mpa` | `authenticated_attempted` | 9/29 | 9 | 9 | 10 | 250 | 6 | 4 | 0 | 24.7% | 26.61s |
| 11 | DemoBlaze | `ssr_mpa` | `anonymous` | 3/3 | 3 | 7 | 4 | 181 | 4 | 1 | 0 | 34.4% | 18.61s |
| 12 | OrangeHRM Demo | `ssr_mpa` | `authenticated_attempted` | 2/2 | 2 | 2 | 2 | 8 | 1 | 1 | 0 | 100.0% | 17.66s |
| 13 | ExpandTesting Practice | `ssr_mpa` | `authenticated_attempted` | 13/132 | 13 | 21 | 17 | 873 | 8 | 4 | 0 | 8.3% | 73.95s |
| 14 | Restful Booker Platform | `hybrid_api_app` | `anonymous` | 5/5 | 6 | 13 | 6 | 270 | 7 | 10 | 10 | 50.0% | 33.02s |
| 15 | DemoQA | `ssr_mpa` | `anonymous` | 11/17 | 11 | 11 | 12 | 146 | 6 | 3 | 0 | 28.2% | 27.6s |
| 16 | UltimateQA Complicated Page | `ssr_mpa` | `anonymous` | 8/20 | 8 | 12 | 10 | 430 | 6 | 5 | 0 | 35.1% | 33.6s |

## Phase 2 — Context-Aware Test Planning Results

| # | Application | Feasible | Assertive | Exploratory | Dual-RAG Fused | Rejected | Applicable Cells | Top-1 Score | Time |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | UI Testing Playground | 72 | 55 | 17 | 24 | 0 | 235 | 0.832 | 0.05s |
| 2 | OWASP Juice Shop | 139 | 89 | 50 | 36 | 0 | 504 | 0.904 | 0.05s |
| 3 | SauceDemo (Swag Labs) | 46 | 32 | 14 | 9 | 0 | 222 | 0.912 | 0.05s |
| 4 | Cypress Real World App | 18 | 15 | 3 | 7 | 0 | 50 | 0.893 | 0.05s |
| 5 | AutomationExercise | 89 | 68 | 21 | 22 | 0 | 308 | 0.911 | 0.05s |
| 6 | The Internet (Herokuapp) | 67 | 47 | 20 | 22 | 0 | 217 | 0.803 | 0.05s |
| 7 | Playwright TodoMVC | 17 | 13 | 4 | 6 | 0 | 45 | 0.744 | 0.05s |
| 8 | Practice Test Automation | 60 | 46 | 14 | 18 | 0 | 214 | 0.877 | 0.05s |
| 9 | Books to Scrape | 28 | 17 | 11 | 5 | 0 | 186 | 0.881 | 0.05s |
| 10 | ParaBank | 62 | 42 | 20 | 21 | 0 | 193 | 0.876 | 0.05s |
| 11 | DemoBlaze | 21 | 14 | 7 | 6 | 1 | 67 | 0.829 | 0.02s |
| 12 | OrangeHRM Demo | 9 | 7 | 2 | 3 | 0 | 29 | 0.801 | 0.01s |
| 13 | ExpandTesting Practice | 82 | 59 | 23 | 27 | 0 | 284 | -0.159 | 0.07s |
| 14 | Restful Booker Platform | 33 | 28 | 5 | 9 | 0 | 95 | 0.871 | 0.02s |
| 15 | DemoQA | 51 | 36 | 15 | 14 | 0 | 176 | 0.825 | 0.03s |
| 16 | UltimateQA Complicated Page | 72 | 60 | 12 | 25 | 0 | 171 | -0.067 | 0.06s |

## Phase 3 — Autonomous Execution & Defect Validation Results

| # | Application | Iters | Passed | Confirmed (2/2) | Potential (1/2) | Inconclusive | Exec Failed | Blocked | Replays | Time |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | UI Testing Playground | 5 | 5 | 0 | 0 | 0 | 0 | 0 | 0 | 16.17s |
| 2 | OWASP Juice Shop | 5 | 5 | 0 | 0 | 0 | 0 | 0 | 0 | 17.83s |
| 3 | SauceDemo (Swag Labs) | 5 | 3 | 0 | 0 | 2 | 0 | 0 | 0 | 58.71s |
| 4 | Cypress Real World App | 5 | 5 | 0 | 0 | 0 | 0 | 0 | 0 | 15.29s |
| 5 | AutomationExercise | 5 | 0 | 0 | 5 | 0 | 0 | 0 | 4 | 50.98s |
| 6 | The Internet (Herokuapp) | 5 | 2 | 0 | 0 | 2 | 1 | 0 | 0 | 38.02s |
| 7 | Playwright TodoMVC | 5 | 4 | 0 | 0 | 0 | 1 | 0 | 0 | 10.09s |
| 8 | Practice Test Automation | 5 | 1 | 0 | 4 | 0 | 0 | 0 | 4 | 59.22s |
| 9 | Books to Scrape | 5 | 0 | 0 | 5 | 0 | 0 | 0 | 4 | 63.42s |
| 10 | ParaBank | 5 | 5 | 0 | 0 | 0 | 0 | 0 | 0 | 27.18s |
| 11 | DemoBlaze | 5 | 2 | 0 | 0 | 0 | 3 | 0 | 0 | 19.16s |
| 12 | OrangeHRM Demo | 5 | 2 | 0 | 0 | 2 | 1 | 0 | 0 | 57.64s |
| 13 | ExpandTesting Practice | 5 | 5 | 0 | 0 | 0 | 0 | 0 | 0 | 30.39s |
| 14 | Restful Booker Platform | 5 | 4 | 0 | 1 | 0 | 0 | 0 | 1 | 23.64s |
| 15 | DemoQA | 5 | 2 | 0 | 0 | 1 | 2 | 0 | 0 | 69.7s |
| 16 | UltimateQA Complicated Page | 5 | 1 | 4 | 0 | 0 | 0 | 0 | 4 | 39.26s |

## Validated & Potential Defects Observed

- **AutomationExercise** (`potential_defect`, reproduced=`True`): **Verify item title & price consistency from AutomationExercise to Blue Top** on `/` (`data_integrity`) — Application runtime error observed: Mixed Content: The page at 'https://automationexercise.com/' was loaded over HTTPS, but requested an insecure stylesheet 'http://fonts.googleapis.com/css?family=Roboto:400,300,400i [Reproduced 2/2 non-exception console -> potential_defect]
- **AutomationExercise** (`potential_defect`, reproduced=`True`): **Reject empty submission on Login to your account (Form 3)** on `/login` (`authentication`) — Application runtime error observed: Mixed Content: The page at 'https://automationexercise.com/login' was loaded over HTTPS, but requested an insecure stylesheet 'http://fonts.googleapis.com/css?family=Roboto:400,300 [Reproduced 2/2 non-exception console -> potential_defect]
- **AutomationExercise** (`potential_defect`, reproduced=`True`): **[Dual-RAG Fused] Authentication Flow & Invalid-Creden + Login or Password Reset Cras on Login to your account** on `/login` (`authentication`) — Application runtime error observed: Mixed Content: The page at 'https://automationexercise.com/login' was loaded over HTTPS, but requested an insecure stylesheet 'http://fonts.googleapis.com/css?family=Roboto:400,300 [Reproduced 2/2 non-exception console -> potential_defect]
- **AutomationExercise** (`potential_defect`, reproduced=`True`): **[Dual-RAG Fused] Output Encoding & Reflected/DOM XSS  + Unwrapped SPA Inputs Fail Su on Login to your account** on `/login` (`input_validation`) — Application runtime error observed: Mixed Content: The page at 'https://automationexercise.com/login' was loaded over HTTPS, but requested an insecure stylesheet 'http://fonts.googleapis.com/css?family=Roboto:400,300 [Reproduced 2/2 non-exception console -> potential_defect]
- **AutomationExercise** (`potential_defect`, reproduced=`False`): **Reject empty submission on Login to your account (Form 1)** on `/login` (`authentication`) — Application runtime error observed: Mixed Content: The page at 'https://automationexercise.com/login' was loaded over HTTPS, but requested an insecure stylesheet 'http://fonts.googleapis.com/css?family=Roboto:400,300
- **Practice Test Automation** (`potential_defect`, reproduced=`True`): **Reject malformed email format in 'Email *' on Contact** on `/contact` (`input_validation`) — Application runtime error observed: requestStorageAccess: Permission denied. [Reproduced 2/2 non-exception console -> potential_defect]
- **Practice Test Automation** (`potential_defect`, reproduced=`True`): **[Dual-RAG Fused] Output Encoding & Reflected/DOM XSS  + Unwrapped SPA Inputs Fail Su on Contact** on `/contact` (`input_validation`) — Application runtime error observed: requestStorageAccess: Permission denied. [Reproduced 2/2 non-exception console -> potential_defect]
- **Practice Test Automation** (`potential_defect`, reproduced=`True`): **Reject empty submission on Contact (wpforms-form-161)** on `/contact` (`input_validation`) — Application runtime error observed: requestStorageAccess: Permission denied. [Reproduced 2/2 non-exception console -> potential_defect]
- **Practice Test Automation** (`potential_defect`, reproduced=`True`): **[Dual-RAG Fused] Output Encoding & Reflected/DOM XSS  + Unescaped User Input Rendere on Contact** on `/contact` (`security`) — Application runtime error observed: requestStorageAccess: Permission denied. [Reproduced 2/2 non-exception console -> potential_defect]
- **Books to Scrape** (`potential_defect`, reproduced=`True`): **[methodology] Multi-Step End-to-End Business Workflow Verification on Cart Operations (A Light in the ...)** on `/` (`functional`) — Application runtime error observed: Mixed Content: The page at 'https://books.toscrape.com/' was loaded over HTTPS, but requested an insecure script 'http://ajax.googleapis.com/ajax/libs/jquery/1.9.1/jquery.min.js'.  [Reproduced 2/2 non-exception console -> potential_defect]
- **Books to Scrape** (`potential_defect`, reproduced=`True`): **Verify end-to-end workflow 'Shopping Cart & Checkout Flow (7 steps)' (/ -> /catalogue/page-{id}.html -> /index.html)** on `/` (`workflow`) — Application runtime error observed: Mixed Content: The page at 'https://books.toscrape.com/' was loaded over HTTPS, but requested an insecure script 'http://ajax.googleapis.com/ajax/libs/jquery/1.9.1/jquery.min.js'.  [Reproduced 2/2 non-exception console -> potential_defect]
- **Books to Scrape** (`potential_defect`, reproduced=`True`): **Verify end-to-end workflow 'Shopping Cart & Checkout Flow (7 steps)' (/catalogue/{slug}_{id}/index.html -> /index.html -> /catalogue/category/books/{slug}_{id}/index.html)** on `/catalogue/{slug}_{id}/index.html` (`workflow`) — Application runtime error observed: Mixed Content: The page at 'https://books.toscrape.com/catalogue/you-cant-bury-them-all-poems_961/index.html' was loaded over HTTPS, but requested an insecure script 'http://ajax.g [Reproduced 2/2 non-exception console -> potential_defect]
- **Books to Scrape** (`potential_defect`, reproduced=`True`): **[Dual-RAG Fused] Accessibility, Skip Links, Focus Man + DOM Query Returns Null After on You can't bury them all: Poems** on `/catalogue/{slug}_{id}/index.html` (`accessibility`) — Application runtime error observed: Mixed Content: The page at 'https://books.toscrape.com/catalogue/you-cant-bury-them-all-poems_961/index.html' was loaded over HTTPS, but requested an insecure script 'http://ajax.g [Reproduced 2/2 non-exception console -> potential_defect]
- **Books to Scrape** (`potential_defect`, reproduced=`False`): **[methodology] Multi-Step End-to-End Business Workflow Verification on You can't bury them all: Poems** on `/catalogue/{slug}_{id}/index.html` (`functional`) — Application runtime error observed: Mixed Content: The page at 'https://books.toscrape.com/catalogue/you-cant-bury-them-all-poems_961/index.html' was loaded over HTTPS, but requested an insecure script 'http://ajax.g
- **Restful Booker Platform** (`potential_defect`, reproduced=`True`): **Reject malformed email format in 'Email' on Welcome to Shady Meadows B&B** on `/` (`input_validation`) — Application runtime error observed: Failed to load resource: the server responded with a status of 400 () [Reproduced 2/2 non-exception console -> potential_defect]
- **UltimateQA Complicated Page** (`validated_defect`, reproduced=`True`): **Reject empty submission on Complicated Page (Form 2)** on `/complicated-page` (`authentication`) — Application runtime error observed: pageerror: jQuery is not a function [Confirmed 2/2 in fresh context]
- **UltimateQA Complicated Page** (`validated_defect`, reproduced=`True`): **[Dual-RAG Fused] Authentication Flow & Invalid-Creden + Login or Password Reset Cras on Complicated Page** on `/complicated-page` (`security`) — Application runtime error observed: pageerror: jQuery is not a function [Confirmed 2/2 in fresh context]
- **UltimateQA Complicated Page** (`validated_defect`, reproduced=`True`): **[methodology] Output Encoding & Reflected/DOM XSS Resilience (Beni on Complicated Page** on `/complicated-page` (`input_validation`) — Application runtime error observed: pageerror: jQuery is not a function [Confirmed 2/2 in fresh context]
- **UltimateQA Complicated Page** (`validated_defect`, reproduced=`True`): **Reject invalid credentials on Complicated Page** on `/complicated-page` (`authentication`) — Application runtime error observed: pageerror: jQuery is not a function [Confirmed 2/2 in fresh context]
