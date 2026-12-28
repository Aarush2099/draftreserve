"""Exact Game 5 in-game ban search for the synthetic preparation desk."""
from itertools import combinations, product
from time import perf_counter
from .roles import solve_team_assignments


def find_counter_pinch_bans(series_state, opp_roster, branch_picks, max_bans=3,
                            *, fixed_bans=(), unavailable=()):
    """Rank additional bans. Each bit represents one legal distinct assignment."""
    start = perf_counter()
    if type(max_bans) is not int or max_bans not in (1, 2, 3):
        raise ValueError("Choose a ban budget from one to three")
    blocked = series_state.consumed_including_current() | set(branch_picks)
    fixed = set(fixed_bans) - blocked
    limit = min(max_bans, 5 - len(fixed))
    base = solve_team_assignments(opp_roster, blocked, fixed)
    if not base["reserve_score_exact"]:
        raise ValueError("Roster exceeds exact search limit")
    pools = base["remaining_by_role"]
    before = base["reserve_score"]
    masks = {c: 0 for pool in pools.values() for c in pool}
    count = 0
    if before:
        for lineup in product(*pools.values()):
            if len(set(lineup)) != 5:
                continue
            bit = 1 << count
            for c in lineup:
                masks[c] |= bit
            count += 1
    # A multi-role roster has a constant number of role bijections per lineup.
    multiplier = before // count if count else 1
    candidates = sorted(masks.keys() - set(unavailable))
    role_masks = [sum(1 << i for i, pool in enumerate(pools.values()) if c in pool)
                  for c in candidates]
    depths = list(map(len, pools.values()))
    hits = [masks[c] for c in candidates]
    minimum = None if before else 0
    ranked = []
    by_size = {}

    def describe(row):
        after, _, size, picks = row
        bans = [candidates[i] for i in picks]
        targets = {r: len(set(pool) - set(bans)) for r, pool in pools.items()
                   if set(pool).intersection(bans)}
        return dict(bans=bans, before=before, after=after, damage=before-after,
                    opp_feasible=bool(after), targeted_depth=targets, size=size)

    for size in range(1, limit + 1):
        if not before:
            break
        best = []
        for picks in combinations(range(len(candidates)), size):
            removed = 0
            affected = []
            for i in picks:
                removed |= hits[i]
                affected.append(role_masks[i])
            after = before - removed.bit_count() * multiplier
            if not after and minimum is None:
                minimum = size
            if len(best) == 3 and after > best[-1][0]:
                continue
            critical = sum(depth - sum(bool(mask & (1 << j)) for mask in affected) <= 2
                           for j, depth in enumerate(depths))
            best.append((after, -critical, size, picks))
            best.sort()
            del best[3:]
        by_size[size] = [describe(row) for row in best]
        if size >= 2 or limit == 1:
            ranked.extend(best)
    return dict(before=before, fixed_bans=sorted(fixed), minimum_collapse=minimum,
                packages=[describe(row) for row in sorted(ranked)[:3]], by_size=by_size,
                elapsed_ms=round((perf_counter()-start)*1000, 3))
