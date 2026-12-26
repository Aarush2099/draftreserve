"""Zero-dependency HTTP server for the DraftReserve Coach Preparation Desk.

Serves ONLY synthetic fixtures (`fixtures/synthetic_rosters_*.json`) — never reads
or exposes proprietary GRID data.

Endpoints:
  * GET  /               -> static dark-mode preparation desk UI
  * GET  /styles.css     -> stylesheet
  * GET  /app.js         -> frontend script
  * GET  /api/scenarios  -> list of available synthetic scenarios + pool metadata
  * POST /api/compare    -> live recompute branch comparison for chosen scenario & bans
  * POST /api/coach-card -> export Coach Card Markdown & JSON for chosen scenario & bans

Usage:
    python -m src.web.server --port 8080
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import sys
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from src.engine.branches import (
    compare_draft_branches,
    export_coach_card_json,
    export_coach_card_markdown,
)
from src.engine.fearless import FearlessSeriesState

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
FIXTURES_DIR = REPO_ROOT / "fixtures"
STATIC_DIR = Path(__file__).resolve().parent / "static"


def load_synthetic_scenarios(fixtures_dir: Path = FIXTURES_DIR) -> dict[str, dict[str, Any]]:
    """Load all synthetic roster scenario fixtures (`synthetic_rosters_*.json`)."""
    scenarios: dict[str, dict[str, Any]] = {}
    for path in sorted(fixtures_dir.glob("synthetic_rosters_*.json")):
        with path.open("r", encoding="utf-8") as f:
            data = json.load(f)
        if data.get("synthetic") is not True:
            raise ValueError(f"Refusing to load non-synthetic fixture: {path}")
        scenarios[data["series_id"]] = data
    return scenarios


def build_scenario_summary(data: dict[str, Any]) -> dict[str, Any]:
    """Return UI-friendly metadata and interactive ban candidates for a scenario."""
    consumed: set[str] = set()
    for g in data.get("completed_games", []):
        consumed.update(g.get("picks", []))

    all_our_champs: set[str] = set()
    for entry in data.get("our_roster", {}).values():
        all_our_champs.update(entry.get("champions", []))

    all_branch_picks: set[str] = set()
    for b in data.get("candidate_branches", []):
        all_branch_picks.update(b.get("our_picks", []))
        all_branch_picks.update(b.get("opp_picks", []))

    # Include unconsumed our-roster champs plus default bans & consumed sample toggle chips
    ban_pool = sorted((all_our_champs - consumed) | set(data.get("opp_ban_assumptions", [])))
    # Also surface champs picked in candidate branches so users can test redundant-ban filtering live
    consumed_sample = sorted(consumed)

    return {
        "series_id": data["series_id"],
        "event": data.get("event", data["series_id"]),
        "mode": data.get("mode", "hard_fearless"),
        "synthetic": True,
        "our_team": data["our_team"],
        "opp_team": data["opp_team"],
        "sample_size": data.get("sample_size", len(data.get("completed_games", []))),
        "completed_games": data.get("completed_games", []),
        "consumed_count": len(consumed),
        "consumed_champions": consumed_sample,
        "default_opp_bans": list(data.get("opp_ban_assumptions", [])),
        "default_our_g5_bans": list(data.get("our_g5_ban_assumptions", [])),
        "available_ban_targets": ban_pool,
        "branch_pick_champions": sorted(all_branch_picks),
        "candidate_branches": [
            {
                "branch_id": b["branch_id"],
                "label": b.get("label", b["branch_id"]),
                "our_picks": b.get("our_picks", []),
                "opp_picks": b.get("opp_picks", []),
            }
            for b in data.get("candidate_branches", [])
        ],
    }


def evaluate_scenario(
    data: dict[str, Any],
    opp_bans: list[str] | None = None,
    our_g5_bans: list[str] | None = None,
) -> dict[str, Any]:
    """Run deterministic Game 5 branch comparison on a synthetic scenario."""
    state = FearlessSeriesState.from_completed_games(
        series_id=data["series_id"],
        games=data["completed_games"],
        teams=(data["our_team"], data["opp_team"]),
    )
    return compare_draft_branches(
        series_state=state,
        our_roster=data["our_roster"],
        opp_roster=data["opp_roster"],
        candidate_branches=data["candidate_branches"],
        opp_ban_assumptions=data.get("opp_ban_assumptions", []) if opp_bans is None else opp_bans,
        our_g5_ban_assumptions=data.get("our_g5_ban_assumptions", []) if our_g5_bans is None else our_g5_bans,
        provenance="synthetic_fixture",
        sample_size=data.get("sample_size", len(data["completed_games"])),
        our_team_name=data["our_team"],
        opp_team_name=data["opp_team"],
    )


def make_handler(scenarios: dict[str, dict[str, Any]]):
    class DraftReserveHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            # Keep server output concise during tests & local demos
            return

        def _send_json(self, payload: Any, status: int = HTTPStatus.OK) -> None:
            body = json.dumps(payload, indent=2, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _send_static(self, rel_path: str) -> None:
            target = (STATIC_DIR / rel_path).resolve()
            if not str(target).startswith(str(STATIC_DIR.resolve())) or not target.is_file():
                self._send_json({"error": "Not found"}, status=HTTPStatus.NOT_FOUND)
                return
            mime, _ = mimetypes.guess_type(str(target))
            body = target.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", f"{mime or 'application/octet-stream'}; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _read_json_body(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0"))
            if length <= 0:
                return {}
            raw = self.rfile.read(length).decode("utf-8")
            parsed = json.loads(raw)
            if not isinstance(parsed, dict):
                raise ValueError("JSON body must be an object")
            return parsed

        def _resolve_scenario(self, scenario_id: str | None) -> dict[str, Any] | None:
            if not scenario_id:
                return next(iter(scenarios.values()), None)
            return scenarios.get(scenario_id)

        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            path = parsed.path
            qs = parse_qs(parsed.query)

            if path == "/":
                self._send_static("index.html")
                return
            if path in ("/styles.css", "/app.js"):
                self._send_static(path.lstrip("/"))
                return
            if path == "/api/scenarios":
                self._send_json(
                    {
                        "mode": "synthetic_only",
                        "proprietary_data_loaded": False,
                        "scenarios": [build_scenario_summary(s) for s in scenarios.values()],
                    }
                )
                return
            if path == "/api/compare":
                sid = (qs.get("scenario_id") or [None])[0]
                scenario = self._resolve_scenario(sid)
                if not scenario:
                    self._send_json({"error": f"Unknown scenario_id: {sid}"}, status=HTTPStatus.NOT_FOUND)
                    return
                raw_bans = (qs.get("opp_bans") or [None])[0]
                opp_bans = (
                    [b.strip() for b in raw_bans.split(",") if b.strip()]
                    if raw_bans is not None
                    else None
                )
                self._send_json(evaluate_scenario(scenario, opp_bans=opp_bans))
                return
            if path == "/api/coach-card":
                sid = (qs.get("scenario_id") or [None])[0]
                scenario = self._resolve_scenario(sid)
                if not scenario:
                    self._send_json({"error": f"Unknown scenario_id: {sid}"}, status=HTTPStatus.NOT_FOUND)
                    return
                raw_bans = (qs.get("opp_bans") or [None])[0]
                opp_bans = (
                    [b.strip() for b in raw_bans.split(",") if b.strip()]
                    if raw_bans is not None
                    else None
                )
                comp = evaluate_scenario(scenario, opp_bans=opp_bans)
                self._send_json(
                    {
                        "series_id": comp["series_id"],
                        "markdown": export_coach_card_markdown(comp),
                        "json": json.loads(export_coach_card_json(comp)),
                    }
                )
                return

            self._send_json({"error": "Not found"}, status=HTTPStatus.NOT_FOUND)

        def do_POST(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            path = parsed.path

            try:
                body = self._read_json_body()
            except Exception as exc:
                self._send_json({"error": f"Invalid JSON request body: {exc}"}, status=HTTPStatus.BAD_REQUEST)
                return

            sid = body.get("scenario_id")
            scenario = self._resolve_scenario(sid)
            if not scenario:
                self._send_json({"error": f"Unknown scenario_id: {sid}"}, status=HTTPStatus.NOT_FOUND)
                return

            opp_bans = body.get("opp_bans")
            if opp_bans is not None and not isinstance(opp_bans, list):
                self._send_json({"error": "opp_bans must be a list of champion names"}, status=HTTPStatus.BAD_REQUEST)
                return
            our_g5_bans = body.get("our_g5_bans")
            if our_g5_bans is not None and not isinstance(our_g5_bans, list):
                self._send_json({"error": "our_g5_bans must be a list of champion names"}, status=HTTPStatus.BAD_REQUEST)
                return

            comp = evaluate_scenario(scenario, opp_bans=opp_bans, our_g5_bans=our_g5_bans)

            if path == "/api/compare":
                self._send_json(comp)
                return
            if path == "/api/coach-card":
                self._send_json(
                    {
                        "series_id": comp["series_id"],
                        "markdown": export_coach_card_markdown(comp),
                        "json": json.loads(export_coach_card_json(comp)),
                    }
                )
                return

            self._send_json({"error": "Not found"}, status=HTTPStatus.NOT_FOUND)

    return DraftReserveHandler


def create_server(host: str = "127.0.0.1", port: int = 8080) -> ThreadingHTTPServer:
    scenarios = load_synthetic_scenarios()
    if not scenarios:
        raise RuntimeError(f"No synthetic_rosters_*.json fixtures found in {FIXTURES_DIR}")
    return ThreadingHTTPServer((host, port), make_handler(scenarios))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run DraftReserve Coach Preparation Desk (synthetic data only).")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8080, help="Bind port (default: 8080)")
    args = parser.parse_args(argv)

    server = create_server(host=args.host, port=args.port)
    actual_host, actual_port = server.server_address[:2]
    print(f"DraftReserve Coach Preparation Desk running at http://{actual_host}:{actual_port}")
    print("Mode: Synthetic Fixture Only (Zero proprietary GRID data loaded)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down...")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
