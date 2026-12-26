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
- **Strict comfort-pool coverage:** `n_rosters_with_history=548` team-games where all 5 players have >= 1 prior observed game (zero global/role backfill); `n_late_rosters_with_history=256` in Games 3–5.
- **Entering-game baseline (before new picks):** Strict 5-Role Feasibility = **99.45%** (`545/548`); Late-Series Bottleneck Pinch Rate (Games 3–5, `<= 2` comfort picks in at least one role) = **5.86%** (`15/256`).

## Aggregate Benchmark Results (Games 2–5)

| Strategy | Legal-Move Rate | Recall@5 | Recall@10 | Strict Comfort 5-Role Feasibility | Late-Series Pinch Rate (G3–5) | Median Latency | p95 Latency |
|---|---:|---:|---:|---:|---:|---:|---:|
| Recent-Frequency (Global, Fearless-filtered) | 100.00% | 13.28% | 24.74% | 99.09% | 7.42% | 0.06 ms | 0.11 ms |
| Greedy Single-Game (No Fearless filter) | 62.23% | 8.26% | 17.18% | 99.45% | 6.25% | 0.16 ms | 0.27 ms |
| **DraftReserve Fearless Lookahead** | 100.00% | 13.62% | 24.74% | 98.72% | 7.42% | 1.23 ms | 2.22 ms |

## Comfort now or flexibility later?

Across 728 series, 287 held-out Games 2–5 contributed to pick recall. DraftReserve returned 100.00% legal top-five recommendations at 1.23 ms median versus 62.23% legality for unfiltered Greedy. Fearless-filtered Global Recent-Frequency also reached 100.00%. Player-conditioned Recall@5 was 13.62% versus global 13.28%, a gain of 0.34 percentage points.

Strict five-role feasibility after committing the top three fell to 98.72% versus global 99.09% across 548 eligible team-games. A familiar pick in Game 3 or 4 can use up a player's last flexible option, while a popular pick outside that pool can leave it intact for Game 5. This is a plausible explanation for the trade-off. The observational comparison establishes neither the cause nor an effect on wins.

## Key Takeaways & Limitations

- **Hard Fearless legality & latency:** DraftReserve achieves **100.00%** legal-move rate (matching Fearless-filtered Global Frequency at 100.00%, vs **62.23%** for Greedy Single-Game without lookahead) at **1.23 ms** median latency per game (sub-5ms real-time coaching budget).
- **Player-conditioned comfort recall:** Conditioning on strictly prior player comfort frequencies with gentle role smoothing yields **13.62%** Recall@5 (ceiling `50.00%` for 10 actual picks/game), compared with 13.28% for Global Recent-Frequency and 8.26% for Greedy Single-Game.
- **Strict comfort feasibility & honest limitations:** Without global backfill, **0.55%** of entering team-games (`n=548`) already lack a full 5-role match on prior observed comfort picks alone, and **5.86%** of Games 3–5 team-games (`n=256`) hit a `<= 2` comfort-pick bottleneck. DraftReserve measures deterministic pool feasibility and observational pick recall only — it makes **no causal win-probability claims**.

## Metric Definitions

- **Legal-Move Rate:** Share of top-5 recommended champions that are legal under Hard Fearless (not picked in Games 1..k-1).
- **Recall@5 / Recall@10:** Mean fraction of a game's 10 actual picked champions captured in the strategy's top-5 / top-10 ranked recommendations (ceiling for Recall@5 is `50.00%`).
- **Strict Comfort 5-Role Feasibility:** Share of team-game states (all 5 players with prior history, **no backfill**) where the exact bipartite solver (`src/engine/roles.py`) finds a valid 5-player → 5-role → 5-champion assignment after committing the strategy's top-3 picks.
- **Late-Series Pinch Rate (G3–5):** Fraction of Games 3–5 team-games (strict pools, no backfill) where at least one role drops to `<= 2` remaining comfort picks after committing the strategy's top-3 picks.

---
*Generated locally by `scripts/run_chronological_eval.py`. Re-run locally with `../grid-data` present to reproduce.*
