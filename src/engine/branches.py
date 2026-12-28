"""Game 5 Branch Comparison & printable Coach Card exporter.

Compares candidate mid-series draft branches (e.g., Game 3 or Game 4 pick/ban
plans) by simulating Hard Fearless champion consumption forward into Game 5 and
scoring both rosters with the exact 5-role bipartite feasibility solver.

Scientific integrity rule:
  * NEVER fabricates causal win probabilities from observational draft data.
  * Reports deterministic pool depth, viable 5-role composition counts
    (`reserve_score`), bottleneck alerts, and explicit sample size / provenance.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Iterable, Mapping

from .fearless import FearlessSeriesState
from .roles import solve_team_assignments


def compare_draft_branches(
    series_state: FearlessSeriesState,
    our_roster: Mapping[str, object],
    opp_roster: Mapping[str, object],
    candidate_branches: Iterable[Mapping[str, object]],
    opp_ban_assumptions: Iterable[str] = (),
    our_g5_ban_assumptions: Iterable[str] = (),
    provenance: str = "synthetic_fixture",
    sample_size: int | None = None,
    our_team_name: str | None = None,
    opp_team_name: str | None = None,
) -> dict:
    """Simulate candidate draft branches forward into Game 5 and rank deterministically.

    Parameters
    ----------
    series_state:
        Current `FearlessSeriesState` at the decision point (never mutated).
    our_roster, opp_roster:
        5-player rosters accepted by `solve_team_assignments`.
    candidate_branches:
        List of branch dicts with keys:
          * `branch_id` (required str)
          * `label` (optional str)
          * `our_picks` (list[str]) — champions we plan to pick in the current game
          * `opp_picks` (optional list[str]) — assumed opponent picks in the current game
          * `planned_bans` (optional list[str]) — current-game bans (do NOT lock future games)
          * `game5_opp_bans` (optional list[str]) — override `opp_ban_assumptions`
          * `game5_our_bans` (optional list[str]) — override `our_g5_ban_assumptions`
    opp_ban_assumptions:
        Assumed Game 5 bans targeting `our_roster`.
    our_g5_ban_assumptions:
        Assumed Game 5 bans targeting `opp_roster`.
    provenance:
        `"synthetic_fixture"` or ISO UTC cutoff string (e.g., `"historical_cutoff_utc:2025-06-13T08:00:00Z"`).
    sample_size:
        Optional explicit sample size (`n=...`) for historical/synthetic metadata.
    """
    our_name = our_team_name or series_state.teams[0]
    opp_name = opp_team_name or series_state.teams[1]
    default_opp_bans = list(opp_ban_assumptions)
    default_our_g5_bans = list(our_g5_ban_assumptions)

    results: list[dict] = []

    for branch in candidate_branches:
        branch_id = str(branch["branch_id"])
        label = str(branch.get("label") or branch_id)
        our_picks = list(branch.get("our_picks", ()))  # type: ignore[arg-type]
        opp_picks = list(branch.get("opp_picks", ()))  # type: ignore[arg-type]
        planned_bans = list(branch.get("planned_bans", ()))  # type: ignore[arg-type]
        g5_opp_bans = list(branch.get("game5_opp_bans", default_opp_bans))  # type: ignore[arg-type]
        g5_our_bans = list(branch.get("game5_our_bans", default_our_g5_bans))  # type: ignore[arg-type]

        sim = series_state.clone()
        legality_errors: list[str] = []

        for ban in planned_bans:
            try:
                sim.apply_action("ban", our_name, ban)
            except ValueError as exc:
                legality_errors.append(str(exc))
        for pick in our_picks:
            try:
                sim.apply_action("pick", our_name, pick)
            except ValueError as exc:
                legality_errors.append(str(exc))
        for pick in opp_picks:
            try:
                sim.apply_action("pick", opp_name, pick)
            except ValueError as exc:
                legality_errors.append(str(exc))

        consumed_now = sorted(set(our_picks) | set(opp_picks))
        total_consumed_g5_set = sim.consumed_including_current()
        total_consumed_g5 = sorted(total_consumed_g5_set)

        # Under Hard Fearless, champions already consumed in Games 1..k or picked
        # in this candidate branch cannot be legally banned again in Game 5.
        redundant_opp_bans = sorted({b for b in g5_opp_bans if b in total_consumed_g5_set})
        effective_opp_bans = [b for b in g5_opp_bans if b not in total_consumed_g5_set]
        redundant_our_g5_bans = sorted({b for b in g5_our_bans if b in total_consumed_g5_set})
        effective_our_g5_bans = [b for b in g5_our_bans if b not in total_consumed_g5_set]

        our_eval = solve_team_assignments(
            our_roster,
            consumed_champions=total_consumed_g5,
            assumed_bans=effective_opp_bans,
        )
        opp_eval = solve_team_assignments(
            opp_roster,
            consumed_champions=total_consumed_g5,
            assumed_bans=effective_our_g5_bans,
        )

        our_score = int(our_eval["reserve_score"])
        opp_score = int(opp_eval["reserve_score"])
        reserve_delta = our_score - opp_score

        critical_count = sum(1 for a in our_eval["bottleneck_alerts"] if a["severity"] == "CRITICAL")
        warning_count = sum(1 for a in our_eval["bottleneck_alerts"] if a["severity"] == "WARNING")

        results.append(
            {
                "branch_id": branch_id,
                "label": label,
                "branch_legal": len(legality_errors) == 0,
                "legality_errors": legality_errors,
                "our_picks": our_picks,
                "opp_picks": opp_picks,
                "planned_bans": planned_bans,
                "champions_consumed_now": consumed_now,
                "total_consumed_entering_game5": len(total_consumed_g5),
                "game5_opp_bans_assumed": g5_opp_bans,
                "game5_opp_bans_effective": effective_opp_bans,
                "game5_our_bans_assumed": g5_our_bans,
                "game5_our_bans_effective": effective_our_g5_bans,
                "redundant_bans_ignored": redundant_opp_bans,
                "redundant_our_g5_bans_ignored": redundant_our_g5_bans,
                "game5_feasible": bool(our_eval["feasible"]),
                "opp_game5_feasible": bool(opp_eval["feasible"]),
                "our_reserve_score": our_score,
                "our_reserve_score_exact": bool(our_eval["reserve_score_exact"]),
                "opp_reserve_score": opp_score,
                "opp_reserve_score_exact": bool(opp_eval["reserve_score_exact"]),
                "reserve_delta": reserve_delta,
                "our_remaining_by_role": our_eval["remaining_by_role"],
                "opp_remaining_by_role": opp_eval["remaining_by_role"],
                "our_reserve_depth_by_role": our_eval["reserve_depth_by_role"],
                "opp_reserve_depth_by_role": opp_eval["reserve_depth_by_role"],
                "bottleneck_alerts": our_eval["bottleneck_alerts"],
                "opp_bottleneck_alerts": opp_eval["bottleneck_alerts"],
                "flex_overlap_champions": our_eval["flex_overlap_champions"],
                "sample_composition": our_eval["sample_assignment"],
                "critical_alert_count": critical_count,
                "warning_alert_count": warning_count,
                "provenance": provenance,
                "sample_size": sample_size,
            }
        )

    # Deterministic ranking:
    # 1. Legal branch first
    # 2. Game 5 feasible for our roster first
    # 3. Higher reserve_delta (our_score - opp_score)
    # 4. Higher our_reserve_score
    # 5. Fewer CRITICAL alerts, then fewer WARNING alerts
    # 6. Alphabetical branch_id tiebreak
    ranked = sorted(
        results,
        key=lambda r: (
            -int(r["branch_legal"]),
            -int(r["game5_feasible"]),
            -r["reserve_delta"],
            -r["our_reserve_score"],
            r["critical_alert_count"],
            r["warning_alert_count"],
            r["branch_id"],
        ),
    )
    for rank_idx, item in enumerate(ranked, start=1):
        item["rank"] = rank_idx

    return {
        "series_id": series_state.series_id,
        "mode": series_state.mode,
        "decision_game": series_state.current_game_number,
        "our_team": our_name,
        "opp_team": opp_name,
        "completed_games_count": len(series_state.completed_games),
        "consumed_before_branch": len(series_state.globally_consumed),
        "opp_ban_assumptions": default_opp_bans,
        "our_g5_ban_assumptions": default_our_g5_bans,
        "provenance": provenance,
        "sample_size": sample_size,
        "recommended_branch_id": ranked[0]["branch_id"] if ranked else None,
        "branches": ranked,
    }


def export_coach_card_markdown(comparison: Mapping[str, object]) -> str:
    """Render a crisp, printable 1-page offline Coach Card in Markdown."""
    branches = list(comparison.get("branches", ()))  # type: ignore[arg-type]
    rec_id = comparison.get("recommended_branch_id")
    provenance = comparison.get("provenance", "synthetic_fixture")
    sample_size = comparison.get("sample_size")
    n_label = f"n={sample_size}" if sample_size is not None else "n=unspecified"
    opp_bans = ", ".join(comparison.get("opp_ban_assumptions", ())) or "None"  # type: ignore[arg-type]

    lines: list[str] = [
        f"# Pinch Coach Card — {comparison.get('our_team')} vs {comparison.get('opp_team')}",
        "",
        f"- **Series:** `{comparison.get('series_id')}` | **Mode:** `{comparison.get('mode')}` (Hard Fearless, both teams)",
        f"- **Decision Point:** Game {comparison.get('decision_game')} (after {comparison.get('completed_games_count')} completed games, {comparison.get('consumed_before_branch')} champions globally locked)",
        f"- **Assumed Game 5 Opponent Bans:** {opp_bans}",
        f"- **Provenance:** `{provenance}` ({n_label}) — *No causal win probabilities are claimed; metrics reflect exact legal pool depth & viable 5-role compositions.*",
        "",
        "## Branch Comparison (Ranked)",
        "",
        "| Rank | Branch | Legal | G5 Feasible | Our Reserve | Opp Reserve | Delta | Alerts |",
        "|---:|---|:---:|:---:|---:|---:|---:|---|",
    ]

    for b in branches:
        legal_txt = "YES" if b["branch_legal"] else "NO"
        feas_txt = "YES" if b["game5_feasible"] else "NO"
        our_s = f"{b['our_reserve_score']}{'' if b['our_reserve_score_exact'] else '+'}"
        opp_s = f"{b['opp_reserve_score']}{'' if b['opp_reserve_score_exact'] else '+'}"
        delta = b["reserve_delta"]
        delta_s = f"+{delta}" if delta > 0 else str(delta)
        alerts_s = f"{b['critical_alert_count']} CRIT / {b['warning_alert_count']} WARN"
        mark = " ★" if b["branch_id"] == rec_id else ""
        lines.append(
            f"| {b['rank']} | **{b['branch_id']}{mark}** ({b['label']}) | {legal_txt} | {feas_txt} | {our_s} | {opp_s} | {delta_s} | {alerts_s} |"
        )

    if branches:
        top = branches[0]
        lines.extend(
            [
                "",
                f"## Recommended Plan: {top['branch_id']} — {top['label']}",
                "",
                f"- **Planned Picks ({comparison.get('our_team')}):** {', '.join(top['our_picks']) or 'None'}",
                f"- **Assumed Opponent Picks:** {', '.join(top['opp_picks']) or 'None'}",
                f"- **Total Champions Locked Entering Game 5:** {top['total_consumed_entering_game5']}",
                "",
                "### Remaining Game 5 Comfort Pools (After Assumed Bans)",
                "",
                "| Role | Depth | Remaining Playable Champions |",
                "|---|---:|---|",
            ]
        )
        for role, champs in top["our_remaining_by_role"].items():
            depth = top["our_reserve_depth_by_role"][role]
            pool_txt = ", ".join(champs) if champs else "*(NONE — EXHAUSTED)*"
            lines.append(f"| {role} | {depth} | {pool_txt} |")

        witness = ", ".join(f"{role} / {slot['champion']}"
                            for role, slot in top["sample_composition"].items())
        lines.extend(["", f"**Assignment witness** · {witness or 'No legal matching'}"])
        if top["flex_overlap_champions"]:
            flex_parts = [
                f"`{c}` ({'/'.join(roles)})"
                for c, roles in top["flex_overlap_champions"].items()
            ]
            lines.extend(["", f"- **Shared Flex Champions Still Live:** {', '.join(flex_parts)}"])

    lines.extend(["", "## Bottleneck Alerts by Branch", ""])
    for b in branches:
        lines.append(f"### {b['branch_id']} — {b['label']}")
        if b["legality_errors"]:
            for err in b["legality_errors"]:
                lines.append(f"- **[ILLEGAL]** {err}")
        redundant = b.get("redundant_bans_ignored") or []
        if redundant:
            lines.append(
                f"- **[INFO]** Ignored redundant Game 5 opponent ban(s) already consumed under Hard Fearless: {', '.join(redundant)}"
            )
        redundant_our = b.get("redundant_our_g5_bans_ignored") or []
        if redundant_our:
            lines.append(
                f"- **[INFO]** Ignored redundant Game 5 target ban(s) already consumed under Hard Fearless: {', '.join(redundant_our)}"
            )
        if b["bottleneck_alerts"]:
            for alert in b["bottleneck_alerts"]:
                lines.append(f"- **[{alert['severity']}]** {alert['message']}")
        elif b["branch_legal"]:
            lines.append("- No CRITICAL or WARNING bottlenecks (all roles have >= 4 comfort picks).")
        lines.append("")

    lines.append("---")
    lines.append("*Generated offline by Pinch (`src/engine/branches.py`). Verify final bans against tournament patch notes.*")
    return "\n".join(lines).strip() + "\n"


def export_coach_card_json(comparison: Mapping[str, object]) -> str:
    """Serialize branch comparison as formatted JSON."""
    return json.dumps(comparison, indent=2, ensure_ascii=False) + "\n"


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    default_fixture = Path(__file__).resolve().parent.parent.parent / "fixtures" / "synthetic_rosters_01.json"
    fixture_path = Path(argv[0]) if argv else default_fixture
    with fixture_path.open("r", encoding="utf-8") as f:
        data = json.load(f)

    state = FearlessSeriesState.from_completed_games(
        series_id=data["series_id"],
        games=data["completed_games"],
        teams=(data["our_team"], data["opp_team"]),
    )
    comparison = compare_draft_branches(
        series_state=state,
        our_roster=data["our_roster"],
        opp_roster=data["opp_roster"],
        candidate_branches=data["candidate_branches"],
        opp_ban_assumptions=data.get("opp_ban_assumptions", ()),
        our_g5_ban_assumptions=data.get("our_g5_ban_assumptions", ()),
        provenance="synthetic_fixture",
        sample_size=data.get("sample_size", len(data["completed_games"])),
        our_team_name=data["our_team"],
        opp_team_name=data["opp_team"],
    )
    print(export_coach_card_markdown(comparison))
    return 0


if __name__ == "__main__":
    sys.exit(main())
