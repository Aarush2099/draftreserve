"""Automated smoke tests for the DraftReserve Coach Preparation Desk web API."""

from __future__ import annotations

import json
import sys
import threading
import unittest
from pathlib import Path
from urllib.request import Request, urlopen

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.web.server import create_server  # noqa: E402


class TestWebAPI(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.server = create_server(host="127.0.0.1", port=0)
        cls.port = cls.server.server_address[1]
        cls.base_url = f"http://127.0.0.1:{cls.port}"
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)

    def _get(self, path: str) -> tuple[int, str]:
        with urlopen(f"{self.base_url}{path}", timeout=5) as resp:
            return resp.status, resp.read().decode("utf-8")

    def _post_json(self, path: str, payload: dict) -> tuple[int, dict]:
        data = json.dumps(payload).encode("utf-8")
        req = Request(
            f"{self.base_url}{path}",
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(req, timeout=5) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))

    def test_counter_endpoint_and_custom(self):
        body = dict(scenario_id="synthetic-rosters-01", branch_id="Custom",
                    custom_branch=["Sion", "Skarner", "Ahri", "Miss Fortune", "Nami"])
        _, result = self._post_json("/api/counter-pinch", body)
        self.assertEqual(len(result["packages"]), 3)
        _, comparison = self._post_json("/api/compare", body)
        self.assertEqual(len(comparison["branches"]), 4)
        for package in result["packages"]:
            _, sim = self._post_json("/api/compare", dict(
                body, our_g5_bans=result["fixed_bans"] + package["bans"]))
            row = next(b for b in sim["branches"] if b["branch_id"] == "Custom")
            self.assertEqual(row["opp_reserve_score"], package["after"])

    def test_invalid_draft_and_counter(self):
        from urllib.error import HTTPError
        for path, kw in [("compare", dict(custom_branch=["Sion"] * 5)),
                         ("counter-pinch", dict(scenario_id="../bad")),
                         ("counter-pinch", dict(max_bans=8)),
                         ("counter-pinch", dict(branch_id="invalid")),
                         ("counter-pinch", dict(extra="x" * 65536))]:
            with self.assertRaises(HTTPError) as caught:
                self._post_json("/api/" + path, {"scenario_id": "synthetic-rosters-01",
                                                 "branch_id": "Branch A", **kw})
            caught.exception.close()
            self.assertEqual(caught.exception.code, 413 if "extra" in kw else 400)

    def test_graph_contract(self):
        body = dict(scenario_id="synthetic-rosters-01", branch_id="Branch A")
        _, result = self._post_json("/api/compare", body)
        self.assertEqual(len(result["history"]), 3)
        a = result["branches"][0]
        self.assertEqual(a["decision"]["game"], 4)
        self.assertEqual(len(a["opp_sample_composition"]), 5)
        self.assertEqual(a["opp_reserve_score"], 432)
        _, counter = self._post_json("/api/counter-pinch", body)
        package = counter["packages"][0]
        self.assertEqual(package["after"], 0)
        self.assertEqual(package["opp_sample_composition"], {})
        self.assertIn([], package["opp_remaining_by_role"].values())
        _, raw = self._get("/api/scenarios")
        self.assertEqual(len(json.loads(raw)["scenarios"][0]["opp_role_pools"]), 5)

    def test_index_serves_html(self) -> None:
        status, body = self._get("/")
        self.assertEqual(status, 200)
        self.assertIn("Pinch", body)
        self.assertIn("Synthetic Fixture Mode", body)

    def test_scenarios_lists_both_synthetic_fixtures(self) -> None:
        status, body = self._get("/api/scenarios")
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertEqual(data["mode"], "synthetic_only")
        self.assertIs(data["proprietary_data_loaded"], False)
        ids = {s["series_id"] for s in data["scenarios"]}
        self.assertIn("synthetic-rosters-01", ids)
        self.assertIn("synthetic-rosters-02", ids)

    def test_compare_recomputes_with_modified_bans_and_flags_redundant(self) -> None:
        # Modified bans include "Gwen" (consumed in G1) and "Miss Fortune" (picked in Branch A/B)
        status, data = self._post_json(
            "/api/compare",
            {
                "scenario_id": "synthetic-rosters-01",
                "opp_bans": ["Gwen", "Miss Fortune", "Varus", "Caitlyn", "Zeri"],
            },
        )
        self.assertEqual(status, 200)
        self.assertEqual(len(data["branches"]), 3)
        branch_a = next(b for b in data["branches"] if b["branch_id"] == "Branch A")
        self.assertIn("Gwen", branch_a["redundant_bans_ignored"])
        self.assertIn("Miss Fortune", branch_a["redundant_bans_ignored"])
        self.assertEqual(branch_a["game5_opp_bans_effective"], ["Varus", "Caitlyn", "Zeri"])

    def test_coach_card_endpoint_returns_markdown_and_json(self) -> None:
        status, data = self._post_json(
            "/api/coach-card",
            {"scenario_id": "synthetic-rosters-02"},
        )
        self.assertEqual(status, 200)
        self.assertEqual(data["series_id"], "synthetic-rosters-02")
        self.assertIn("# Pinch Coach Card", data["markdown"])
        self.assertIn("Assignment witness", data["markdown"])
        self.assertEqual(data["json"]["provenance"], "synthetic_fixture")
        self.assertEqual(len(data["json"]["branches"]), 3)

    def test_invalid_and_traversal_scenario_id_returns_400(self) -> None:
        from urllib.error import HTTPError

        for bad_id in ("../secret", "unknown-id", "../../grid-data/lol/series.csv"):
            req = Request(
                f"{self.base_url}/api/compare",
                data=json.dumps({"scenario_id": bad_id}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with self.assertRaises(HTTPError) as ctx:
                urlopen(req, timeout=5)
            self.assertEqual(ctx.exception.code, 400)
            ctx.exception.close()

    def test_oversized_post_body_returns_413(self) -> None:
        from urllib.error import HTTPError

        oversized = json.dumps({"scenario_id": "synthetic-rosters-01", "pad": "A" * 70000}).encode("utf-8")
        req = Request(
            f"{self.base_url}/api/compare",
            data=oversized,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with self.assertRaises(HTTPError) as ctx:
            urlopen(req, timeout=5)
        self.assertEqual(ctx.exception.code, 413)
        ctx.exception.close()

    def test_invalid_ban_list_returns_400(self) -> None:
        from urllib.error import HTTPError

        req = Request(
            f"{self.base_url}/api/compare",
            data=json.dumps({"scenario_id": "synthetic-rosters-01", "opp_bans": "Varus"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with self.assertRaises(HTTPError) as ctx:
            urlopen(req, timeout=5)
        self.assertEqual(ctx.exception.code, 400)
        ctx.exception.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
