# Architecture on one page

The whole Research Desk distributed backend on one A3 landscape sheet, drawn from `main` at commit `ebae5fd` (2026-12-14). The root [README](../README.md#architecture) embeds the same sheet.

[![Research Desk A3 architecture poster](architecture/research-desk-architecture.jpg)](architecture/research-desk-architecture.jpg)

## How to read the sheet

- **Section 1 — Run time & distributed flow.**
  - **Callers:** Mode A (`harness/replay.py`, scripted `WorkloadFile` replay for all measured experiments) and Mode B (`mcp:8003`, Streamable HTTP behind a Cloudflare quick tunnel for the live Claude Code demo).
  - **Deployed stack (Docker Compose or 2 AWS EC2 instances):** Job API (`8000`) → Gateway Admission (`POST /admit`, backlog ledger) → Redis Task Stream (`rd:tasks`) → Worker Pool (`workers 1..W`) + Lease Heartbeat (`lease.py`) → Query Normalization & Shared Cache (`rd:cache:*`) + In-Flight Merge (`rd:inflight:*`, `rd:waiters:*`, `rd:done:*`) → Paced Gateway (`8002`, single door) → Provider Simulator (`8001`, isolated `t3.small` on AWS) → Lead Gather (`wait_all` or `deadline_partial`).
  - **Shared state & observability:** Redis 7 (`6379`) provides the shared `TIME` clock (eliminating cross-host clock skew), streams, cache, merge locks, checkpoints, and lease heartbeats. Every service emits structured events (`events.emit` → `rd:events`) and Prometheus metrics (`8000/8001/8002`), scraped every 5 s by Prometheus (`9090`) for Grafana (`3000`, 8 panels) and streamed via SSE to the Live Control Room (`8004`).
- **Section 2 — Validation, deployment & measured results.**
  - **A. Contract-first & CI:** single source of truth (`docs/contracts.md` ↔ `src/researchdesk/contracts.py`, enforced by `tests/test_contracts.py`), 761 pytest tests across 63 test files, GitHub Actions CI, 98 merged PRs.
  - **B. Three execution tiers:** simulator (`prototype/`), local 9-container Docker Compose, and 2-instance AWS EC2 (`deploy/up.sh` / `down.sh`).
  - **C–E. Experiments E1–E5 & live demo:** all headline metrics verified from frozen CSVs in `results/` and the 2026-12-14 live MCP run.

## Colour legend

- **Blue:** Callers & entry (`Mode A` harness, `Mode B` public MCP, live board capture)
- **Teal:** Coordination, workers, cache/merge & paced gateway
- **Amber / Rust:** Rate-limited Provider Simulator (`20 calls/min`)
- **Purple:** Redis shared state, clock & streams (plus E1/E5 queue analysis)
- **Gold:** Contract, execution tiers & CI
- **Crimson:** Task leases, fault recovery & observability

Solid arrows trace synchronous/request-path flow; dashed arrows trace background leases, heartbeats, admission checks, and event/metric streams.

## Honest limits

- The provider is an arXiv simulator (`RD_CORPUS_SIZE=200`); all measured runs use scripted `harness` jobs (`RD_TIME_SCALE=0.1`, E4 also `1.0`).
- E3 and E5 are simulator-only; E2 and E4 AWS runs are 1 seed per setting.
- MCP handles are unauthenticated (OAuth 2.1 is future work); gateway, provider, and Redis are single instances.
