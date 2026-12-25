"""Role inference and exact 5-role bipartite feasibility solver.

Because GRID LoL payloads contain empty `roles: []` arrays, this module:
  1. Infers player role profiles from historical champion picks using editable
     public champion-role priors (`champion_roles.CHAMPION_ROLE_PRIORS`).
  2. Solves exact 5-player -> 5-distinct-role -> 5-distinct-available-champion
     feasibility for Game 5 after Fearless consumed picks + assumed bans.
  3. Computes per-player **Reserve Depth**, **bottleneck alerts**
     (depth <= 2 = CRITICAL, depth == 3 = WARNING), flex-pick contention, and
     the count of distinct viable 5-man compositions (`reserve_score`).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Mapping

from .champion_roles import CHAMPION_ROLE_PRIORS, ROLES


@dataclass(frozen=True)
class RosterSlot:
    """Normalized representation of a player slot on a 5-player roster."""

    player: str
    allowed_roles: tuple[str, ...]
    champions: tuple[str, ...]


def infer_player_role_profiles(
    player_champion_histories: Mapping[str, Mapping[str, int] | Iterable[str]],
    champion_role_priors: Mapping[str, Mapping[str, float]] | None = None,
) -> dict[str, dict]:
    """Infer `{TOP, JUNGLE, MID, BOT, SUPPORT}` scores per player from champion history.

    Returns a dict keyed by player name containing:
      * `primary_role`: highest-scoring role
      * `role_scores`: normalized probability distribution across all 5 roles
      * `confidence`: share of score held by `primary_role` (0.0–1.0)
      * `sample_size`: total games/picks observed (`n=...`)
      * `unknown_champions`: champions missing from the priors table
      * `champion_counts`: raw champion pick counts
    """
    priors = CHAMPION_ROLE_PRIORS if champion_role_priors is None else champion_role_priors
    profiles: dict[str, dict] = {}

    for player, history in player_champion_histories.items():
        if isinstance(history, Mapping):
            counts = {str(c): int(n) for c, n in history.items() if int(n) > 0}
        else:
            counts = {}
            for c in history:
                name = str(c)
                counts[name] = counts.get(name, 0) + 1

        raw_scores = {r: 0.0 for r in ROLES}
        unknown: list[str] = []
        sample_size = sum(counts.values())

        for champ, n in counts.items():
            weights = priors.get(champ)
            if not weights:
                unknown.append(champ)
                continue
            for role, w in weights.items():
                if role in raw_scores:
                    raw_scores[role] += w * n

        total = sum(raw_scores.values())
        if total > 0:
            norm_scores = {r: round(raw_scores[r] / total, 4) for r in ROLES}
            primary_role = max(ROLES, key=lambda r: (raw_scores[r], -ROLES.index(r)))
            confidence = round(raw_scores[primary_role] / total, 4)
        else:
            norm_scores = {r: 0.0 for r in ROLES}
            primary_role = "UNKNOWN"
            confidence = 0.0

        profiles[player] = {
            "primary_role": primary_role,
            "role_scores": norm_scores,
            "confidence": confidence,
            "sample_size": sample_size,
            "unknown_champions": sorted(unknown),
            "champion_counts": dict(sorted(counts.items())),
        }

    return profiles


def _normalize_roster_slots(
    roster_pools: Mapping[str, object],
    player_roles: Mapping[str, str | Iterable[str]] | None = None,
) -> list[RosterSlot]:
    """Convert flexible caller roster dict formats into 5 normalized `RosterSlot`s.

    Supported formats:
      1. Role-keyed: `{"TOP": ["Gwen", ...], "JUNGLE": [...], ...}`
      2. Player-keyed structured: `{"PlayerA": {"role": "TOP", "champions": [...]}, ...}`
         or `{"PlayerA": {"roles": ["TOP", "MID"], "champions": [...]}, ...}`
      3. Player-keyed list: `{"PlayerA": ["Gwen", ...], ...}` (uses `player_roles`
         or infers role priors automatically)
    """
    keys = list(roster_pools.keys())
    if all(k in ROLES for k in keys):
        return [
            RosterSlot(
                player=role,
                allowed_roles=(role,),
                champions=tuple(sorted(set(roster_pools[role]))),  # type: ignore[arg-type]
            )
            for role in ROLES
            if role in roster_pools
        ]

    # Player-keyed formats
    needs_inference: dict[str, list[str]] = {}
    slots: list[RosterSlot] = []

    for player, entry in roster_pools.items():
        if isinstance(entry, Mapping):
            champs = list(entry.get("champions", ()))
            if "roles" in entry and entry["roles"]:
                allowed = tuple(str(r).upper() for r in entry["roles"])
            elif "role" in entry and entry["role"]:
                allowed = (str(entry["role"]).upper(),)
            else:
                allowed = ()
        else:
            champs = list(entry)  # type: ignore[arg-type]
            allowed = ()

        if not allowed and player_roles and player in player_roles:
            pr = player_roles[player]
            allowed = (pr.upper(),) if isinstance(pr, str) else tuple(r.upper() for r in pr)

        if not allowed:
            needs_inference[player] = champs

        slots.append(
            RosterSlot(
                player=player,
                allowed_roles=allowed,
                champions=tuple(sorted(set(champs))),
            )
        )

    if needs_inference:
        inferred = infer_player_role_profiles(needs_inference)
        resolved: list[RosterSlot] = []
        for s in slots:
            if s.allowed_roles:
                resolved.append(s)
            else:
                pr = inferred[s.player]["primary_role"]
                allowed = (pr,) if pr in ROLES else ROLES
                resolved.append(
                    RosterSlot(player=s.player, allowed_roles=allowed, champions=s.champions)
                )
        slots = resolved

    return slots


def _max_bipartite_matching(adj: list[list[str]]) -> dict[int, str]:
    """Kuhn's augmenting-path exact maximum bipartite matching."""
    match_champ_to_slot: dict[str, int] = {}

    def dfs(slot_idx: int, visited: set[str]) -> bool:
        for champ in adj[slot_idx]:
            if champ in visited:
                continue
            visited.add(champ)
            if champ not in match_champ_to_slot or dfs(match_champ_to_slot[champ], visited):
                match_champ_to_slot[champ] = slot_idx
                return True
        return False

    for i in range(len(adj)):
        dfs(i, set())

    return {slot_idx: champ for champ, slot_idx in match_champ_to_slot.items()}


def _count_valid_champion_assignments(
    adj: list[list[str]],
    max_enumerate: int,
) -> tuple[int, bool]:
    """Count distinct injective assignments (5 players -> 5 distinct champions).

    Uses MRV (minimum remaining values) ordering for speed and returns
    `(count, is_exact)` where `is_exact` is False if capped at `max_enumerate`.
    """
    n = len(adj)
    if any(len(options) == 0 for options in adj):
        return 0, True

    # Sort slot indices by fewest candidates first for fast pruning
    order = sorted(range(n), key=lambda i: (len(adj[i]), i))
    ordered_adj = [adj[i] for i in order]

    count = 0
    capped = False
    used: set[str] = set()

    def backtrack(idx: int) -> None:
        nonlocal count, capped
        if capped:
            return
        if idx == n:
            count += 1
            if count >= max_enumerate:
                capped = True
            return
        for champ in ordered_adj[idx]:
            if champ in used:
                continue
            used.add(champ)
            backtrack(idx + 1)
            used.remove(champ)
            if capped:
                return

    backtrack(0)
    return count, not capped


def _enumerate_role_bijections(slots: list[RosterSlot]) -> list[tuple[str, ...]]:
    """Return all valid bijections mapping each RosterSlot to a distinct role in ROLES."""
    n = len(slots)
    if n != len(ROLES):
        return []
    order = sorted(range(n), key=lambda i: (len(slots[i].allowed_roles), i))
    results: list[tuple[str, ...]] = []
    assigned = [""] * n
    used_roles: set[str] = set()

    def backtrack(idx: int) -> None:
        if idx == n:
            results.append(tuple(assigned))
            return
        si = order[idx]
        for role in slots[si].allowed_roles:
            if role in used_roles or role not in ROLES:
                continue
            used_roles.add(role)
            assigned[si] = role
            backtrack(idx + 1)
            used_roles.remove(role)

    backtrack(0)
    return results


def _severity_for_depth(depth: int) -> str:
    if depth <= 2:
        return "CRITICAL"
    if depth == 3:
        return "WARNING"
    return "OK"


def solve_team_assignments(
    roster_pools: Mapping[str, object],
    consumed_champions: Iterable[str],
    assumed_bans: Iterable[str] = (),
    player_roles: Mapping[str, str | Iterable[str]] | None = None,
    max_enumerate: int = 10000,
) -> dict:
    """Exact 5-player -> 5-role -> 5-available-champion feasibility solver.

    Parameters
    ----------
    roster_pools:
        Role-keyed (`{"TOP": [...]}`) or player-keyed
        (`{"Player": {"role": "TOP", "champions": [...]}}` or `{"Player": [...]}`).
    consumed_champions:
        Champions already locked by Hard Fearless (picked in prior games / this branch).
    assumed_bans:
        Assumed opponent bans targeting this team in Game 5.
    player_roles:
        Optional explicit role overrides when `roster_pools` lists champions only.
    max_enumerate:
        Safety cap for exact composition counting (`reserve_score`).
    """
    blocked = set(consumed_champions) | set(assumed_bans)
    slots = _normalize_roster_slots(roster_pools, player_roles=player_roles)
    role_bijections = _enumerate_role_bijections(slots)

    # Available champions per slot after removing consumed picks + assumed bans
    slot_available = [
        [c for c in s.champions if c not in blocked]
        for s in slots
    ]

    # Exact bipartite matching check on champion assignments
    matching = _max_bipartite_matching(slot_available)
    champions_feasible = len(matching) == len(slots) and len(slots) == len(ROLES)
    roles_feasible = len(role_bijections) > 0
    feasible = roles_feasible and champions_feasible

    # Count viable 5-role compositions (sum across valid role bijections)
    reserve_score = 0
    reserve_score_exact = True
    if feasible:
        for _ in role_bijections:
            remaining_cap = max_enumerate - reserve_score
            if remaining_cap <= 0:
                reserve_score_exact = False
                break
            c, is_exact = _count_valid_champion_assignments(slot_available, remaining_cap)
            reserve_score += c
            if not is_exact:
                reserve_score_exact = False
                break

    # Pick a canonical witness role mapping & sample valid composition
    witness_roles = role_bijections[0] if role_bijections else tuple(
        s.allowed_roles[0] if s.allowed_roles else "UNKNOWN" for s in slots
    )
    sample_assignment: dict[str, dict[str, str]] = {}
    if feasible:
        for si, role in enumerate(witness_roles):
            sample_assignment[role] = {
                "player": slots[si].player,
                "champion": matching[si],
            }

    # Flex overlap detection: champions remaining in 2+ players' pools
    champ_owners: dict[str, list[str]] = {}
    for si, avail in enumerate(slot_available):
        role = witness_roles[si]
        for c in avail:
            champ_owners.setdefault(c, []).append(role)
    flex_overlap = {
        c: sorted(owners) for c, owners in sorted(champ_owners.items()) if len(owners) > 1
    }

    # Per-role remaining pools, reserve depth, and bottleneck alerts
    remaining_by_role: dict[str, list[str]] = {}
    reserve_depth_by_role: dict[str, int] = {}
    bottleneck_alerts: list[dict] = []
    banned_set = set(assumed_bans)

    # Order output in canonical ROLES order when possible
    role_entries = sorted(
        zip(witness_roles, slots, slot_available),
        key=lambda item: ROLES.index(item[0]) if item[0] in ROLES else 99,
    )
    for role, slot, avail in role_entries:
        depth = len(avail)
        remaining_by_role[role] = list(avail)
        reserve_depth_by_role[role] = depth
        severity = _severity_for_depth(depth)
        if severity in ("CRITICAL", "WARNING"):
            removed_by_bans = sorted(set(slot.champions) & banned_set - set(consumed_champions))
            ban_note = (
                f" if opponent bans {'/'.join(removed_by_bans)}" if removed_by_bans else ""
            )
            if depth == 0:
                msg = f"{role} ({slot.player}) drops to 0 playable comfort picks{ban_note} — Game 5 infeasible"
            else:
                picks_preview = ", ".join(avail)
                msg = (
                    f"{role} ({slot.player}) drops to {depth} playable comfort "
                    f"pick{'s' if depth != 1 else ''} ({picks_preview}){ban_note}"
                )
            bottleneck_alerts.append(
                {
                    "role": role,
                    "player": slot.player,
                    "reserve_depth": depth,
                    "severity": severity,
                    "remaining_champions": list(avail),
                    "message": msg,
                }
            )

    if not feasible and not any(a["reserve_depth"] == 0 for a in bottleneck_alerts):
        # Bipartite contention failure (e.g., two roles share only 1 remaining champion!)
        reason = (
            "No valid 5-player -> 5-distinct-role bijection exists"
            if not roles_feasible
            else "Bipartite pool exhaustion: shared flex champions cannot cover all 5 distinct roles simultaneously"
        )
        bottleneck_alerts.append(
            {
                "role": "TEAM",
                "player": "ROSTER",
                "reserve_depth": 0,
                "severity": "CRITICAL",
                "remaining_champions": [],
                "message": reason,
            }
        )

    return {
        "feasible": feasible,
        "reserve_score": reserve_score,
        "reserve_score_exact": reserve_score_exact,
        "remaining_by_role": remaining_by_role,
        "reserve_depth_by_role": reserve_depth_by_role,
        "bottleneck_alerts": bottleneck_alerts,
        "flex_overlap_champions": flex_overlap,
        "sample_assignment": sample_assignment,
        "blocked_count": len(blocked),
    }
