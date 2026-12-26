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
  * Enforces strict `history.timestamp < target.timestamp` via batch-flush pointer.
  * Evaluates on held-out multi-game series (Games 2–5) across:
      1. Recent-Frequency Baseline (global frequency, Fearless-filtered)
      2. Greedy Single-Game Baseline (ignores Hard Fearless carryover)
      3. DraftReserve Fearless Role-Feasibility Lookahead (player-conditioned comfort
         frequencies + gentle role smoothing + Hard Fearless legality + feasibility guard)
  * Tracks non-saturated coach-relevant metrics using STRICT player-comfort pools
    (NO global/role backfill):
      - Strict Player-Comfort 5-Role Feasibility (%) over team-games where all 5 players
        have prior observed history (`n_rosters_with_history`).
      - Late-Series Bottleneck Pinch Rate (Games 3–5): fraction of team-games where
        at least one role drops to <= 2 remaining comfort picks.

Usage:
    python scripts/run_chronological_eval.py [--data-dir ../grid-data] [--output docs/chronological_eval_report.md]
"""

from __future__ import annotations

import argparse
import collections
import csv
import math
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


def _assign_distinct_roles(
    team_players: list[str],
    player_champ_counts: dict[str, collections.Counter[str]],
) -> dict[str, str]:
    """Infer 5 distinct roles for a team using strictly prior player champion histories."""
    histories = {pid: dict(player_champ_counts[pid]) for pid in team_players}
    profiles = infer_player_role_profiles(histories)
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
    return assigned


def _build_strict_player_comfort_roster(
    team_players: list[str],
    player_champ_counts: dict[str, collections.Counter[str]],
) -> tuple[dict[str, dict], bool]:
    """Build STRICT player-comfort roster pools with ZERO global or role backfill.

    Returns (roster_dict, all_five_have_history).
    """
    assigned = _assign_distinct_roles(team_players, player_champ_counts)
    roster: dict[str, dict] = {}
    all_have_history = True
    for pid in team_players:
        counts = player_champ_counts[pid]
        if not counts:
            all_have_history = False
        roster[pid] = {
            "role": assigned[pid],
            "champions": [c for c, _ in counts.most_common()],
        }
    return roster, all_have_history


def _has_bottleneck_pinch(solver_result: dict, threshold: int = 2) -> bool:
    """Return True if any role has <= threshold remaining comfort picks."""
    depths = solver_result.get("reserve_depth_by_role", {})
    return any(d <= threshold for d in depths.values())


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
    cutoff_iso = records[split_idx]["ts_iso"]

    global_champ_counts: collections.Counter[str] = collections.Counter()
    player_champ_counts: dict[str, collections.Counter[str]] = collections.defaultdict(collections.Counter)
    role_champ_counts: dict[str, collections.Counter[str]] = collections.defaultdict(collections.Counter)

    def ingest_series(rec: dict) -> None:
        all_pids = {p["player_id"] for g in rec["games"] for p in g["picks"]}
        for g in rec["games"]:
            for p in g["picks"]:
                global_champ_counts[p["champion"]] += 1
                player_champ_counts[p["player_id"]][p["champion"]] += 1
        if all_pids:
            profs = infer_player_role_profiles({pid: dict(player_champ_counts[pid]) for pid in all_pids})
            for g in rec["games"]:
                for p in g["picks"]:
                    pr = profs[p["player_id"]]["primary_role"]
                    if pr in ROLES:
                        role_champ_counts[pr][p["champion"]] += 1

    flush_idx = 0
    n_train_series = 0
    n_test_series = 0
    n_test_multigame_series = 0
    n_test_games = 0
    n_rosters_with_history = 0
    n_late_rosters_with_history = 0
    baseline_late_pinched = 0
    baseline_strict_feasible = 0

    def _new_bucket() -> dict:
        return {
            "legal": 0,
            "total_preds": 0,
            "r5": [],
            "r10": [],
            "strict_feas_ok": 0,
            "strict_feas_total": 0,
            "late_pinch": 0,
            "late_total": 0,
            "ms": [],
        }

    metrics = {
        "recent_freq": _new_bucket(),
        "greedy_single": _new_bucket(),
        "draftreserve": _new_bucket(),
    }

    for i in range(n_total):
        rec = records[i]
        if i < split_idx:
            ingest_series(rec)
            n_train_series += 1
            flush_idx = i + 1
            continue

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

            if gn >= 2 and state.globally_consumed:
                n_test_games += 1
                consumed = set(state.globally_consumed)
                by_team: dict[str, list[str]] = collections.defaultdict(list)
                for p in g_picks:
                    by_team[p["team_id"]].append(p["player_id"])

                # Build STRICT player-comfort rosters (no global/role backfill)
                strict_rosters: dict[str, dict] = {}
                for tid, pids in by_team.items():
                    if len(pids) != 5:
                        continue
                    roster, all_seen = _build_strict_player_comfort_roster(pids, player_champ_counts)
                    if all_seen:
                        strict_rosters[tid] = roster

                # --- Strategy 1: Recent-Frequency Baseline (global, Fearless-filtered) ---
                t0 = time.perf_counter()
                rf_top10 = [
                    c for c, _ in global_champ_counts.most_common()
                    if c not in consumed
                ][:10]
                metrics["recent_freq"]["ms"].append((time.perf_counter() - t0) * 1000.0)
                metrics["recent_freq"]["legal"] += sum(1 for c in rf_top10[:5] if state.is_legal_pick(c)[0])
                metrics["recent_freq"]["total_preds"] += len(rf_top10[:5])
                metrics["recent_freq"]["r5"].append(_recall_at_k(rf_top10, actual_champs, 5))
                metrics["recent_freq"]["r10"].append(_recall_at_k(rf_top10, actual_champs, 10))

                # --- Strategy 2: Greedy Single-Game Baseline (NO Fearless filter) ---
                t0 = time.perf_counter()
                greedy_candidates: list[tuple[float, str]] = []
                for p in g_picks:
                    pid = p["player_id"]
                    for c, cnt in player_champ_counts[pid].most_common(3):
                        greedy_candidates.append((float(cnt) * 10.0 + global_champ_counts[c] * 0.01, c))
                for c, cnt in global_champ_counts.most_common(20):
                    greedy_candidates.append((float(cnt) * 0.01, c))
                greedy_top10 = _rank_unique(greedy_candidates, 10)
                metrics["greedy_single"]["ms"].append((time.perf_counter() - t0) * 1000.0)
                metrics["greedy_single"]["legal"] += sum(1 for c in greedy_top10[:5] if state.is_legal_pick(c)[0])
                metrics["greedy_single"]["total_preds"] += len(greedy_top10[:5])
                metrics["greedy_single"]["r5"].append(_recall_at_k(greedy_top10, actual_champs, 5))
                metrics["greedy_single"]["r10"].append(_recall_at_k(greedy_top10, actual_champs, 10))

                # --- Strategy 3: DraftReserve Fearless Role-Feasibility Lookahead ---
                # Player-conditioned comfort frequencies + gentle role-level smoothing
                # + Hard Fearless legality + flex/bottleneck preservation penalty
                t0 = time.perf_counter()
                dr_candidates: list[tuple[float, str]] = []
                total_global = max(1, sum(global_champ_counts.values()))
                for tid, pids in by_team.items():
                    if len(pids) != 5:
                        continue
                    role_map = _assign_distinct_roles(pids, player_champ_counts)
                    owner_counts: collections.Counter[str] = collections.Counter()
                    player_totals: dict[str, int] = {}
                    for pid in pids:
                        player_totals[pid] = sum(player_champ_counts[pid].values())
                        for c in player_champ_counts[pid]:
                            if c not in consumed:
                                owner_counts[c] += 1

                    # Track remaining comfort depth per player so flex picks that pinch
                    # a low-depth teammate are gently down-weighted.
                    min_owner_depth: dict[str, int] = {}
                    for pid in pids:
                        rem_depth = sum(1 for c in player_champ_counts[pid] if c not in consumed)
                        for c in player_champ_counts[pid]:
                            if c not in consumed:
                                min_owner_depth[c] = min(min_owner_depth.get(c, rem_depth), rem_depth)

                    for pid in pids:
                        role = role_map[pid]
                        p_tot = max(1, player_totals[pid])
                        r_tot = max(1, sum(role_champ_counts[role].values()))
                        # Evaluate player's own observed champions + top role meta champs (smoothed)
                        cands: set[str] = set(player_champ_counts[pid].keys())
                        if player_totals[pid] < 5:
                            cands.update(c for c, _ in role_champ_counts[role].most_common(8))
                        else:
                            cands.update(c for c, _ in role_champ_counts[role].most_common(4))

                        for c in cands:
                            if c in consumed or not state.is_legal_pick(c)[0]:
                                continue
                            p_prob = player_champ_counts[pid][c] / p_tot
                            r_prob = role_champ_counts[role][c] / r_tot
                            g_prob = global_champ_counts[c] / total_global
                            # Shrinkage weight: trust player comfort heavily as n grows
                            alpha = p_tot / (p_tot + 4.0)
                            base = alpha * p_prob + (1.0 - alpha) * (0.75 * r_prob + 0.25 * g_prob)
                            # Log-dampened comfort bonus + flex bottleneck guard
                            comfort_boost = 1.0 + 0.15 * math.log1p(player_champ_counts[pid][c])
                            flex_guard = 0.85 if (owner_counts[c] > 1 and min_owner_depth.get(c, 99) <= 2) else 1.0
                            dr_candidates.append((base * comfort_boost * flex_guard, c))

                dr_top10 = _rank_unique(dr_candidates, 10)
                metrics["draftreserve"]["ms"].append((time.perf_counter() - t0) * 1000.0)
                metrics["draftreserve"]["legal"] += sum(1 for c in dr_top10[:5] if state.is_legal_pick(c)[0])
                metrics["draftreserve"]["total_preds"] += len(dr_top10[:5])
                metrics["draftreserve"]["r5"].append(_recall_at_k(dr_top10, actual_champs, 5))
                metrics["draftreserve"]["r10"].append(_recall_at_k(dr_top10, actual_champs, 10))

                # --- Strict Player-Comfort 5-Role Feasibility & Late-Series Bottleneck Pinch ---
                # Measured on STRICT player-comfort pools (NO backfill) for apples-to-apples comparison
                for roster in strict_rosters.values():
                    n_rosters_with_history += 1
                    base_sol = solve_team_assignments(roster, consumed_champions=consumed, assumed_bans=())
                    if base_sol["feasible"]:
                        baseline_strict_feasible += 1
                    if gn >= 3:
                        n_late_rosters_with_history += 1
                        if _has_bottleneck_pinch(base_sol, threshold=2):
                            baseline_late_pinched += 1

                    for key, top_list in (
                        ("recent_freq", rf_top10),
                        ("greedy_single", greedy_top10),
                        ("draftreserve", dr_top10),
                    ):
                        # Simulate committing the strategy's top-3 picks on top of consumed pool
                        sol = solve_team_assignments(
                            roster,
                            consumed_champions=consumed | set(top_list[:3]),
                            assumed_bans=(),
                        )
                        metrics[key]["strict_feas_total"] += 1
                        if sol["feasible"]:
                            metrics[key]["strict_feas_ok"] += 1
                        if gn >= 3:
                            metrics[key]["late_total"] += 1
                            if _has_bottleneck_pinch(sol, threshold=2):
                                metrics[key]["late_pinch"] += 1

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
        s_feas = (100.0 * m["strict_feas_ok"] / m["strict_feas_total"]) if m["strict_feas_total"] else 0.0
        pinch = (100.0 * m["late_pinch"] / m["late_total"]) if m["late_total"] else 0.0
        med_ms = statistics.median(m["ms"]) if m["ms"] else 0.0
        p95_ms = sorted(m["ms"])[int(0.95 * (len(m["ms"]) - 1))] if m["ms"] else 0.0
        return (
            f"| {label} | {legal_pct:.2f}% | {r5:.2f}% | {r10:.2f}% "
            f"| {s_feas:.2f}% | {pinch:.2f}% | {med_ms:.2f} ms | {p95_ms:.2f} ms |"
        )

    base_feas_pct = (100.0 * baseline_strict_feasible / n_rosters_with_history) if n_rosters_with_history else 0.0
    base_pinch_pct = (100.0 * baseline_late_pinched / n_late_rosters_with_history) if n_late_rosters_with_history else 0.0

    rf_legal = (100.0 * metrics["recent_freq"]["legal"] / metrics["recent_freq"]["total_preds"]) if metrics["recent_freq"]["total_preds"] else 0.0
    gr_legal = (100.0 * metrics["greedy_single"]["legal"] / metrics["greedy_single"]["total_preds"]) if metrics["greedy_single"]["total_preds"] else 0.0
    dr_legal = (100.0 * metrics["draftreserve"]["legal"] / metrics["draftreserve"]["total_preds"]) if metrics["draftreserve"]["total_preds"] else 0.0
    dr_r5 = (100.0 * statistics.mean(metrics["draftreserve"]["r5"])) if metrics["draftreserve"]["r5"] else 0.0
    rf_r5 = (100.0 * statistics.mean(metrics["recent_freq"]["r5"])) if metrics["recent_freq"]["r5"] else 0.0
    gr_r5 = (100.0 * statistics.mean(metrics["greedy_single"]["r5"])) if metrics["greedy_single"]["r5"] else 0.0
    dr_med = statistics.median(metrics["draftreserve"]["ms"]) if metrics["draftreserve"]["ms"] else 0.0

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
        f"- **Strict comfort-pool coverage:** `n_rosters_with_history={n_rosters_with_history:,}` team-games where all 5 players have >= 1 prior observed game (zero global/role backfill); `n_late_rosters_with_history={n_late_rosters_with_history:,}` in Games 3–5.",
        f"- **Entering-game baseline (before new picks):** Strict 5-Role Feasibility = **{base_feas_pct:.2f}%** (`{baseline_strict_feasible}/{n_rosters_with_history}`); Late-Series Bottleneck Pinch Rate (Games 3–5, `<= 2` comfort picks in at least one role) = **{base_pinch_pct:.2f}%** (`{baseline_late_pinched}/{n_late_rosters_with_history}`).",
        "",
        "## Aggregate Benchmark Results (Games 2–5)",
        "",
        "| Strategy | Legal-Move Rate | Recall@5 | Recall@10 | Strict Comfort 5-Role Feasibility | Late-Series Pinch Rate (G3–5) | Median Latency | p95 Latency |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
        _row("Recent-Frequency (Global, Fearless-filtered)", metrics["recent_freq"]),
        _row("Greedy Single-Game (No Fearless filter)", metrics["greedy_single"]),
        _row("**DraftReserve Fearless Lookahead**", metrics["draftreserve"]),
        "",
        "## Key Takeaways & Limitations",
        "",
        f"- **Hard Fearless legality & latency:** DraftReserve achieves **{dr_legal:.2f}%** legal-move rate (matching Fearless-filtered Global Frequency at {rf_legal:.2f}%, vs **{gr_legal:.2f}%** for Greedy Single-Game without lookahead) at **{dr_med:.2f} ms** median latency per game (sub-5ms real-time coaching budget).",
        f"- **Player-conditioned comfort recall:** Conditioning on strictly prior player comfort frequencies with gentle role smoothing yields **{dr_r5:.2f}%** Recall@5 (ceiling `50.00%` for 10 actual picks/game), compared with {rf_r5:.2f}% for Global Recent-Frequency and {gr_r5:.2f}% for Greedy Single-Game.",
        f"- **Strict comfort feasibility & honest limitations:** Without global backfill, **{(100.0 - base_feas_pct):.2f}%** of entering team-games (`n={n_rosters_with_history:,}`) already lack a full 5-role match on prior observed comfort picks alone, and **{base_pinch_pct:.2f}%** of Games 3–5 team-games (`n={n_late_rosters_with_history:,}`) hit a `<= 2` comfort-pick bottleneck. DraftReserve measures deterministic pool feasibility and observational pick recall only — it makes **no causal win-probability claims**.",
        "",
        "## Metric Definitions",
        "",
        "- **Legal-Move Rate:** Share of top-5 recommended champions that are legal under Hard Fearless (not picked in Games 1..k-1).",
        "- **Recall@5 / Recall@10:** Mean fraction of a game's 10 actual picked champions captured in the strategy's top-5 / top-10 ranked recommendations (ceiling for Recall@5 is `50.00%`).",
        "- **Strict Comfort 5-Role Feasibility:** Share of team-game states (all 5 players with prior history, **no backfill**) where the exact bipartite solver (`src/engine/roles.py`) finds a valid 5-player → 5-role → 5-champion assignment after committing the strategy's top-3 picks.",
        "- **Late-Series Pinch Rate (G3–5):** Fraction of Games 3–5 team-games (strict pools, no backfill) where at least one role drops to `<= 2` remaining comfort picks after committing the strategy's top-3 picks.",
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
