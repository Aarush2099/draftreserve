"""Zero-dependency HTTP server for the Pinch Coach Preparation Desk.

Serves ONLY synthetic fixtures (`fixtures/synthetic_rosters_*.json`) — never reads
or exposes proprietary GRID data.

Security hardening:
  * Strict `scenario_id` allowlist against loaded synthetic fixture registry
    (rejects unknown/traversal IDs with HTTP 400; never joins user input to paths)
  * POST body size cap (64 KB -> HTTP 413)
  * Strict ban-list validation (list of strings, bounded count & length -> HTTP 400)
  * Supports `PORT` env var and `--host 0.0.0.0` for container/cloud hosting

Usage:
    python -m src.web.server --host 127.0.0.1 --port 8080
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import os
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
from src.engine.timeline import attach_timeline
from src.engine.roles import solve_team_assignments
from src.engine.counter_pinch import find_counter_pinch_bans
from src.engine.fearless import FearlessSeriesState

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
FIXTURES_DIR = REPO_ROOT / "fixtures"
STATIC_DIR = Path(__file__).resolve().parent / "static"

MAX_POST_BODY_BYTES = 64 * 1024  # 64 KB
MAX_BAN_LIST_LEN = 30
MAX_CHAMP_NAME_LEN = 64


def load_synthetic_scenarios(fixtures_dir: Path = FIXTURES_DIR) -> dict[str, dict[str, Any]]:
    """Load all synthetic roster scenario fixtures (`synthetic_rosters_*.json`)."""
    scenarios: dict[str, dict[str, Any]] = {}
    for path in sorted(fixtures_dir.glob("synthetic_rosters_*.json")):
        with path.open("r", encoding="utf-8") as f:
            data = json.load(f)
        if data.get("synthetic") is not True:
            raise ValueError(f"Refusing to load non-synthetic fixture: {path}")
        scenarios[str(data["series_id"])] = data
    return scenarios


def validate_ban_list(raw: Any, field_name: str) -> tuple[list[str] | None, str | None]:
    """Validate optional ban list from JSON API requests."""
    if raw is None:
        return None, None
    if not isinstance(raw, list):
        return None, f"{field_name} must be a list of champion names"
    if len(raw) > MAX_BAN_LIST_LEN:
        return None, f"{field_name} exceeds maximum length ({MAX_BAN_LIST_LEN})"
    cleaned: list[str] = []
    for item in raw:
        if not isinstance(item, str):
            return None, f"{field_name} items must be strings"
        name = item.strip()
        if not name or len(name) > MAX_CHAMP_NAME_LEN:
            return None, f"{field_name} contains an invalid champion name"
        cleaned.append(name)
    return cleaned, None


def custom_options(data):
    base = data["candidate_branches"][0]
    blocked = set(base["opp_picks"] + base.get("planned_bans", []))
    for game in data["completed_games"]:
        blocked.update(game["picks"])
    return {slot["role"]: sorted(set(slot["champions"]) - blocked)
            for slot in data["our_roster"].values()}


def with_custom_branch(data, picks):
    if len(data["completed_games"]) != 3:
        raise ValueError("Choose the Game 4 scenario to build a branch")
    if not isinstance(picks, list) or len(picks) != 5 or not all(isinstance(c, str) for c in picks):
        raise ValueError("Choose five Game 4 champions in role order")
    if len(set(picks)) != 5:
        raise ValueError("Choose five distinct champions")
    for (role, legal), pick in zip(custom_options(data).items(), picks):
        if pick not in legal:
            raise ValueError(f"{role} pick is locked, banned or outside the legal comfort pool")
    presets = data["candidate_branches"]
    custom = dict(presets[0], branch_id="Custom", label="Custom Game 4", our_picks=picks)
    return dict(data, candidate_branches=[*presets, custom])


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

    ban_pool = sorted((all_our_champs - consumed) | set(data.get("opp_ban_assumptions", [])))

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
        "consumed_champions": sorted(consumed),
        "default_opp_bans": list(data.get("opp_ban_assumptions", [])),
        "default_our_g5_bans": list(data.get("our_g5_ban_assumptions", [])),
        "available_ban_targets": ban_pool,
        "opp_role_pools": {v["role"]: v["champions"] for v in data["opp_roster"].values()},
        "role_pools": {v["role"]: v["champions"] for v in data["our_roster"].values()},
        "custom_options": custom_options(data) if len(data["completed_games"]) == 3 else {},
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
    comparison = compare_draft_branches(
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
    return attach_timeline(data, comparison)


def make_handler(scenarios: dict[str, dict[str, Any]]):
    allowed_ids = frozenset(scenarios.keys())

    class DraftReserveHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def _send_json(self, payload: Any, status: int = HTTPStatus.OK) -> None:
            body = json.dumps(payload, indent=2, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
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
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def _read_json_body(self) -> tuple[dict[str, Any] | None, tuple[int, str] | None]:
            raw_len = self.headers.get("Content-Length", "0")
            try:
                length = int(raw_len)
            except ValueError:
                return None, (HTTPStatus.BAD_REQUEST, "Invalid Content-Length header")
            if length < 0:
                return None, (HTTPStatus.BAD_REQUEST, "Invalid negative Content-Length")
            if length > MAX_POST_BODY_BYTES:
                return None, (
                    HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                    f"Request body exceeds limit ({MAX_POST_BODY_BYTES} bytes)",
                )
            if length == 0:
                return {}, None
            raw = self.rfile.read(length)
            try:
                parsed = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                return None, (HTTPStatus.BAD_REQUEST, f"Invalid JSON request body: {exc}")
            if not isinstance(parsed, dict):
                return None, (HTTPStatus.BAD_REQUEST, "JSON body must be an object")
            return parsed, None

        def _resolve_scenario(self, scenario_id: Any) -> tuple[dict[str, Any] | None, str | None]:
            if scenario_id is None or scenario_id == "":
                return next(iter(scenarios.values()), None), None
            if not isinstance(scenario_id, str) or scenario_id not in allowed_ids:
                return None, "Invalid or unknown scenario_id"
            return scenarios[scenario_id], None

        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            path = parsed.path
            qs = parse_qs(parsed.query)

            if path == "/":
                self._send_static("index.html")
                return
            if path in (
                "/styles.css", "/app.js",
                "/fonts/barlow-condensed-latin-600-normal.woff2",
                "/fonts/barlow-condensed-latin-700-normal.woff2",
                "/fonts/barlow-condensed-OFL.txt",
                "/fonts/inter-latin-wght-normal.woff2",
                "/fonts/inter-OFL.txt",
                "/fonts/jetbrains-mono-latin-wght-normal.woff2",
                "/fonts/jetbrains-mono-OFL.txt",
            ):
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
            if path in ("/api/compare", "/api/coach-card"):
                sid = (qs.get("scenario_id") or [None])[0]
                scenario, err = self._resolve_scenario(sid)
                if err or not scenario:
                    self._send_json({"error": err or "Unknown scenario_id"}, status=HTTPStatus.BAD_REQUEST)
                    return
                raw_bans = (qs.get("opp_bans") or [None])[0]
                opp_bans_in = (
                    [b.strip() for b in raw_bans.split(",") if b.strip()]
                    if raw_bans is not None
                    else None
                )
                opp_bans, ban_err = validate_ban_list(opp_bans_in, "opp_bans")
                if ban_err:
                    self._send_json({"error": ban_err}, status=HTTPStatus.BAD_REQUEST)
                    return
                comp = evaluate_scenario(scenario, opp_bans=opp_bans)
                if path == "/api/compare":
                    self._send_json(comp)
                else:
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

            if path not in ("/api/compare", "/api/coach-card", "/api/counter-pinch"):
                self._send_json({"error": "Not found"}, status=HTTPStatus.NOT_FOUND)
                return

            body, body_err = self._read_json_body()
            if body_err is not None or body is None:
                status, msg = body_err if body_err else (HTTPStatus.BAD_REQUEST, "Bad request")
                self._send_json({"error": msg}, status=status)
                if status == HTTPStatus.REQUEST_ENTITY_TOO_LARGE:
                    # Let Windows deliver 413 before closing a socket with unread input.
                    # Discard only a bounded chunk, never parse an oversized body.
                    self.close_connection = True
                    self.connection.settimeout(0.15)
                    try:
                        self.rfile.read(min(int(self.headers["Content-Length"]), 2 * MAX_POST_BODY_BYTES))
                    except OSError:
                        pass
                return

            scenario, sid_err = self._resolve_scenario(body.get("scenario_id"))
            if sid_err or not scenario:
                self._send_json({"error": sid_err or "Unknown scenario_id"}, status=HTTPStatus.BAD_REQUEST)
                return

            opp_bans, opp_err = validate_ban_list(body.get("opp_bans"), "opp_bans")
            if opp_err:
                self._send_json({"error": opp_err}, status=HTTPStatus.BAD_REQUEST)
                return
            our_g5_bans, our_err = validate_ban_list(body.get("our_g5_bans"), "our_g5_bans")
            if our_err:
                self._send_json({"error": our_err}, status=HTTPStatus.BAD_REQUEST)
                return

            try:
                if "custom_branch" in body:
                    scenario = with_custom_branch(scenario, body["custom_branch"])
                if path == "/api/counter-pinch":
                    branch = next((b for b in scenario["candidate_branches"]
                                   if b["branch_id"] == body.get("branch_id")), None)
                    if not branch:
                        raise ValueError("Choose a listed branch")
                    state = FearlessSeriesState.from_completed_games(
                        series_id=scenario["series_id"], games=scenario["completed_games"],
                        teams=(scenario["our_team"], scenario["opp_team"]))
                    result = find_counter_pinch_bans(
                        state, scenario["opp_roster"], branch["our_picks"] + branch["opp_picks"],
                        body.get("max_bans", 3),
                        fixed_bans=scenario["our_g5_ban_assumptions"] if our_g5_bans is None else our_g5_bans,
                        unavailable=scenario["opp_ban_assumptions"] if opp_bans is None else opp_bans)
                    blocked = state.consumed_including_current().union(
                        branch["our_picks"], branch["opp_picks"])
                    for package in result["packages"]:
                        solved = solve_team_assignments(
                            scenario["opp_roster"], blocked, result["fixed_bans"] + package["bans"])
                        package["opp_remaining_by_role"] = solved["remaining_by_role"]
                        package["opp_sample_composition"] = solved["sample_assignment"]
                    self._send_json(result)
                    return
            except ValueError as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
                return
            comp = evaluate_scenario(scenario, opp_bans=opp_bans, our_g5_bans=our_g5_bans)

            if path == "/api/compare":
                self._send_json(comp)
            else:
                self._send_json(
                    {
                        "series_id": comp["series_id"],
                        "markdown": export_coach_card_markdown(comp),
                        "json": json.loads(export_coach_card_json(comp)),
                    }
                )

    return DraftReserveHandler


def create_server(host: str = "127.0.0.1", port: int = 8080) -> ThreadingHTTPServer:
    scenarios = load_synthetic_scenarios()
    if not scenarios:
        raise RuntimeError(f"No synthetic_rosters_*.json fixtures found in {FIXTURES_DIR}")
    return ThreadingHTTPServer((host, port), make_handler(scenarios))


def main(argv: list[str] | None = None) -> int:
    default_port = int(os.environ.get("PORT", "8080"))
    parser = argparse.ArgumentParser(
        description="Run Pinch Coach Preparation Desk (synthetic data only)."
    )
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1; use 0.0.0.0 in containers)")
    parser.add_argument("--port", type=int, default=default_port, help="Bind port (default: $PORT or 8080)")
    args = parser.parse_args(argv)

    server = create_server(host=args.host, port=args.port)
    actual_host, actual_port = server.server_address[:2]
    print(f"Pinch Coach Preparation Desk running at http://{actual_host}:{actual_port}")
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
