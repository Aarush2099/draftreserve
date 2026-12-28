"""Exact counter-pinch oracle and legal custom draft contracts."""
import unittest
from itertools import combinations
from src.engine.counter_pinch import find_counter_pinch_bans
from src.engine.fearless import FearlessSeriesState
from src.engine.roles import solve_team_assignments
from src.web.server import load_synthetic_scenarios, with_custom_branch


class CounterTests(unittest.TestCase):
    def setUp(self):
        self.data = load_synthetic_scenarios()["synthetic-rosters-01"]
        self.state = FearlessSeriesState.from_completed_games(
            series_id="synthetic", games=self.data["completed_games"], teams=("A", "B"))
        self.branch = self.data["candidate_branches"][0]
        self.picks = self.branch["our_picks"] + self.branch["opp_picks"]

    def roster(self, n):
        return {"Player"+r: {"role": r, "champions": [r+str(i) for i in range(n)] + ["Gwen", "Sion"]}
                for r in ("TOP", "JUNGLE", "MID", "BOT", "SUPPORT")}

    def test_legal_minimum_and_distinct(self):
        result = find_counter_pinch_bans(self.state, self.roster(2), self.picks)
        self.assertEqual(result["minimum_collapse"], 2)
        for row in result["packages"]:
            self.assertEqual(row["after"], 0)
            self.assertFalse(set(row["bans"]) & (self.state.globally_consumed | set(self.picks)))
            self.assertEqual(len(set(row["bans"])), len(row["bans"]))

    def test_no_false_collapse(self):
        result = find_counter_pinch_bans(self.state, self.roster(4), self.picks)
        self.assertIsNone(result["minimum_collapse"])
        self.assertEqual(result["packages"][0]["after"], 256)

    def test_all_flex_packages_against_solver(self):
        roster = self.roster(2)
        for role in ("TOP", "MID"):
            roster["Player"+role]["champions"][0] = "Jayce"
        consumed = set(self.picks) | self.state.globally_consumed
        result = find_counter_pinch_bans(self.state, roster, self.picks)
        candidates = sorted(set.union(*(set(v["champions"]) for v in roster.values())) - consumed)
        oracle = []
        for n in (2, 3):
            for bans in combinations(candidates, n):
                r = solve_team_assignments(roster, consumed, bans)
                critical = sum(d <= 2 for d in r["reserve_depth_by_role"].values())
                oracle.append((r["reserve_score"], -critical, n, bans))
        for n in (2, 3):
            self.assertEqual([(p["after"], tuple(p["bans"])) for p in result["by_size"][n]],
                             [(a, b) for a, _, size, b in sorted(oracle) if size == n][:3])

    def test_custom_draft(self):
        picks = self.branch["our_picks"]
        custom = with_custom_branch(self.data, picks)
        self.assertEqual(len(custom["candidate_branches"]), 4)
        self.assertEqual(len(self.data["candidate_branches"]), 3)
        for bad in (picks[:4], ["Gwen"] + picks[1:], ["Jayce", "Skarner", "Jayce"] + picks[3:],
                    ["Lee Sin"] + picks[1:], [None]*5, "bad"):
            with self.assertRaises(ValueError):
                with_custom_branch(self.data, bad)
