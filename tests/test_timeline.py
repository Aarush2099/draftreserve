import unittest

from src.web.server import evaluate_scenario, load_synthetic_scenarios
from src.engine.roles import solve_team_assignments


class TimelineTests(unittest.TestCase):
    def setUp(self):
        self.data = load_synthetic_scenarios()["synthetic-rosters-01"]
        self.result = evaluate_scenario(self.data)

    def test_lock_counts_and_exact_history(self):
        steps = self.result["history"] + [self.result["branches"][0]["decision"]]
        self.assertEqual([len(s["locked"]) for s in steps], [10, 20, 30, 40])
        for step in steps:
            for side, key in (("ours", "our_roster"), ("opponent", "opp_roster")):
                roster = self.data[key]
                result = solve_team_assignments(roster, step["locked"], max_enumerate=1000000)
                self.assertTrue(result["reserve_score_exact"])
                self.assertEqual(step[side]["reserve_score"], result["reserve_score"])
                picks = {v["champion"] for v in step[side]["sample_assignment"].values()}
                self.assertEqual(len(picks), 5)
                self.assertFalse(picks.intersection(step["locked"]))

    def test_no_fabricated_fourth_game(self):
        result = evaluate_scenario(load_synthetic_scenarios()["synthetic-rosters-02"])
        self.assertEqual([s["game"] for s in result["history"]], [1, 2])
        self.assertEqual(result["branches"][0]["decision"]["game"], 3)

    def test_collapse_only_affects_projection(self):
        sim = evaluate_scenario(self.data, our_g5_bans=["Ambessa", "Ryze", "Aurora", "Galio", "Sylas"])
        self.assertEqual(sim["history"], self.result["history"])
        row = next(r for r in sim["branches"] if r["branch_id"] == "Branch A")
        self.assertEqual(row["opp_reserve_score"], 0)
        self.assertEqual(row["opp_sample_composition"], {})
        self.assertEqual(row["opp_remaining_by_role"]["MID"], [])
        self.assertGreater(row["decision"]["opponent"]["reserve_score"], 0)
