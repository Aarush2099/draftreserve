"""Deterministic Hard Fearless Draft (both teams) best-of-5 rules engine.

Enforces standard LoL draft legality within a game plus Hard Fearless carryover
across games: any champion picked in Games 1..k by either team cannot be picked
again in Game k+1..5. Prior bans do NOT carry over (only prior picks do).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable


@dataclass(frozen=True)
class DraftAction:
    """Single pick or ban action within a game draft."""

    action_type: str  # "ban" or "pick"
    team: str
    champion: str
    role: str | None = None
    player: str | None = None

    def to_dict(self) -> dict:
        return {
            "action_type": self.action_type,
            "team": self.team,
            "champion": self.champion,
            "role": self.role,
            "player": self.player,
        }


@dataclass
class CompletedGame:
    """Snapshot of a finished game in a Fearless Draft series."""

    game_number: int
    picks: list[str]
    bans: list[str] = field(default_factory=list)
    winner: str | None = None
    team_picks: dict[str, list[str]] = field(default_factory=dict)
    team_bans: dict[str, list[str]] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "game_number": self.game_number,
            "picks": list(self.picks),
            "bans": list(self.bans),
            "winner": self.winner,
            "team_picks": {t: list(p) for t, p in self.team_picks.items()},
            "team_bans": {t: list(b) for t, b in self.team_bans.items()},
        }


class FearlessSeriesState:
    """Tracks Hard Fearless Draft state across a best-of-5 series.

    In Hard Fearless (both teams):
      * Within a single game: no duplicate bans, no duplicate picks, no overlap
        between picks and bans, max 10 bans and max 10 picks per game.
      * Across games: champions **picked** in Games 1..k are globally consumed
        and cannot be picked by either team in Games k+1..max_games.
      * Champions merely **banned** in earlier games remain legal to pick or ban
        in subsequent games (unless picked in a prior game).
    """

    def __init__(
        self,
        series_id: str = "series",
        teams: tuple[str, str] = ("Team Alpha", "Team Bravo"),
        max_games: int = 5,
        mode: str = "hard_fearless",
        completed_games: list[CompletedGame] | None = None,
    ) -> None:
        if mode != "hard_fearless":
            raise ValueError(f"Unsupported Fearless mode: {mode!r} (expected 'hard_fearless')")
        self.series_id = series_id
        self.teams = teams
        self.max_games = max_games
        self.mode = mode
        self.completed_games: list[CompletedGame] = []
        self.globally_consumed: set[str] = set()

        # Current in-progress game draft state
        self.current_game_number: int = 1
        self.current_picks: list[str] = []
        self.current_bans: list[str] = []
        self.current_team_picks: dict[str, list[str]] = {}
        self.current_team_bans: dict[str, list[str]] = {}
        self.current_actions: list[DraftAction] = []

        if completed_games:
            for g in sorted(completed_games, key=lambda x: x.game_number):
                self._register_completed_game(g)

    def _register_completed_game(self, game: CompletedGame) -> None:
        if len(set(game.picks)) != len(game.picks):
            raise ValueError(f"Game {game.game_number}: duplicate picks in completed game")
        overlap = set(game.picks) & self.globally_consumed
        if overlap:
            raise ValueError(
                f"Game {game.game_number}: Hard Fearless violation on already-consumed champion(s): {sorted(overlap)}"
            )
        self.completed_games.append(
            CompletedGame(
                game_number=game.game_number,
                picks=list(game.picks),
                bans=list(game.bans),
                winner=game.winner,
                team_picks={t: list(p) for t, p in game.team_picks.items()},
                team_bans={t: list(b) for t, b in game.team_bans.items()},
            )
        )
        self.globally_consumed.update(game.picks)
        self.current_game_number = game.game_number + 1

    @classmethod
    def from_completed_games(
        cls,
        series_id: str,
        games: Iterable[dict],
        teams: tuple[str, str] = ("Team Alpha", "Team Bravo"),
        max_games: int = 5,
    ) -> "FearlessSeriesState":
        completed = [
            CompletedGame(
                game_number=int(g["game_number"]),
                picks=list(g.get("picks", [])),
                bans=list(g.get("bans", [])),
                winner=g.get("winner"),
                team_picks={t: list(p) for t, p in g.get("team_picks", {}).items()},
                team_bans={t: list(b) for t, b in g.get("team_bans", {}).items()},
            )
            for g in games
        ]
        return cls(
            series_id=series_id,
            teams=teams,
            max_games=max_games,
            completed_games=completed,
        )

    def clone(self) -> "FearlessSeriesState":
        """Return an independent deep copy for forward branch simulation."""
        copy = FearlessSeriesState(
            series_id=self.series_id,
            teams=self.teams,
            max_games=self.max_games,
            mode=self.mode,
            completed_games=self.completed_games,
        )
        copy.current_game_number = self.current_game_number
        copy.current_picks = list(self.current_picks)
        copy.current_bans = list(self.current_bans)
        copy.current_team_picks = {t: list(p) for t, p in self.current_team_picks.items()}
        copy.current_team_bans = {t: list(b) for t, b in self.current_team_bans.items()}
        copy.current_actions = list(self.current_actions)
        return copy

    def consumed_including_current(self) -> set[str]:
        """All champions picked in completed games plus the current in-progress game."""
        return self.globally_consumed | set(self.current_picks)

    def is_legal_ban(self, champion: str) -> tuple[bool, str]:
        """Check whether `champion` may legally be banned in the current game."""
        if not champion or not champion.strip():
            return False, "Champion name must be non-empty"
        if self.current_game_number > self.max_games:
            return False, f"Series already reached max_games ({self.max_games})"
        if len(self.current_bans) >= 10:
            return False, "Current game already has 10 bans"
        if champion in self.current_bans:
            return False, f"{champion} is already banned in Game {self.current_game_number}"
        if champion in self.current_picks:
            return False, f"{champion} is already picked in Game {self.current_game_number}"
        return True, "ok"

    def is_legal_pick(self, champion: str) -> tuple[bool, str]:
        """Check whether `champion` may legally be picked in the current game."""
        if not champion or not champion.strip():
            return False, "Champion name must be non-empty"
        if self.current_game_number > self.max_games:
            return False, f"Series already reached max_games ({self.max_games})"
        if len(self.current_picks) >= 10:
            return False, "Current game already has 10 picks"
        if champion in self.globally_consumed:
            return (
                False,
                f"{champion} is Fearless-locked (picked in a prior game)",
            )
        if champion in self.current_bans:
            return False, f"{champion} is banned in Game {self.current_game_number}"
        if champion in self.current_picks:
            return False, f"{champion} is already picked in Game {self.current_game_number}"
        return True, "ok"

    def apply_action(
        self,
        action_type: str,
        team: str,
        champion: str,
        role: str | None = None,
        player: str | None = None,
    ) -> DraftAction:
        """Validate and apply a ban or pick action to the current game."""
        normalized = action_type.strip().lower()
        if normalized == "ban":
            legal, reason = self.is_legal_ban(champion)
            if not legal:
                raise ValueError(f"Illegal ban ({champion}): {reason}")
            self.current_bans.append(champion)
            self.current_team_bans.setdefault(team, []).append(champion)
        elif normalized == "pick":
            legal, reason = self.is_legal_pick(champion)
            if not legal:
                raise ValueError(f"Illegal pick ({champion}): {reason}")
            self.current_picks.append(champion)
            self.current_team_picks.setdefault(team, []).append(champion)
        else:
            raise ValueError(f"Invalid action_type: {action_type!r} (expected 'ban' or 'pick')")

        action = DraftAction(
            action_type=normalized,
            team=team,
            champion=champion,
            role=role,
            player=player,
        )
        self.current_actions.append(action)
        return action

    def complete_current_game(self, winner: str | None = None) -> CompletedGame:
        """Finalize the current game, locking its picks into the Fearless pool."""
        if not self.current_picks and not self.current_bans:
            raise ValueError("Cannot complete an empty game with no picks or bans")
        game = CompletedGame(
            game_number=self.current_game_number,
            picks=list(self.current_picks),
            bans=list(self.current_bans),
            winner=winner,
            team_picks={t: list(p) for t, p in self.current_team_picks.items()},
            team_bans={t: list(b) for t, b in self.current_team_bans.items()},
        )
        self.completed_games.append(game)
        self.globally_consumed.update(game.picks)

        self.current_game_number += 1
        self.current_picks = []
        self.current_bans = []
        self.current_team_picks = {}
        self.current_team_bans = {}
        self.current_actions = []
        return game

    def remaining_pool(
        self,
        candidate_pool: Iterable[str],
        excluded_bans: Iterable[str] = (),
        include_current_game_bans: bool = True,
    ) -> list[str]:
        """Return sorted champions from `candidate_pool` legal to pick right now."""
        blocked = self.consumed_including_current() | set(excluded_bans)
        if include_current_game_bans:
            blocked |= set(self.current_bans)
        return sorted({c for c in candidate_pool if c not in blocked})

    def remaining_pool_by_key(
        self,
        pools: dict[str, Iterable[str]],
        excluded_bans: Iterable[str] = (),
        include_current_game_bans: bool = True,
    ) -> dict[str, list[str]]:
        """Return exact remaining legal champion pool per role or player key."""
        return {
            key: self.remaining_pool(
                pool,
                excluded_bans=excluded_bans,
                include_current_game_bans=include_current_game_bans,
            )
            for key, pool in pools.items()
        }

    def to_dict(self) -> dict:
        return {
            "series_id": self.series_id,
            "mode": self.mode,
            "teams": list(self.teams),
            "max_games": self.max_games,
            "completed_games": [g.to_dict() for g in self.completed_games],
            "globally_consumed": sorted(self.globally_consumed),
            "current_game_number": self.current_game_number,
            "current_picks": list(self.current_picks),
            "current_bans": list(self.current_bans),
        }
