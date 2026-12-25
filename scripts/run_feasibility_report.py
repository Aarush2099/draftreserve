"""Generate a sanitized, aggregate-only feasibility report from sibling `../grid-data`.

Strictly outputs aggregate counts and percentages ONLY:
  * ZERO raw GRID JSON lines
  * ZERO team names, player names, match IDs, or PII
  * ZERO proprietary event markers

Usage:
    python scripts/run_feasibility_report.py [--data-dir ../grid-data] [--output docs/feasibility_report.md]
"""

from __future__ import annotations

import argparse
import collections
import csv
import sys
from pathlib import Path


def build_report(data_dir: Path) -> str:
    series_csv = data_dir / "lol" / "series.csv"
    games_csv = data_dir / "meta" / "games.csv"
    rosters_csv = data_dir / "meta" / "rosters.csv"

    missing = [p for p in (series_csv, games_csv) if not p.is_file()]
    if missing:
        raise FileNotFoundError(
            "Missing required local GRID metadata file(s): "
            + ", ".join(str(p) for p in missing)
            + "\nClone the proprietary starter repository into a sibling '../grid-data' "
            "folder (never inside 'draftreserve/') and re-run with --data-dir."
        )

    with series_csv.open("r", encoding="utf-8", newline="") as f:
        series_rows = list(csv.DictReader(f))

    with games_csv.open("r", encoding="utf-8", newline="") as f:
        lol_games = [r for r in csv.DictReader(f) if r.get("title") == "lol"]

    # Group games per series, preferring valid session if a series has >1 session
    by_series: dict[str, dict[str, dict]] = collections.defaultdict(dict)
    valid_series: set[str] = set()
    invalid_series: set[str] = set()
    games_with_patch = 0
    multi_session_series: set[str] = set()

    for g in lol_games:
        sid = str(g.get("series_id", "")).strip()
        gn = str(g.get("game_number", "")).strip()
        sv = str(g.get("session_valid", "")).lower() == "true"
        session_no = str(g.get("session", "1")).strip()
        if session_no != "1":
            multi_session_series.add(sid)
        if sv:
            valid_series.add(sid)
        else:
            invalid_series.add(sid)
        if (g.get("patch") or "").strip():
            games_with_patch += 1
        if gn not in by_series[sid] or sv:
            by_series[sid][gn] = g

    total_series = len(series_rows)
    valid_only_count = len(valid_series - invalid_series)
    valid_with_any_valid_session = len(valid_series)
    invalid_only_count = len(invalid_series - valid_series)
    invalid_any_count = len(invalid_series)

    games_per_series = collections.Counter(len(v) for v in by_series.values())
    bo5_five_game_sids = {sid for sid, v in by_series.items() if len(v) == 5}
    four_game_sids = {sid for sid, v in by_series.items() if len(v) == 4}
    one_to_three_game_count = sum(
        cnt for n_games, cnt in games_per_series.items() if n_games in (1, 2, 3)
    )

    scheduled_dates = sorted(
        s["scheduled_start"] for s in series_rows if (s.get("scheduled_start") or "").strip()
    )
    date_start = scheduled_dates[0] if scheduled_dates else "unknown"
    date_end = scheduled_dates[-1] if scheduled_dates else "unknown"

    # Verify Hard Fearless (zero repeated champions across Games 1..5) using meta/rosters.csv
    has_rosters = rosters_csv.is_file()
    hf_checked = 0
    hf_passed = 0
    hf_failed = 0
    rosters_has_role_col = False

    if has_rosters:
        picks_by_sg: dict[tuple[str, str], set[str]] = collections.defaultdict(set)
        with rosters_csv.open("r", encoding="utf-8", newline="") as f:
            reader = csv.DictReader(f)
            fieldnames = reader.fieldnames or []
            rosters_has_role_col = any(c.lower() in ("role", "roles", "lane", "position") for c in fieldnames)
            for r in reader:
                if r.get("title") != "lol":
                    continue
                sid = str(r.get("series_id", "")).strip()
                if sid not in bo5_five_game_sids:
                    continue
                gn = str(r.get("game_number", "")).strip()
                cname = (r.get("character_name") or "").strip()
                if cname:
                    picks_by_sg[(sid, gn)].add(cname)

        for sid in sorted(bo5_five_game_sids):
            hf_checked += 1
            seen: set[str] = set()
            violation = False
            for gn in sorted(by_series[sid].keys(), key=int):
                gpicks = picks_by_sg.get((sid, gn), set())
                if seen & gpicks:
                    violation = True
                    break
                seen |= gpicks
            if violation:
                hf_failed += 1
            else:
                hf_passed += 1

    patch_pct = (100.0 * games_with_patch / len(lol_games)) if lol_games else 0.0
    hf_pct = (100.0 * hf_passed / hf_checked) if hf_checked else 0.0

    # Game count breakdown lines
    dist_lines = "\n".join(
        f"| {n} game{'s' if n != 1 else ''} | {games_per_series[n]} |"
        for n in sorted(games_per_series.keys())
    )

    hf_section = (
        f"- **Hard Fearless verification (5-game Bo5 series):** {hf_passed}/{hf_checked} passed ({hf_pct:.1f}%), {hf_failed} violations."
        if has_rosters
        else "- **Hard Fearless verification:** skipped (`meta/rosters.csv` not present locally)."
    )

    lines = [
        "# DraftReserve — Aggregate-Only Local Feasibility Report",
        "",
        "> Strictly sanitized aggregate statistics computed locally from sibling `../grid-data`.",
        "> Contains **zero** raw match payloads, **zero** team/player names, **zero** match IDs, and **zero** PII.",
        "",
        "## Dataset Coverage (League of Legends)",
        "",
        f"- **Total LoL series (`lol/series.csv`):** {total_series:,}",
        f"- **Valid series (any valid session):** {valid_with_any_valid_session:,} ({valid_only_count:,} valid-only, {invalid_only_count:,} invalid-only, {invalid_any_count:,} with at least one invalid session)",
        f"- **Multi-session series (`session > 1`):** {len(multi_session_series):,}",
        f"- **Total LoL games (`meta/games.csv`):** {len(lol_games):,}",
        f"- **Patch coverage (`meta/games.csv`):** {games_with_patch:,}/{len(lol_games):,} ({patch_pct:.2f}%)",
        f"- **Chronological date span (UTC `scheduled_start`):** `{date_start}` to `{date_end}`",
        "",
        "## Series Length Distribution (Bo1 / Bo3 vs Bo5)",
        "",
        "| Games Played | Series Count |",
        "|---|---:|",
        dist_lines,
        "",
        f"- **1–3 game series (Bo1 / Bo3 / 3-0 Bo5 sweeps):** {one_to_three_game_count:,}",
        f"- **Confirmed Bo5 series (4–5 games played):** {len(four_game_sids) + len(bo5_five_game_sids):,} ({len(four_game_sids):,} went 4 games, {len(bo5_five_game_sids):,} went full 5 games)",
        hf_section,
        "",
        "## Documented Schema Gaps & Engineering Mitigations",
        "",
        "| Gap | Observed Status | Mitigation |",
        "|---|---|---|",
        f"| Explicit role/lane tags | Absent (`roles: []` in event feeds; `role` column present in `meta/rosters.csv`: `{rosters_has_role_col}`) | Solved by `src/engine/roles.py` (`infer_player_role_profiles` + editable priors in `src/engine/champion_roles.py` + exact 5-role bipartite solver) |",
        f"| Per-game `map.patch` in event feeds | Null in inspected raw feed | Enriched via `meta/games.csv` (`{games_with_patch:,}/{len(lol_games):,}` populated) in `src/parser/inspect_series.py --games-csv` |",
        f"| Invalid sessions | {invalid_any_count} series contain an invalid session | Flagged/skipped via `valid: false` detection in `src/parser/inspect_series.py` |",
        f"| Multi-session feed resets | {len(multi_session_series)} LoL series restart `sequenceNumber` at 1 | Deduplicated by session selection preferring valid session with most games |",
        "",
        "---",
        "*Generated by `scripts/run_feasibility_report.py`. Scientific integrity note: no causal win probabilities are computed or reported.*",
    ]
    return "\n".join(lines).strip() + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Generate aggregate-only feasibility report from sibling ../grid-data."
    )
    parser.add_argument(
        "--data-dir",
        default=str(Path(__file__).resolve().parent.parent.parent / "grid-data"),
        help="Path to private GRID starter repo checkout (default: ../grid-data)",
    )
    parser.add_argument(
        "--output",
        default=str(Path(__file__).resolve().parent.parent / "docs" / "feasibility_report.md"),
        help="Output Markdown path (default: docs/feasibility_report.md)",
    )
    args = parser.parse_args(argv)

    data_dir = Path(args.data_dir)
    if not data_dir.exists():
        print(
            f"ERROR: Data directory not found: {data_dir}\n"
            "Clone the private GRID starter repository next to 'draftreserve/' as '../grid-data' "
            "or pass --data-dir PATH.",
            file=sys.stderr,
        )
        return 1

    try:
        report = build_report(data_dir)
    except FileNotFoundError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(report, encoding="utf-8")
    print(f"Wrote sanitized aggregate feasibility report to {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
