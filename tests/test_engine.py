"""Unit tests for the DraftReserve Day 2 engine.

Covers:
  * Hard Fearless rules engine (`src/engine/fearless.py`)
  * Role prior inference & exact 5-role bipartite solver (`src/engine/roles.py`)
  * Flex-pick contention & Game 5 pool exhaustion detection
  * Branch comparison ranking & printable Coach Card export (`src/engine/branches.py`)

Runs entirely on synthetic fixtures and in-memory synthetic data (zero GRID data).
"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
ROSTER_FIXTURE = REPO_ROOT / "fixtures" / "synthetic_rosters_01.json"

if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.engine.branches import (  # noqa: E402
    compare_draft_branches,
    export_coach_card_json,
    export_coach_card_markdown,
)
from src.engine.fearless import FearlessSeriesState  # noqa: E402
from src.engine.roles import infer_player_role_profiles, solve_team_assignments  # noqa: E402


class TestFearlessEngine(unittest.TestCase):
    def test_hard_fearless_blocks_games_1_to_4_picks_in_game_5(self) -> None:
        games = [
            {"game_number": 1, "picks": ["Gwen", "Vi", "Azir", "Jhin", "Rell", "Aatrox", "Skarner", "Ahri", "Varus", "Braum"], "bans": ["Yone"]},
            {"game_number": 2, "picks": ["Renekton", "Sejuani", "Syndra", "Ezreal", "Lulu", "Ornn", "Viego", "Orianna", "Kai'Sa", "Thresh"]},
            {"game_number": 3, "picks": ["Gnar", "Amumu", "Taliyah", "Xayah", "Rakan", "Maokai", "LeBlanc", "Lucian", "Nautilus", "Poppy"]},
            {"game_number": 4, "picks": ["Sion", "Wukong", "Ryze", "Aphelios", "Nami", "Cho'Gath", "Lee Sin", "Viktor", "Caitlyn", "Karma"]},
        ]
        state = FearlessSeriesState.from_completed_games("syn-bo5", games)
        self.assertEqual(state.current_game_number, 5)
        self.assertEqual(len(state.globally_consumed), 40)

        # Every pick from Games 1..4 must be illegal to pick in Game 5
        for g in games:
            for champ in g["picks"]:
                legal, reason = state.is_legal_pick(champ)
                self.assertFalse(legal, f"{champ} should be Fearless-locked in Game 5")
                self.assertIn("Fearless-locked", reason)

        # Champions merely banned earlier (not picked) remain legal in Game 5
        legal_yone, _ = state.is_legal_pick("Yone")
        self.assertTrue(legal_yone)

        # Unpicked fresh champion is legal to pick, then blocked after applying
        state.apply_action("pick", "Team Alpha", "Jayce", role="TOP")
        legal_dup, _ = state.is_legal_pick("Jayce")
        self.assertFalse(legal_dup)

        # Duplicate ban and pick/ban overlap are rejected
        state.apply_action("ban", "Team Bravo", "Zoe")
        self.assertFalse(state.is_legal_ban("Zoe")[0])
        self.assertFalse(state.is_legal_pick("Zoe")[0])
        with self.assertRaises(ValueError):
            state.apply_action("pick", "Team Alpha", "Gwen")

    def test_remaining_pool_excludes_consumed_and_bans(self) -> None:
        games = [{"game_number": 1, "picks": ["Gwen", "Azir"], "bans": []}]
        state = FearlessSeriesState.from_completed_games("syn-pool", games)
        rem = state.remaining_pool(["Gwen", "Azir", "Jayce", "Yone"], excluded_bans=["Yone"])
        self.assertEqual(rem, ["Jayce"])


class TestRoleSolver(unittest.TestCase):
    def test_infer_player_role_profiles(self) -> None:
        histories = {
            "P1": {"Gwen": 4, "Renekton": 3, "Gnar": 3},
            "P2": {"Vi": 5, "Skarner": 3, "Sejuani": 2},
            "P3": {"Azir": 4, "Orianna": 4, "Ahri": 2},
            "P4": {"Varus": 3, "Jhin": 4, "Kai'Sa": 3},
            "P5": {"Rell": 4, "Nautilus": 4, "Braum": 2},
        }
        profiles = infer_player_role_profiles(histories)
        self.assertEqual(profiles["P1"]["primary_role"], "TOP")
        self.assertEqual(profiles["P2"]["primary_role"], "JUNGLE")
        self.assertEqual(profiles["P3"]["primary_role"], "MID")
        self.assertEqual(profiles["P4"]["primary_role"], "BOT")
        self.assertEqual(profiles["P5"]["primary_role"], "SUPPORT")
        self.assertEqual(profiles["P1"]["sample_size"], 10)
        self.assertGreater(profiles["P1"]["confidence"], 0.85)

    def test_flex_pick_shrinks_teammate_reserve_and_counts_injective_matchings(self) -> None:
        # TOP and MID share flex champion "Jayce"
        roster = {
            "TOP": ["Jayce", "Rumble"],
            "JUNGLE": ["Vi"],
            "MID": ["Jayce", "Ahri"],
            "BOT": ["Varus"],
            "SUPPORT": ["Rell"],
        }
        before = solve_team_assignments(roster, consumed_champions=[])
        self.assertTrue(before["feasible"])
        # Valid (TOP, MID) pairs: (Jayce, Ahri), (Rumble, Jayce), (Rumble, Ahri) -> 3
        self.assertEqual(before["reserve_score"], 3)
        self.assertEqual(before["flex_overlap_champions"], {"Jayce": ["MID", "TOP"]})
        sample_before = before["sample_assignment"]
        self.assertEqual(set(sample_before.keys()), {"TOP", "JUNGLE", "MID", "BOT", "SUPPORT"})
        self.assertEqual(len({v["champion"] for v in sample_before.values()}), 5)

        # Taking Jayce for MID consumes it -> TOP drops to 1 champ ("Rumble")
        consumed = ["Jayce"]
        bans = ["Zed"]
        after = solve_team_assignments(roster, consumed_champions=consumed, assumed_bans=bans)
        self.assertTrue(after["feasible"])
        self.assertEqual(after["reserve_depth_by_role"]["TOP"], 1)
        self.assertEqual(after["remaining_by_role"]["TOP"], ["Rumble"])
        self.assertEqual(after["reserve_score"], 1)
        sample_after = after["sample_assignment"]
        self.assertEqual(set(sample_after.keys()), {"TOP", "JUNGLE", "MID", "BOT", "SUPPORT"})
        assigned_champs = {v["champion"] for v in sample_after.values()}
        self.assertEqual(len(assigned_champs), 5)
        self.assertTrue(assigned_champs.isdisjoint(set(consumed) | set(bans)))

    def test_bipartite_pool_exhaustion_detects_infeasible_game5(self) -> None:
        # Both TOP and MID only have "Jayce" left -> cannot fill 2 distinct roles with 1 champ!
        roster = {
            "TOP": ["Jayce", "Gwen"],
            "JUNGLE": ["Skarner"],
            "MID": ["Jayce", "Azir"],
            "BOT": ["Varus"],
            "SUPPORT": ["Nautilus"],
        }
        res = solve_team_assignments(roster, consumed_champions=["Gwen", "Azir"])
        self.assertFalse(res["feasible"])
        self.assertEqual(res["reserve_score"], 0)
        self.assertTrue(
            any(
                "bipartite pool exhaustion" in a["message"].lower()
                and "5 distinct roles" in a["message"].lower()
                for a in res["bottleneck_alerts"]
            ),
            f"Expected specific bipartite flex contention alert, got: {res['bottleneck_alerts']}",
        )

    def test_zero_comfort_picks_after_bans_is_infeasible(self) -> None:
        roster = {
            "TOP": ["Sion", "Ornn"],
            "JUNGLE": ["Skarner"],
            "MID": ["Ahri"],
            "BOT": ["Varus", "Ezreal"],
            "SUPPORT": ["Rell"],
        }
        res = solve_team_assignments(
            roster,
            consumed_champions=["Varus"],
            assumed_bans=["Ezreal"],
        )
        self.assertFalse(res["feasible"])
        self.assertEqual(res["reserve_depth_by_role"]["BOT"], 0)
        self.assertTrue(any("BOT" in a["message"] and "0 playable" in a["message"] for a in res["bottleneck_alerts"]))


class TestBranchComparisonAndCoachCard(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        with ROSTER_FIXTURE.open("r", encoding="utf-8") as f:
            cls.data = json.load(f)

    def test_fixture_is_marked_synthetic(self) -> None:
        self.assertIs(self.data.get("synthetic"), True)

    def test_branch_comparison_ranks_preserve_above_burn(self) -> None:
        state = FearlessSeriesState.from_completed_games(
            series_id=self.data["series_id"],
            games=self.data["completed_games"],
            teams=(self.data["our_team"], self.data["opp_team"]),
        )
        comp = compare_draft_branches(
            series_state=state,
            our_roster=self.data["our_roster"],
            opp_roster=self.data["opp_roster"],
            candidate_branches=self.data["candidate_branches"],
            opp_ban_assumptions=self.data["opp_ban_assumptions"],
            our_g5_ban_assumptions=self.data["our_g5_ban_assumptions"],
            provenance="synthetic_fixture",
            sample_size=self.data["sample_size"],
            our_team_name=self.data["our_team"],
            opp_team_name=self.data["opp_team"],
        )

        # Deterministic ranking: Branch A > Branch B > Branch C
        ids = [b["branch_id"] for b in comp["branches"]]
        self.assertEqual(ids, ["Branch A", "Branch B", "Branch C"])
        self.assertEqual(comp["recommended_branch_id"], "Branch A")

        branch_a, branch_b, branch_c = comp["branches"]
        self.assertGreater(branch_a["our_reserve_score"], branch_b["our_reserve_score"])
        self.assertGreater(branch_b["our_reserve_score"], branch_c["our_reserve_score"])
        self.assertEqual(branch_c["our_reserve_depth_by_role"]["BOT"], 2)
        self.assertTrue(any(a["severity"] == "CRITICAL" and a["role"] == "BOT" for a in branch_c["bottleneck_alerts"]))

        # Verify Coach Card Markdown + JSON export
        md = export_coach_card_markdown(comp)
        self.assertIn("# DraftReserve Coach Card", md)
        self.assertIn("Branch A", md)
        self.assertIn("n=3", md)
        self.assertNotIn("win probability:", md.lower())

        raw_json = export_coach_card_json(comp)
        parsed = json.loads(raw_json)
        self.assertEqual(parsed["recommended_branch_id"], "Branch A")
        self.assertEqual(parsed["provenance"], "synthetic_fixture")

    def test_redundant_game5_ban_on_consumed_champion_is_filtered(self) -> None:
        """Assumed Game 5 bans matching prior or branch picks must be ignored and logged."""
        state = FearlessSeriesState.from_completed_games(
            series_id=self.data["series_id"],
            games=self.data["completed_games"],
            teams=(self.data["our_team"], self.data["opp_team"]),
        )
        # "Gwen" was consumed in Game 1; "Miss Fortune" is picked in Branch A (Game 4).
        # Only "Varus" and "Caitlyn" should survive as effective Game 5 bans.
        comp = compare_draft_branches(
            series_state=state,
            our_roster=self.data["our_roster"],
            opp_roster=self.data["opp_roster"],
            candidate_branches=[self.data["candidate_branches"][0]],
            opp_ban_assumptions=["Gwen", "Miss Fortune", "Varus", "Caitlyn"],
            our_g5_ban_assumptions=["Aatrox", "Ambessa"],
            provenance="synthetic_fixture",
            sample_size=self.data["sample_size"],
            our_team_name=self.data["our_team"],
            opp_team_name=self.data["opp_team"],
        )
        branch = comp["branches"][0]
        self.assertEqual(branch["redundant_bans_ignored"], ["Gwen", "Miss Fortune"])
        self.assertEqual(branch["game5_opp_bans_effective"], ["Varus", "Caitlyn"])
        self.assertEqual(branch["redundant_our_g5_bans_ignored"], ["Aatrox"])
        self.assertEqual(branch["game5_our_bans_effective"], ["Ambessa"])

        md = export_coach_card_markdown(comp)
        self.assertIn("**[INFO]** Ignored redundant Game 5 opponent ban(s)", md)
        self.assertIn("Gwen, Miss Fortune", md)


if __name__ == "__main__":
    unittest.main(verbosity=2)
