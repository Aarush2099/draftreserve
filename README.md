# Pinch

*Draft Games 1–4 without stranding Game 5.*

**[Open the Coach Preparation Desk](https://pinch-26c1.onrender.com/)** · [Screenshots](docs/screenshots/) · [Recording guide](docs/DEMO_SCRIPT.md)

Compare three Game 4 plans under Hard Fearless. Toggle **Sivir** in the first scenario, then reset the default bans and open **Preview Coach Card**. Render Free may take 50 seconds or more to wake. The Docker image uses the two synthetic roster files only. The Python quickstart below also works from a fresh clone.


Scrub G1–G3 to see both teams after each game's picks. G4 applies the active branch. G5 keeps those locks and applies assumed bans. The sparkline plots exact assignments for each roster, with a gap for missing rounds. Press **O** to switch graphs or **C** to open Counter-pinch. Simulate the first package on Branch A to see the opponent lose every MID option and fall from 432 assignments to zero. Reset to return to our roster.

Once the page loads, the four API calls retry HTTP 502, 503 and 504 up to three times after 1.5, 3 and 6 seconds. The first page request still depends on Render waking up.

In the first synthetic scenario, select Branch A and hover Jayce. Two roles can use him, but the five cyan paths assign him once. Toggle a champion to test a ban. Build a fourth Game 4 plan against A’s opponent picks, then compare the changes in Game 5 reserve. The second scenario projects from Game 3 and omits intervening Game 4 picks.

**Counter-pinch** recommends in-game League of Legends bans. It searches the opponent’s remaining comfort pools, excluding locks and existing bans. With Ambessa and Ryze already planned, banning Aurora, Galio and Sylas cuts Branch A’s opposing matchings from 432 to zero. Simulate the package to check it against the full solver. These counts describe the synthetic pools, not a team’s chance of winning.

## Try the synthetic coaching desk

```bash
python -m unittest discover -s tests -v
python -m src.web.server --port 8080
```

Open http://127.0.0.1:8080 in a browser. Python standard library only. The public desk loads synthetic rosters exclusively. Licensed GRID inputs stay outside this repository and deployment.

[PyCharm 2026.3.2 and JetBrains AI review](docs/JETBRAINS_WORKFLOW.md) · [Feasibility](docs/feasibility_report.md) · [Chronological evaluation](docs/chronological_eval_report.md)

Across 728 series, 287 held-out Games 2–5 contributed to pick recall. Pinch returned 100.00% legal top-five recommendations at 1.23 ms median versus 62.23% legality for unfiltered Greedy. Fearless-filtered Global Recent-Frequency also reached 100.00%. Player-conditioned Recall@5 was 13.62% versus global 13.28%, a gain of 0.34 percentage points.

Strict five-role feasibility after committing the top three fell to 98.72% versus global 99.09% across 548 eligible team-games. A familiar pick in Game 3 or 4 can use up a player's last flexible option, while a popular pick outside that pool can leave it intact for Game 5. This is a plausible explanation for the trade-off. The observational comparison establishes neither the cause nor an effect on wins.

Fearless Draft preparation desk for League of Legends coaches (Sky's The Limit 2026 — Cloud9 × JetBrains Hackathon).

This repository contains **only original code and synthetic fixtures**. No proprietary GRID or Riot match data is included or committed here.

## Data Isolation Policy

The official hackathon dataset (`stl-hackathon-2026-grid-starter`) is proprietary and **must stay outside this repository**:

```text
draftreserve-workspace/
├── draftreserve/   ← this public git repo (code + synthetic fixtures only)
└── grid-data/      ← PRIVATE local sparse clone (never commit or copy in)
```

- `.gitignore` blocks `*.zst`, `*.jsonl`, `*.parquet`, `*.duckdb`, `*.sqlite`, `grid-data/`, `data/raw/`, and `data/cache/`.
- `scripts/check_no_proprietary_data.py` scans tracked files for forbidden extensions/paths, files >2 MB, GRID event payload markers, and missing `"synthetic": true` flags on `fixtures/*.json`.

## Coach Preparation Desk UI (Synthetic Data Only)

Launch the zero-dependency 1-screen dark-mode web desk locally:

```bash
python -m src.web.server --port 8080
```

Then open `http://127.0.0.1:8080` to switch synthetic scenarios, toggle assumed Game 5 opponent bans live, inspect per-role comfort reserves and flex contention, and export offline Coach Cards (`.md` / `.json`).

## Verification (Zero GRID Data Required)

Run unit & web API smoke tests (Python stdlib `unittest` only):

```bash
python -m unittest discover -s tests -v
```

Run the zero-leak guard:

```bash
python scripts/check_no_proprietary_data.py
```

Export a sample printable Coach Card from CLI:

```bash
python -m src.engine.branches
```

## Local Licensed GRID Parsing & Evaluation

All commands below read from sibling `../grid-data` and output only local summaries or strictly aggregate metrics (never raw rows, match IDs, or PII):

```bash
# Inspect one series feed
python src/parser/inspect_series.py ../grid-data/lol/events_<series_id>_grid.jsonl.zst \
  --series-csv ../grid-data/lol/series.csv \
  --games-csv ../grid-data/meta/games.csv

# Regenerate aggregate-only feasibility report (docs/feasibility_report.md)
python scripts/run_feasibility_report.py --data-dir ../grid-data

# Reproduce leak-free chronological local evaluation (docs/chronological_eval_report.md)
python scripts/run_chronological_eval.py --data-dir ../grid-data
```

Requires Python 3.14+ (`compression.zstd` stdlib) or `pip install zstandard` on Python 3.13 and earlier.

## License

Self-hosted Barlow Condensed, Inter and JetBrains Mono include their SIL Open Font Licenses under src/web/static/fonts.

Code and synthetic fixtures in this repository are released under the [MIT License](LICENSE). Proprietary hackathon match data is governed separately by the starter repository's `LICENSE.md` and is not redistributed here.

## Counter-pinch search

POST `/api/counter-pinch` with `{"scenario_id":"synthetic-rosters-01","branch_id":"Branch A"}`. The default search tries up to three additional bans within five total. It counts distinct lineups once and indexes each champion’s appearances as a bit set. Combining sets removes a lineup once even if multiple bans hit it. Ties use critical role count, fewer bans and alphabetical order. The minimum includes single bans. The endpoint returns the top packages overall and by size. POST `/api/compare` or `/api/coach-card` with an optional `custom_branch` array in TOP, JUNGLE, MID, BOT, SUPPORT order.

On Python 3.15, 30 local calls per preset across both synthetic fixtures gave per-branch medians of 1.14–1.94 ms and a maximum of 2.764 ms across 180 calls. These measurements exclude HTTP, rendering and cold starts. Run `python -m unittest discover -s tests -v` for the exhaustive small-roster comparison.
