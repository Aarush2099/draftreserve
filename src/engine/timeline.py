"""Synthetic post-game snapshots. G5 adds assumed bans, never invented picks."""
from .roles import solve_team_assignments


def snapshot(data, game, consumed, our_bans=(), opp_bans=()):
    def view(roster, bans):
        result = solve_team_assignments(roster, consumed, bans, max_enumerate=1_000_000)
        if not result["reserve_score_exact"]:
            raise ValueError("Timeline exceeds exact count limit")
        return {k: result[k] for k in ("remaining_by_role", "reserve_score", "sample_assignment")}

    return dict(game=game, locked=sorted(consumed), ours=view(data["our_roster"], opp_bans),
                opponent=view(data["opp_roster"], our_bans))


def attach_timeline(data, comparison):
    history = []
    spent = set()
    for game in data["completed_games"]:
        spent.update(game["picks"])
        history.append(snapshot(data, game["game_number"], spent))
    comparison["history"] = history
    for branch in comparison["branches"]:
        locked = spent.union(branch["champions_consumed_now"])
        branch["decision"] = snapshot(data, comparison["decision_game"], locked)
        branch["opp_sample_composition"] = solve_team_assignments(
            data["opp_roster"], locked, branch["game5_our_bans_effective"]
        )["sample_assignment"]
    return comparison
