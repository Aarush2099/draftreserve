"""Tests for Fearless Draft rules, parser safety helpers, and zero-leak guard.

Uses only the Python standard library (`unittest`) — zero external dependencies.

All tests run against the completely synthetic fixture
`fixtures/synthetic_series_01.json` or in-memory synthetic objects — zero GRID
proprietary data is used.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
FIXTURE = REPO_ROOT / "fixtures" / "synthetic_series_01.json"
GUARD_SCRIPT = REPO_ROOT / "scripts" / "check_no_proprietary_data.py"

# Allow importing local scripts and parser module without installation
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.check_no_proprietary_data import check_paths, scan_file_content  # noqa: E402
from src.parser.inspect_series import filter_before_utc, parse_envelopes  # noqa: E402


def load_fixture() -> dict:
    with FIXTURE.open("r", encoding="utf-8") as f:
        return json.load(f)


class TestFearlessRules(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.series = load_fixture()

    # ------------------------------------------------------------------
    # Fixture metadata & consumption invariants
    # ------------------------------------------------------------------

    def test_fixture_marked_synthetic(self) -> None:
        self.assertIs(self.series.get("synthetic"), True)

    def test_fixture_has_five_games(self) -> None:
        self.assertEqual(self.series["format"], "best-of-5")
        self.assertEqual(len(self.series["games"]), 5)

    def test_champions_consumed_matches_union_of_all_game_picks(self) -> None:
        union_picks = set().union(*(set(g["picks"]) for g in self.series["games"]))
        consumed = self.series["champions_consumed"]
        self.assertEqual(len(consumed), 50, f"Expected 50 consumed champions, got {len(consumed)}")
        self.assertEqual(
            set(consumed),
            union_picks,
            "champions_consumed does not match exact union of picks across Games 1-5",
        )

    # ------------------------------------------------------------------
    # Standard ban/pick legality
    # ------------------------------------------------------------------

    def test_each_game_has_ten_picks_and_ten_bans(self) -> None:
        for game in self.series["games"]:
            gn = game["game_number"]
            self.assertEqual(len(game["picks"]), 10, f"Game {gn}: expected 10 picks")
            self.assertEqual(len(game["bans"]), 10, f"Game {gn}: expected 10 bans")

    def test_no_duplicate_bans_within_a_game(self) -> None:
        for game in self.series["games"]:
            bans = game["bans"]
            self.assertEqual(
                len(bans),
                len(set(bans)),
                f"Game {game['game_number']}: duplicate bans found",
            )

    def test_no_duplicate_picks_within_a_game(self) -> None:
        for game in self.series["games"]:
            picks = game["picks"]
            self.assertEqual(
                len(picks),
                len(set(picks)),
                f"Game {game['game_number']}: duplicate picks found",
            )

    def test_picks_and_bans_do_not_overlap_within_a_game(self) -> None:
        for game in self.series["games"]:
            overlap = set(game["picks"]) & set(game["bans"])
            self.assertFalse(
                overlap,
                f"Game {game['game_number']}: champion both picked and banned: {overlap}",
            )

    # ------------------------------------------------------------------
    # Fearless Draft ban carryover (Hard Fearless, both teams)
    # ------------------------------------------------------------------

    def test_fearless_carryover_no_champion_repeat_across_games(self) -> None:
        """Hard Fearless: no champion picked in Games 1..k may be picked again in Game k+1."""
        all_picks_per_game = [set(g["picks"]) for g in self.series["games"]]
        for k in range(len(all_picks_per_game) - 1):
            earlier = set().union(*all_picks_per_game[: k + 1])
            later = all_picks_per_game[k + 1]
            overlap = earlier & later
            self.assertFalse(
                overlap,
                f"Fearless Draft violation: champion(s) {overlap} picked in game "
                f"{k + 2} were already picked in games 1..{k + 1}",
            )

    def test_fearless_carryover_per_team_no_repeat(self) -> None:
        """Per-team Fearless Draft check using explicit player assignments."""
        team_picks: dict[str, list[set[str]]] = {"Team Alpha": [], "Team Bravo": []}
        for game in self.series["games"]:
            for team_name, players in game["players"].items():
                team_picks[team_name].append({p["character"] for p in players})

        for team_name, picks_per_game in team_picks.items():
            for k in range(len(picks_per_game) - 1):
                earlier = set().union(*picks_per_game[: k + 1])
                later = picks_per_game[k + 1]
                overlap = earlier & later
                self.assertFalse(
                    overlap,
                    f"Fearless Draft violation for {team_name}: champion(s) {overlap} "
                    f"picked in game {k + 2} were already picked in games 1..{k + 1}",
                )

    def test_fearless_mode_is_hard_fearless_both_teams(self) -> None:
        fd = self.series["fearless_draft"]
        self.assertEqual(fd["mode"], "hard_fearless")
        self.assertEqual(fd["applies_to"], "both_teams")


class TestZeroLeakGuard(unittest.TestCase):
    def test_zero_leak_guard_passes(self) -> None:
        """The check_no_proprietary_data.py guard script must pass (exit 0)."""
        result = subprocess.run(
            [sys.executable, str(GUARD_SCRIPT)],
            capture_output=True,
            text=True,
            cwd=REPO_ROOT,
        )
        self.assertEqual(
            result.returncode,
            0,
            f"Zero-leak guard failed:\nstdout: {result.stdout}\nstderr: {result.stderr}",
        )

    def test_guard_rejects_proprietary_json_snippet(self) -> None:
        """Content scan must fail on simulated proprietary event markers."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            leaked = tmp_root / "leak.json"
            leaked.write_text(
                json.dumps({"seriesStateDelta": {}, "includesFullState": True}),
                encoding="utf-8",
            )
            errors = check_paths(["leak.json"], repo_root=tmp_root)
            self.assertTrue(
                any("seriesStateDelta" in e for e in errors),
                f"Expected seriesStateDelta error, got: {errors}",
            )
            self.assertTrue(
                any("includesFullState" in e for e in errors),
                f"Expected includesFullState error, got: {errors}",
            )

    def test_guard_rejects_fixture_missing_synthetic_flag(self) -> None:
        """Any JSON under fixtures/ without '\"synthetic\": true' must fail."""
        errors = scan_file_content("fixtures/bad_fixture.json", '{"series_id": "x"}')
        self.assertTrue(
            any("synthetic" in e for e in errors),
            f"Expected missing synthetic flag error, got: {errors}",
        )


class TestParserSafetyHelpers(unittest.TestCase):
    def test_filter_before_utc_excludes_equal_and_future_timestamps(self) -> None:
        records = [
            {"id": "past", "scheduled_start": "2025-06-12T23:59:59Z"},
            {"id": "equal", "scheduled_start": "2025-06-13T08:00:00Z"},
            {"id": "future", "scheduled_start": "2025-06-13T08:00:01Z"},
            {"id": "missing", "scheduled_start": None},
        ]
        filtered = filter_before_utc(records, "2025-06-13T08:00:00Z")
        self.assertEqual([r["id"] for r in filtered], ["past"])

    def test_parse_envelopes_handles_multi_session_without_duplicating_games(self) -> None:
        """Synthetic multi-session stream where sequenceNumber resets to 1."""
        envelopes = [
            {
                "seriesId": "syn-multi",
                "sequenceNumber": 1,
                "occurredAt": "2026-01-01T10:00:00Z",
                "events": [{"type": "grid-started-feed", "includesFullState": False}],
            },
            {
                "seriesId": "syn-multi",
                "sequenceNumber": 2,
                "occurredAt": "2026-01-01T10:30:00Z",
                "events": [
                    {
                        "type": "series-ended-game",
                        "includesFullState": True,
                        "seriesState": {
                            "valid": True,
                            "format": "best-of-3",
                            "teams": [{"name": "A", "score": 2}, {"name": "B", "score": 0}],
                            "games": [
                                {"id": "g1", "sequenceNumber": 1, "map": {"name": "SR"}, "draftActions": [], "teams": []},
                                {"id": "g2", "sequenceNumber": 2, "map": {"name": "SR"}, "draftActions": [], "teams": []},
                            ],
                        },
                    }
                ],
            },
            # Trailing invalid second session where sequenceNumber resets to 1
            {
                "seriesId": "syn-multi",
                "sequenceNumber": 1,
                "occurredAt": "2026-01-02T10:00:00Z",
                "events": [
                    {
                        "type": "grid-started-feed",
                        "includesFullState": True,
                        "seriesState": {
                            "valid": False,
                            "format": "best-of-3",
                            "teams": [{"name": "A", "score": 0}, {"name": "B", "score": 0}],
                            "games": [],
                        },
                    }
                ],
            },
        ]
        summary = parse_envelopes(envelopes)
        self.assertEqual(summary["session_count"], 2)
        self.assertEqual(summary["selected_session"], 1)
        self.assertTrue(summary["valid"])
        self.assertFalse(summary["skipped_invalid"])
        self.assertEqual(summary["game_count"], 2)

    def test_parse_envelopes_flags_invalid_series(self) -> None:
        envelopes = [
            {
                "seriesId": "syn-invalid",
                "sequenceNumber": 1,
                "occurredAt": "2026-01-01T10:00:00Z",
                "events": [
                    {
                        "type": "grid-ended-feed",
                        "includesFullState": True,
                        "seriesState": {"valid": False, "format": "best-of-3", "teams": [], "games": []},
                    }
                ],
            }
        ]
        summary = parse_envelopes(envelopes)
        self.assertFalse(summary["valid"])
        self.assertTrue(summary["skipped_invalid"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
