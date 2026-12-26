# DraftReserve — Leak-Free Chronological Local Evaluation Report

> Strictly aggregate benchmark metrics computed locally from sibling `../grid-data`.
> Contains **zero** raw match payloads, **zero** match IDs, **zero** team/player names, and **zero** PII.
> Scientific integrity note: these are **observational offline recommendation & feasibility metrics**, not causal win probabilities.

## Evaluation Split & Leakage Controls

- **Valid LoL series evaluated:** 728
- **Chronological split:** 70% history / 30% held-out future
- **Cutoff timestamp (UTC):** `2025-09-13T20:00:00Z`
- **Leakage guarantee:** Strict `history.timestamp < target.timestamp` enforced via batch-flush pointer before every target series.
- **Sample sizes:** `n_train_series=509`, `n_test_series=219`, `n_test_multigame_series=153`, `n_test_games=287` (Games 2–5 with active Hard Fearless carryover).

## Aggregate Benchmark Results (Games 2–5)

| Strategy | Legal-Move Rate | Recall@5 | Recall@10 | 5-Role Feasibility | Median Latency | p95 Latency |
|---|---:|---:|---:|---:|---:|---:|
| Recent-Frequency Baseline (Fearless-filtered) | 100.00% | 13.28% | 24.74% | 100.00% | 0.10 ms | 0.27 ms |
| Greedy Single-Game Baseline (no lookahead) | 62.23% | 8.26% | 17.18% | 100.00% | 0.24 ms | 0.62 ms |
| **DraftReserve Fearless Role-Feasibility Lookahead** | 100.00% | 12.86% | 24.70% | 100.00% | 1.19 ms | 4.43 ms |

## Metric Definitions

- **Legal-Move Rate:** Share of top-5 recommended champions that are legal under Hard Fearless (not picked in Games 1..k-1).
- **Recall@5 / Recall@10:** Mean fraction of a game's 10 actual picked champions captured in the strategy's top-5 / top-10 ranked recommendations (ceiling for Recall@5 is `50.00%` because each game has 10 distinct picks).
- **5-Role Feasibility:** Share of team-game states where the exact bipartite solver (`src/engine/roles.py`) confirms a valid 5-player → 5-distinct-role → 5-distinct-available-champion assignment exists (using strictly prior observed player comfort pools backfilled with strictly prior role-level pools).
- **Latency:** Wall-clock time per evaluated game on local CPU (Python stdlib only).

---
*Generated locally by `scripts/run_chronological_eval.py`. Re-run locally with `../grid-data` present to reproduce.*
