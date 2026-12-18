# QA-Engine: Knowledge-Driven Autonomous Testing of Web Applications

**QA-Engine** is a knowledge-driven autonomous web testing framework designed to model unfamiliar web applications from their entry URL, generate and prioritize contextually relevant test scenarios using Dual-RAG retrieval, execute and validate behavioral outcomes in Playwright, and persist connected cross-phase knowledge in JSON and Neo4j.

---

## Research Objective

Autonomous web testing requires answering three coupled questions under limited testing budgets:

1. **Application Modeling (Phase 1):** What routes, states, controls, forms, functionalities, entities, rules, workflows, and APIs exist in an unfamiliar web application?
2. **Context-Aware Test Selection (Phase 2):** Given the extracted application model, testing methodologies, historical defect patterns, and current testing history, *what should be tested next and why?*
3. **Execution, Defect Validation & Continuous Learning (Phase 3):** When a prioritized test intent runs against the live application, does runtime evidence confirm correct behavior, an execution/environment issue, an inconclusive observation, or a reproducible application defect — and how should that evidence update subsequent test selection?

---

## Three-Phase Architecture

```text
Target Web Application URL
          │
          ▼
┌─────────────────────────────────────────────────────────────────────────┐
│ PHASE 1: Autonomous Application Modeling (qa_engine_v5/)                │
│ • Origin-sandboxed Playwright exploration + XHR/Fetch API capture       │
│ • Two-tier state model (PageTemplate + BehavioralSubState)              │
│ • Generalized overlay/backdrop readiness & semantic functionality model │
│ • Structured 16-category ApplicationModelV5 (canonical JSON output)     │
└────────────────────────────────────┬────────────────────────────────────┘
                                     │
                                     ▼
┌─────────────────────────────────────────────────────────────────────────┐
│ PHASE 2: Knowledge-Driven Adaptive Test Planning (qa_engine_v5/phase2/) │
│ • 3-level Context Builder (Global + Local + Relational + Behavior)      │
│ • 22-Category 4-Dimension Applicability Engine                          │
│ • Dual-RAG Retrieval (34 Testing KB + 30 Historical Defect KB entries)  │
│ • 3-Source Generation (Deterministic + Dual-RAG Fused + Hybrid LLM)     │
│ • Pre-Execution Feasibility & 7-Level Oracle Validator                  │
│ • 10-Factor Adaptive Priority Engine + 4-Metric Coverage Matrix         │
└────────────────────────────────────┬────────────────────────────────────┘
                                     │  select_next_test()
                                     ▼
┌─────────────────────────────────────────────────────────────────────────┐
│ PHASE 3: Execution, Validation & Closed Loop (qa_engine_v5/phase3/)     │
│ • Deterministic Playwright Step Runner (11 actions, CSR SPA recovery)   │
│ • Multi-channel RuntimeObservationBundle (DOM, API, console, a11y, etc.)│
│ • Differential 7-Level Behavioral Oracle Evaluator (25 check kinds)     │
│ • Single-Owner 2/2 Fresh-Context Confirmation Gate                      │
│ • Closed-Loop Feedback -> record_feedback() + ingest_runtime_evidence() │
└────────────────────────────────────┬────────────────────────────────────┘
                                     │  Optional non-blocking sync
                                     ▼
┌─────────────────────────────────────────────────────────────────────────┐
│ PERSISTENCE & TRACEABILITY (JSON Canonical + Optional Neo4j 5.3.0)      │
│ • JSON artifacts guarantee offline reproducibility & baseline isolation │
│ • Neo4j connects all 16 P1 categories -> P2 intents -> P3 verdicts,     │
│   runtime discoveries, graph visualization & cross-run defect memory    │
└─────────────────────────────────────────────────────────────────────────┘
```

Both **Deterministic** (zero external LLM calls, fully reproducible) and **Hybrid** (selective bounded LLM synthesis, contextual scenario generation, and evidence-grounded prose oracle evaluation) modes share the same Playwright foundation and deterministic ranking engine.

---

## Repository Structure

```text
QA-Engine/
├── qa_engine_v5/               # Core Python package (Phase 1, Phase 2, Phase 3, Neo4j)
│   ├── main.py                 # Phase 1 CLI entrypoint
│   ├── explorer.py             # Workflow-oriented Playwright explorer
│   ├── perception.py           # Generalized DOM, overlay, heading & form perception
│   ├── browser.py              # Origin-sandboxed Playwright session & API schema capture
│   ├── state.py                # Two-tier PageTemplate & BehavioralSubState fingerprinting
│   ├── profiler.py             # 16-category application knowledge synthesis
│   ├── models.py               # Canonical ApplicationModelV5 schemas
│   ├── llm.py                  # Bounded multi-provider Hybrid LLM client
│   ├── neo4j_store.py          # Cross-phase Neo4j persistence & visualization graph builder
│   ├── api.py                  # FastAPI service wrapper
│   ├── phase2/                 # Context builder, 22-cat applicability, Dual-RAG KB, generator, planner, CLI
│   └── phase3/                 # Step runner, 7-level oracle evaluator, 2/2 confirmation, closed-loop orchestrator, CLI
├── tests/                      # 24 automated regression tests & controlled fault-injection fixtures
│   └── fixtures/               # 6 sanitized Phase 1 JSON fixtures for offline regression tests
├── benchmarks/
│   ├── scripts/                # Reproducible E2E and closed-loop benchmark runners
│   └── results/                # Curated benchmark & verification JSON summaries
├── docker-compose.neo4j.yml    # Reproducible local Neo4j 5 setup
├── .env.example                # Environment variable template (no secrets)
├── pyproject.toml              # Package metadata, KB data inclusion & CLI scripts
└── requirements.txt            # Python dependencies
```

---

## Installation

### Prerequisites
- Python **3.11+**
- Chromium via Playwright
- Docker *(optional, only required for Neo4j graph persistence)*

### Setup

```bash
python -m venv .venv
# Windows PowerShell:
.venv\Scripts\Activate.ps1
# Linux / macOS:
# source .venv/bin/activate

pip install -r requirements.txt
pip install -e . --no-deps
playwright install chromium
```

### Environment Configuration

Copy `.env.example` to `.env` if you plan to use **Hybrid** mode or **Neo4j** persistence:

```bash
cp .env.example .env
```

- **Deterministic mode** requires **no API keys** and **no database**.
- **Hybrid mode** uses `OPENROUTER_API_KEY` (with optional `GOOGLE_API_KEY` fallback).
- **Neo4j persistence** uses `NEO4J_URI`, `NEO4J_USER`, `NEO4J_PASSWORD`, and `NEO4J_DATABASE`.

### Optional Neo4j Setup

```bash
docker compose -f docker-compose.neo4j.yml up -d
```

Neo4j Browser is then available at `http://localhost:7474` and Bolt at `bolt://127.0.0.1:7687`.

---

## Execution Commands

### 1. Phase 1 — Autonomous Application Modeling
```bash
# Deterministic mode
python -m qa_engine_v5.main https://demo.playwright.dev/todomvc/#/ --mode deterministic

# Hybrid mode with authorized test credentials and optional Neo4j sync
python -m qa_engine_v5.main http://127.0.0.1:8103 --mode hybrid --user standard_user --pass secret_sauce --neo4j
```

### 2. Phase 2 — Context-Aware Test Planning (from saved Phase 1 JSON)
```bash
python -m qa_engine_v5.phase2.cli tests/fixtures/03_saucedemo.json --mode deterministic --strategy adaptive --top 10
```

Supported baseline strategies: `adaptive`, `risk_only`, `coverage_only`, `random`.

### 3. Phase 3 — Complete Closed-Loop Autonomous Testing
```bash
# Fresh URL -> Phase 1 -> Phase 2 -> Phase 3 closed loop (deterministic)
python -m qa_engine_v5.phase3.cli --url https://demo.playwright.dev/todomvc/#/ --mode deterministic --max-iterations 4

# Fresh URL -> Phase 1 -> Phase 2 -> Phase 3 with Hybrid mode + Neo4j persistence
python -m qa_engine_v5.phase3.cli --url http://127.0.0.1:8103 --user standard_user --pass secret_sauce --mode hybrid --max-iterations 5 --neo4j

# Run closed loop from an existing Phase 1 JSON with cross-run historical defect memory
python -m qa_engine_v5.phase3.cli --model-json tests/fixtures/07_todomvc_fixed.json --mode deterministic --max-iterations 3 --neo4j --use-historical-memory
```

### 4. Run Regression & Controlled Fault-Injection Tests
```bash
pytest -v
```

---

## Verification & Benchmark Highlights

All curated artifacts are stored under `benchmarks/results/` and can be reproduced with `benchmarks/scripts/` and `pytest`:

- **Regression & Controlled Fault-Injection Suite:** `24/24` automated tests passing across Phase 1, Phase 2, and Phase 3, including controlled local HTTP fixtures verifying 2/2 defect confirmation (HTTP `500`, JS `TypeError`, authentication bypass, DOM XSS, sort-order monotonicity), 1/2 intermittent defect downgrade to `potential_defect`, differential validation (ignoring pre-existing static page banners), environmental CDN/probe filtering, duplicate confirmation suppression, and runtime API discovery follow-up generation.
- **Phase 2 16-Application Benchmark (`benchmarks/results/phase2_rev1_rev2_rev3_16app_benchmark.json`):** `1,081` statically feasible test intents (`73.4%` assertive, `404` non-generic behavioral scenarios, `100%` control-step locator grounding) planned in `5.63s` total (`352 ms`/app) with `12.83 MB` peak memory.
- **Fresh End-to-End Pipeline (`benchmarks/results/e2e_5app_p1_p2_verification_summary.json`):** Verified consecutive `URL -> Phase 1 -> Phase 2` runs across 5 diverse architectures (SauceDemo, OWASP Juice Shop, UI Testing Playground, Playwright TodoMVC, Restful Booker) plus live Phase 3 closed-loop validation on an unseen public application (`quotes.toscrape.com`, where the authentication-rejection oracle detected and 2/2-confirmed the demo site's intentional accept-any-credential login behavior).
- **Neo4j Cross-Phase Traceability & Cross-Run Memory (`benchmarks/results/phase3_crossrun_and_hybrid_verify.json`):** Verified `100%` readback count match across all 16 Phase 1 categories, Phase 2 intents, and Phase 3 executions, plus cross-run hydration of prior confirmed defects into subsequent planning (`+0.0525` priority score boost while keeping historical records distinct from current-run reproduction).

---

## Current Capabilities & Honest Limitations

- **Supported:** SSR MPAs, hash-routed SPAs, history-API CSR SPAs (with grounded transition recovery on deep-link HTTP 404), authenticated sessions via operator-supplied credentials, blocking modals/drawers/cookie banners, client-side and API-backed validation, 22 UI testing categories, 7-level behavioral oracles, controlled 2/2 confirmation, and optional Neo4j persistence.
- **Limitations:**
  - Fresh Playwright browser contexts isolate client state (cookies, `localStorage`, `sessionStorage`), not external backend databases; server-mutating replays retain explicit `server_state_caveat` uncertainty rather than falsely confirming defects.
  - CAPTCHAs, MFA, and external third-party OAuth redirects are intentionally not bypassed and are reported as `blocked` / `missing_prerequisite`.
  - Visual verification checks DOM layout geometry (`has_horizontal_overflow`, visibility, focus ring, accessible names) rather than perceptual pixel-diff aesthetics.
  - Multi-user concurrency and timing race conditions are outside single-session execution scope.
  - Natural-language LLM-generated behavioral oracles (`llm_grounded_behavioral_oracle`) remain `inconclusive` in deterministic mode and require Hybrid mode for evidence-grounded LLM evaluation.
