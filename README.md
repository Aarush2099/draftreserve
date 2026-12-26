# DraftReserve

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

Code and synthetic fixtures in this repository are released under the [MIT License](LICENSE). Proprietary hackathon match data is governed separately by the starter repository's `LICENSE.md` and is not redistributed here.
