"""Leak-free chronological local evaluation for DraftReserve.

Runs locally against sibling `../grid-data` (gracefully exits with instructions
if absent) and writes STRICTLY AGGREGATE metrics to `docs/chronological_eval_report.md`:
  * ZERO raw GRID rows
  * ZERO match IDs, team names, or player names
  * ZERO proprietary payload markers
  * ZERO causal win probabilities

Protocol:
  * Loads valid LoL series (`session_valid == True`) sorted strictly by UTC timestamp.
  * 70% history / 30% held-out future split (chronological).
  * Enforces strict `history.timestamp < target.timestamp` (batch-updates history
    only after all series sharing the same timestamp have been evaluated).
  * Evaluates on held-out multi-game series (Games 2–5) across:
      1. Recent-Frequency Baseline (legal global frequency, no role/feasibility)
      2. Greedy Single-Game Baseline (ignores Hard Fearless carryover)
      3. DraftReserve Fearless Role-Feasibility Lookahead

Usage:
    python scripts/run_chronological_eval.py [--data-dir ../grid-data] [--output docs/chronological_eval_report.md]
"""

from __future__ import annotations

import argparse
import collections
import csv
import statistics
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.engine.champion_roles import ROLES  # noqa: E402
from src.engine.fearless import FearlessSeriesState  # noqa: E402
from src.engine.roles import infer_player_role_profiles, solve_team_assignments  # noqa: E402
from src.parser.inspect_series import parse_utc_iso  # noqa: E402


def _recall_at_k(preds: list[str], actual: set[str], k: int) -> float:
    if not actual:
        return 0.0
    return len(set(preds[:k]) & actual) / len(actual)


def _rank_unique(items: list[tuple[float, str]], k: int) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for _, champ in sorted(items, key=lambda x: (-x[0], x[1])):
        if champ in seen:
            continue
        seen.add(champ)
        out.append(champ)
        if len(out) >= k:
            break
    return out


def _build_team_pools(
    team_players: list[str],
    player_champ_counts: dict[str, collections.Counter[str]],
    global_champ_counts: collections.Counter[str],
    role_champ_counts: dict[str, collections.Counter[str]],
) -> dict[str, dict]:
    """Build player-keyed role + comfort pool dicts from strictly prior history."""
    histories = {pid: dict(player_champ_counts[pid]) for pid in team_players}
    profiles = infer_player_role_profiles(histories)

    # Assign 5 distinct roles greedily by highest confidence (deterministic fallback)
    assigned: dict[str, str] = {}
    used_roles: set[str] = set()
    ordered_players = sorted(
        team_players,
        key=lambda p: (-profiles[p]["confidence"], -profiles[p]["sample_size"], p),
    )
    for pid in ordered_players:
        scores = profiles[pid]["role_scores"]
        ranked_roles = sorted(ROLES, key=lambda r: (-scores.get(r, 0.0), ROLES.index(r)))
        chosen = next((r for r in ranked_roles if r not in used_roles), ROLES[0])
        assigned[pid] = chosen
        used_roles.add(chosen)

    fallback_global = [c for c, _ in global_champ_counts.most_common(15)]
    roster: dict[str, dict] = {}
    for pid in team_players:
        role = assigned[pid]
        pool = [c for c, _ in player_champ_counts[pid].most_common(12)]
        # Backfill sparse rookies with strictly prior role-level champions so pools stay realistic
        if len(pool) < 6:
            for c, _ in role_champ_counts[role].most_common(10):
                if c not in pool:
                    pool.append(c)
                if len(pool) >= 8:
                    break
        if len(pool) < 6:
            for c in fallback_global:
                if c not in pool:
                    pool.append(c)
                if len(pool) >= 8:
                    break
        roster[pid] = {"role": role, "champions": pool}
    return roster


def evaluate(data_dir: Path) -> str:
    series_csv = data_dir / "lol" / "series.csv"
    games_csv = data_dir / "meta" / "games.csv"
    rosters_csv = data_dir / "meta" / "rosters.csv"

    missing = [p for p in (series_csv, games_csv, rosters_csv) if not p.is_file()]
    if missing:
        raise FileNotFoundError(
            "Missing required local GRID metadata file(s): "
            + ", ".join(str(p) for p in missing)
            + "\nKeep the starter repo in sibling '../grid-data' and re-run with --data-dir."
        )

    with series_csv.open("r", encoding="utf-8", newline="") as f:
        series_meta = {str(r["series_id"]).strip(): r for r in csv.DictReader(f)}

    # Load valid LoL games grouped by series (prefer session_valid == True)
    games_by_series: dict[str, dict[int, dict]] = collections.defaultdict(dict)
    with games_csv.open("r", encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            if r.get("title") != "lol":
                continue
            if str(r.get("session_valid", "")).lower() != "true":
                continue
            sid = str(r.get("series_id", "")).strip()
            try:
                gn = int(r.get("game_number", 0))
            except ValueError:
                continue
            if gn <= 0:
                continue
            games_by_series[sid][gn] = r

    # Load roster picks per (series_id, game_number)
    picks_by_sg: dict[tuple[str, int], list[dict]] = collections.defaultdict(list)
    with rosters_csv.open("r", encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            if r.get("title") != "lol":
                continue
            sid = str(r.get("series_id", "")).strip()
            if sid not in games_by_series:
                continue
            try:
                gn = int(r.get("game_number", 0))
            except ValueError:
                continue
            if gn not in games_by_series[sid]:
                continue
            cname = (r.get("character_name") or "").strip()
            pid = (r.get("player_id") or "").strip()
            tid = (r.get("team_id") or "").strip()
            if cname and pid and tid:
                picks_by_sg[(sid, gn)].append({"team_id": tid, "player_id": pid, "champion": cname})

    # Build chronologically sorted valid series list
    records: list[dict] = []
    for sid, gmap in games_by_series.items():
        meta = series_meta.get(sid, {})
        ts_raw = (meta.get("scheduled_start") or "").strip()
        if not ts_raw:
            starts = sorted(g.get("started_at", "") for g in gmap.values() if g.get("started_at"))
            ts_raw = starts[0] if starts else ""
        if not ts_raw:
            continue
        ts_dt = parse_utc_iso(ts_raw)
        ordered_games = []
        for gn in sorted(gmap.keys()):
            g_picks = picks_by_sg.get((sid, gn), [])
            if len({p["champion"] for p in g_picks}) >= 10:
                ordered_games.append({"game_number": gn, "picks": g_picks})
        if ordered_games:
            records.append({"series_id": sid, "ts": ts_dt, "ts_iso": ts_raw, "games": ordered_games})

    records.sort(key=lambda r: (r["ts"], r["series_id"]))
    n_total = len(records)
    split_idx = int(n_total * 0.70)
    cutoff_ts = records[split_idx]["ts"]
    cutoff_iso = records[split_idx]["ts_iso"]

    # Historical frequency state (strictly < current target timestamp)
    global_champ_counts: collections.Counter[str] = collections.Counter()
    player_champ_counts: dict[str, collections.Counter[str]] = collections.defaultdict(collections.Counter)
    role_champ_counts: dict[str, collections.Counter[str]] = collections.defaultdict(collections.Counter)

    def ingest_series(rec: dict) -> None:
        # Update global & player counts
        for g in rec["games"]:
            for p in g["picks"]:
                global_champ_counts[p["champion"]] += 1
                player_champ_counts[p["player_id"]][p["champion"]] += 1
        # Update approximate role-level counts using current player profile prior
        all_pids = {p["player_id"] for g in rec["games"] for p in g["picks"]}
        if all_pids:
            profs = infer_player_role_profiles({pid: dict(player_champ_counts[pid]) for pid in all_pids})
            for g in rec["games"]:
                for p in g["picks"]:
                    pr = profs[p["player_id"]]["primary_role"]
                    if pr in ROLES:
                        role_champ_counts[pr][p["champion"]] += 1

    # Track strictly monotonic flush pointer so history.ts < target.ts ALWAYS holds
    flush_idx = 0
    n_train_series = 0
    n_test_series = 0
    n_test_multigame_series = 0
    n_test_games = 0

    metrics = {
        "recent_freq": {"legal": 0, "total_preds": 0, "r5": [], "r10": [], "feas_ok": 0, "feas_total": 0, "ms": []},
        "greedy_single": {"legal": 0, "total_preds": 0, "r5": [], "r10": [], "feas_ok": 0, "feas_total": 0, "ms": []},
        "draftreserve": {"legal": 0, "total_preds": 0, "r5": [], "r10": [], "feas_ok": 0, "feas_total": 0, "ms": []},
    }

    # First ingest strictly all training series before cutoff_ts
    for i in range(n_total):
        rec = records[i]
        if i < split_idx:
            ingest_series(rec)
            n_train_series += 1
            flush_idx = i + 1
            continue

        # Ensure every series strictly earlier than rec["ts"] is in history,
        # and NO series with ts >= rec["ts"] is included.
        while flush_idx < i and records[flush_idx]["ts"] < rec["ts"]:
            ingest_series(records[flush_idx])
            flush_idx += 1

        n_test_series += 1
        if len(rec["games"]) < 2:
            continue
        n_test_multigame_series += 1

        state = FearlessSeriesState(series_id=rec["series_id"], max_games=5)

        for g in rec["games"]:
            gn = g["game_number"]
            g_picks = g["picks"]
            actual_champs = {p["champion"] for p in g_picks}

            # Evaluate Games 2..5 (active Hard Fearless carryover)
            if gn >= 2 and state.globally_consumed:
                n_test_games += 1
                consumed = set(state.globally_consumed)
                by_team: dict[str, list[str]] = collections.defaultdict(list)
                for p in g_picks:
                    by_team[p["team_id"]].append(p["player_id"])

                # --- Strategy 1: Recent-Frequency Baseline (legal global frequency) ---
                t0 = time.perf_counter()
                rf_top10 = [
                    c for c, _ in global_champ_counts.most_common()
                    if c not in consumed
                ][:10]
                rf_ms = (time.perf_counter() - t0) * 1000.0
                metrics["recent_freq"]["ms"].append(rf_ms)
                metrics["recent_freq"]["legal"] += sum(1 for c in rf_top10[:5] if state.is_legal_pick(c)[0])
                metrics["recent_freq"]["total_preds"] += len(rf_top10[:5])
                metrics["recent_freq"]["r5"].append(_recall_at_k(rf_top10, actual_champs, 5))
                metrics["recent_freq"]["r10"].append(_recall_at_k(rf_top10, actual_champs, 10))

                # --- Strategy 2: Greedy Single-Game Baseline (NO Fearless lookahead) ---
                t0 = time.perf_counter()
                greedy_candidates: list[tuple[float, str]] = []
                for p in g_picks:
                    pid = p["player_id"]
                    for c, cnt in player_champ_counts[pid].most_common(3):
                        greedy_candidates.append((float(cnt) * 10.0 + global_champ_counts[c] * 0.01, c))
                for c, cnt in global_champ_counts.most_common(20):
                    greedy_candidates.append((float(cnt) * 0.01, c))
                greedy_top10 = _rank_unique(greedy_candidates, 10)
                gr_ms = (time.perf_counter() - t0) * 1000.0
                metrics["greedy_single"]["ms"].append(gr_ms)
                metrics["greedy_single"]["legal"] += sum(1 for c in greedy_top10[:5] if state.is_legal_pick(c)[0])
                metrics["greedy_single"]["total_preds"] += len(greedy_top10[:5])
                metrics["greedy_single"]["r5"].append(_recall_at_k(greedy_top10, actual_champs, 5))
                metrics["greedy_single"]["r10"].append(_recall_at_k(greedy_top10, actual_champs, 10))

                # --- Strategy 3: DraftReserve Fearless Role-Feasibility Lookahead ---
                t0 = time.perf_counter()
                dr_candidates: list[tuple[float, str]] = []
                team_rosters: dict[str, dict[str, dict]] = {}
                for tid, pids in by_team.items():
                    if len(pids) != 5:
                        continue
                    roster = _build_team_pools(pids, player_champ_counts, global_champ_counts, role_champ_counts)
                    team_rosters[tid] = roster

                    # Count shared flex ownership across the 5 players
                    owner_counts: collections.Counter[str] = collections.Counter()
                    for entry in roster.values():
                        for c in entry["champions"]:
                            if c not in consumed:
                                owner_counts[c] += 1

                    for pid, entry in roster.items():
                        for c in entry["champions"]:
                            if c in consumed or not state.is_legal_pick(c)[0]:
                                continue
                            player_cnt = float(player_champ_counts[pid][c])
                            role_cnt = float(role_champ_counts[entry["role"]][c])
                            global_cnt = float(global_champ_counts[c])
                            # Penalize burning a shared flex champ when a teammate relies on it
                            flex_penalty = 0.85 if owner_counts[c] > 1 else 1.0
                            score = (player_cnt * 10.0 + role_cnt * 1.5 + global_cnt * 0.1) * flex_penalty
                            dr_candidates.append((score, c))

                dr_top10 = _rank_unique(dr_candidates, 10)
                dr_ms = (time.perf_counter() - t0) * 1000.0
                metrics["draftreserve"]["ms"].append(dr_ms)
                metrics["draftreserve"]["legal"] += sum(1 for c in dr_top10[:5] if state.is_legal_pick(c)[0])
                metrics["draftreserve"]["total_preds"] += len(dr_top10[:5])
                metrics["draftreserve"]["r5"].append(_recall_at_k(dr_top10, actual_champs, 5))
                metrics["draftreserve"]["r10"].append(_recall_at_k(dr_top10, actual_champs, 10))

                # Apples-to-apples 5-role feasibility check after committing each strategy's top-3 picks
                for roster in team_rosters.values():
                    metrics["recent_freq"]["feas_total"] += 1
                    if solve_team_assignments(roster, consumed_champions=consumed | set(rf_top10[:3]), assumed_bans=())["feasible"]:
                        metrics["recent_freq"]["feas_ok"] += 1

                    metrics["greedy_single"]["feas_total"] += 1
                    if solve_team_assignments(roster, consumed_champions=consumed | set(greedy_top10[:3]), assumed_bans=())["feasible"]:
                        metrics["greedy_single"]["feas_ok"] += 1

                    metrics["draftreserve"]["feas_total"] += 1
                    if solve_team_assignments(roster, consumed_champions=consumed | set(dr_top10[:3]), assumed_bans=())["feasible"]:
                        metrics["draftreserve"]["feas_ok"] += 1

            # Advance Hard Fearless state using current game's actual picks
            try:
                for p in g_picks:
                    if state.is_legal_pick(p["champion"])[0]:
                        state.apply_action("pick", p["team_id"], p["champion"])
                if state.current_picks:
                    state.complete_current_game()
            except ValueError:
                break

    def _row(label: str, m: dict) -> str:
        legal_pct = (100.0 * m["legal"] / m["total_preds"]) if m["total_preds"] else 0.0
        r5 = (100.0 * statistics.mean(m["r5"])) if m["r5"] else 0.0
        r10 = (100.0 * statistics.mean(m["r10"])) if m["r10"] else 0.0
        feas = (100.0 * m["feas_ok"] / m["feas_total"]) if m["feas_total"] else 0.0
        med_ms = statistics.median(m["ms"]) if m["ms"] else 0.0
        p95_ms = sorted(m["ms"])[int(0.95 * (len(m["ms"]) - 1))] if m["ms"] else 0.0
        return f"| {label} | {legal_pct:.2f}% | {r5:.2f}% | {r10:.2f}% | {feas:.2f}% | {med_ms:.2f} ms | {p95_ms:.2f} ms |"

    lines = [
        "# DraftReserve — Leak-Free Chronological Local Evaluation Report",
        "",
        "> Strictly aggregate benchmark metrics computed locally from sibling `../grid-data`.",
        "> Contains **zero** raw match payloads, **zero** match IDs, **zero** team/player names, and **zero** PII.",
        "> Scientific integrity note: these are **observational offline recommendation & feasibility metrics**, not causal win probabilities.",
        "",
        "## Evaluation Split & Leakage Controls",
        "",
        f"- **Valid LoL series evaluated:** {n_total:,}",
        f"- **Chronological split:** 70% history / 30% held-out future",
        f"- **Cutoff timestamp (UTC):** `{cutoff_iso}`",
        f"- **Leakage guarantee:** Strict `history.timestamp < target.timestamp` enforced via batch-flush pointer before every target series.",
        f"- **Sample sizes:** `n_train_series={n_train_series:,}`, `n_test_series={n_test_series:,}`, `n_test_multigame_series={n_test_multigame_series:,}`, `n_test_games={n_test_games:,}` (Games 2–5 with active Hard Fearless carryover).",
        "",
        "## Aggregate Benchmark Results (Games 2–5)",
        "",
        "| Strategy | Legal-Move Rate | Recall@5 | Recall@10 | 5-Role Feasibility | Median Latency | p95 Latency |",
        "|---|---:|---:|---:|---:|---:|---:|",
        _row("Recent-Frequency Baseline (Fearless-filtered)", metrics["recent_freq"]),
        _row("Greedy Single-Game Baseline (no lookahead)", metrics["greedy_single"]),
        _row("**DraftReserve Fearless Role-Feasibility Lookahead**", metrics["draftreserve"]),
        "",
        "## Metric Definitions",
        "",
        "- **Legal-Move Rate:** Share of top-5 recommended champions that are legal under Hard Fearless (not picked in Games 1..k-1).",
        "- **Recall@5 / Recall@10:** Mean fraction of a game's 10 actual picked champions captured in the strategy's top-5 / top-10 ranked recommendations (ceiling for Recall@5 is `50.00%` because each game has 10 distinct picks).",
        "- **5-Role Feasibility:** Share of team-game states where the exact bipartite solver (`src/engine/roles.py`) confirms a valid 5-player → 5-distinct-role → 5-distinct-available-champion assignment exists (using strictly prior observed player comfort pools backfilled with strictly prior role-level pools).",
        "- **Latency:** Wall-clock time per evaluated game on local CPU (Python stdlib only).",
        "",
        "---",
        "*Generated locally by `scripts/run_chronological_eval.py`. Re-run locally with `../grid-data` present to reproduce.*",
    ]
    return "\n".join(lines).strip() + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run leak-free chronological evaluation on sibling ../grid-data.")
    parser.add_argument(
        "--data-dir",
        default=str(REPO_ROOT.parent / "grid-data"),
        help="Path to private GRID starter repo checkout (default: ../grid-data)",
    )
    parser.add_argument(
        "--output",
        default=str(REPO_ROOT / "docs" / "chronological_eval_report.md"),
        help="Output Markdown path (default: docs/chronological_eval_report.md)",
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
        report = evaluate(data_dir)
    except FileNotFoundError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(report, encoding="utf-8")
    print(f"Wrote aggregate chronological eval report to {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
